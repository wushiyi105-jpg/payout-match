"""用真实 Uvicorn + Playwright 抓取 v0.1.4 基线页面证据，并录制一段实际操作 GIF。

运行：uv run python scripts/capture_ui.py
产物：assets/shots/*.png、assets/demo.gif
"""

from __future__ import annotations

import os
import socket
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import httpx
from cryptography.fernet import Fernet
from playwright.sync_api import Page, sync_playwright

ROOT = Path(__file__).resolve().parents[1]
SHOTS = ROOT / "assets" / "shots"
ARTIFACTS = ROOT / "artifacts"
BASE = "http://127.0.0.1:8027"


def _free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def _wait(proc: subprocess.Popen) -> None:
    deadline = time.time() + 30
    while time.time() < deadline:
        if proc.poll() is not None:
            raise SystemExit(f"server exited early: {proc.returncode}")
        try:
            if httpx.get(f"{BASE}/health", timeout=1).status_code == 200:
                return
        except httpx.HTTPError:
            time.sleep(0.5)
    raise SystemExit("server did not become healthy")


def _shot(page: Page, name: str, *, full: bool = False) -> None:
    page.wait_for_timeout(700)
    page.screenshot(path=str(SHOTS / name), full_page=full, animations="disabled")
    print("shot", name)


def _fill_import(page: Page, platform_text: str | None = None) -> None:
    page.goto(f"{BASE}/app/imports/new")
    page.fill('input[name="label"]', "2026-11-28 · 真实 CSV 导入演示")
    page.fill('input[name="platform"]', "抖音电商")
    page.fill('input[name="account"]', "青禾家居旗舰店")
    page.fill('input[name="bank_account"]', "招商银行 · 尾号 6225")
    if platform_text is None:
        page.click("#fill-platform")
        page.click("#fill-bank")
    else:
        page.fill('textarea[name="platform_text"]', platform_text)
        page.click("#fill-bank")


def _assert_no_overflow(page: Page) -> None:
    # 表格允许在面板内横向滚动；这里校验整页 body 不被撑开，且窗口不能实际横移。
    width = page.evaluate("document.body.scrollWidth")
    view = page.evaluate("window.innerWidth")
    page.evaluate("window.scrollTo(9999, 0)")
    moved = page.evaluate("window.scrollX")
    if width > view + 1 or moved != 0:
        raise AssertionError(f"horizontal overflow: {page.url} body={width} viewport={view} scrollX={moved}")


def main() -> None:
    global BASE
    SHOTS.mkdir(parents=True, exist_ok=True)
    ARTIFACTS.mkdir(parents=True, exist_ok=True)
    for old in SHOTS.glob("payout-match-*.png"):
        old.unlink()
    port = _free_port()
    BASE = f"http://127.0.0.1:{port}"
    env = os.environ.copy()
    temp_dir = tempfile.mkdtemp(prefix="payout-match-ui-")
    env["PAYOUT_MATCH_DB"] = str(Path(temp_dir) / "ui.db")
    env["PAYOUT_MATCH_SETTINGS"] = str(Path(temp_dir) / "settings.json")
    env["PAYOUT_MATCH_SECRET"] = Fernet.generate_key().decode("utf-8")
    proc = subprocess.Popen(
        [sys.executable, "-m", "payout_match", "web", "--port", str(port)],
        cwd=ROOT,
        env=env,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    try:
        _wait(proc)
        with sync_playwright() as pw:
            browser = pw.chromium.launch()
            context = browser.new_context(viewport={"width": 1280, "height": 900}, device_scale_factor=1)
            page = context.new_page()

            page.goto(f"{BASE}/")
            _shot(page, "payout-match-landing-1280.png", full=True)

            page.goto(f"{BASE}/app")
            _shot(page, "payout-match-workbench-1280.png", full=True)

            page.goto(f"{BASE}/app/batches/b-261125-a")
            _shot(page, "payout-match-batch-a-1280.png", full=True)

            page.goto(f"{BASE}/app/settings")
            _shot(page, "payout-match-settings-1280.png", full=True)

            page.goto(f"{BASE}/app/assistant")
            _shot(page, "payout-match-assistant-1280.png", full=True)

            _fill_import(page)
            page.click('button[type="submit"]')
            page.wait_for_url("**/app/imports/preview")
            _shot(page, "payout-match-import-preview-1280.png", full=True)

            _fill_import(page, platform_text="foo,bar\n1,2")
            page.click('button[type="submit"]')
            page.wait_for_url("**/app/imports/preview")
            assert "缺 3 列" in page.content()
            _shot(page, "payout-match-error-import-1280.png", full=True)

            _fill_import(page)
            _shot(page, "payout-match-import-1280.png", full=False)

            page.goto(f"{BASE}/app/batches/b-261125-a")
            page.evaluate("document.querySelector('input[name=base_revision]').value='1'")
            page.locator('form[action$="/accept"]').first.evaluate("form => form.submit()")
            page.wait_for_load_state("networkidle")
            assert "409" in page.content()
            _shot(page, "payout-match-conflict-1280.png", full=True)

            page.goto(f"{BASE}/no-such-page")
            _shot(page, "payout-match-404-1280.png", full=False)
            context.close()

            mobile = browser.new_context(viewport={"width": 390, "height": 844}, device_scale_factor=1)
            mpage = mobile.new_page()
            for path, name in (
                ("/", "payout-match-landing-390.png"),
                ("/app", "payout-match-workbench-390.png"),
                ("/app/batches/b-261126-b", "payout-match-batch-b-390.png"),
                ("/app/settings", "payout-match-settings-390.png"),
            ):
                mpage.goto(f"{BASE}{path}")
                _assert_no_overflow(mpage)
                _shot(mpage, name, full=True)
            mobile.close()

            tablet = browser.new_context(viewport={"width": 768, "height": 900}, device_scale_factor=1)
            tpage = tablet.new_page()
            for path, name in (
                ("/app", "payout-match-workbench-768.png"),
                ("/app/batches/b-261126-b", "payout-match-batch-b-768.png"),
            ):
                tpage.goto(f"{BASE}{path}")
                _assert_no_overflow(tpage)
                _shot(tpage, name, full=True)
            tablet.close()

            small = browser.new_context(viewport={"width": 360, "height": 780}, device_scale_factor=1)
            spage = small.new_page()
            for path, name in (
                ("/app", "payout-match-workbench-360.png"),
                ("/app/batches/b-261126-b", "payout-match-batch-b-360.png"),
            ):
                spage.goto(f"{BASE}{path}")
                _assert_no_overflow(spage)
                _shot(spage, name, full=True)
            small.close()

            # 真实操作录屏：工作台 -> 导入 -> 预览 -> 批次双边台 -> 未平区。
            video_dir = ARTIFACTS / "video"
            video_dir.mkdir(exist_ok=True)
            rec = browser.new_context(
                viewport={"width": 1280, "height": 800},
                record_video_dir=str(video_dir),
                record_video_size={"width": 1280, "height": 800},
            )
            rp = rec.new_page()
            rp.goto(f"{BASE}/app")
            rp.wait_for_timeout(1200)
            rp.click("text=导入结算")
            rp.fill('input[name="label"]', "2026-11-28 · 录屏演示")
            rp.fill('input[name="platform"]', "抖音电商")
            rp.fill('input[name="account"]', "青禾家居旗舰店")
            rp.fill('input[name="bank_account"]', "招商银行 · 尾号 6225")
            rp.click("#fill-platform")
            rp.click("#fill-bank")
            rp.wait_for_timeout(900)
            rp.click('button[type="submit"]')
            rp.wait_for_url("**/app/imports/preview")
            rp.wait_for_timeout(1800)
            rp.goto(f"{BASE}/app/batches/b-261126-b")
            rp.wait_for_timeout(1200)
            rp.locator("#unresolved").scroll_into_view_if_needed()
            rp.wait_for_timeout(2200)
            video_path = rp.video.path()
            rec.close()
            browser.close()
        _make_gif(Path(video_path))
        print("done")
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=8)
        except subprocess.TimeoutExpired:
            proc.kill()


def _ffmpeg() -> str:
    import shutil

    found = shutil.which("ffmpeg")
    if found:
        return found
    import imageio_ffmpeg

    return imageio_ffmpeg.get_ffmpeg_exe()


def _make_gif(video: Path) -> None:
    target = ROOT / "assets" / "demo.gif"
    subprocess.run(
        [
            _ffmpeg(),
            "-y",
            "-i",
            str(video),
            "-vf",
            "fps=2.5,scale=960:-1:flags=lanczos",
            "-t",
            "18",
            "-loop",
            "0",
            str(target),
        ],
        check=True,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    print("gif", target, target.stat().st_size)


if __name__ == "__main__":
    main()
