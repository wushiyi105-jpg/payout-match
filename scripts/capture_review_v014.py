"""用本机 Edge 截取 Payout Match v0.1.4 回款复核页，并记录 DOM 检查结果。"""

from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
from typing import Any

from playwright.sync_api import Page, sync_playwright


def _png_size(path: Path) -> tuple[int, int]:
    data = path.read_bytes()[:24]
    return int.from_bytes(data[16:20], "big"), int.from_bytes(data[20:24], "big")


def _overflow(page: Page) -> dict[str, Any]:
    return page.evaluate("""() => {
      const d = document.documentElement;
      const b = document.body;
      return {scrollWidth: d.scrollWidth, clientWidth: d.clientWidth,
              bodyScrollWidth: b.scrollWidth, innerWidth: window.innerWidth};
    }""")


def _shot(page: Page, path: Path, checks: list[dict[str, Any]], name: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    page.screenshot(path=str(path), full_page=True)
    width, height = _png_size(path)
    overflow = _overflow(page)
    checks.append(
        {
            "name": f"{name} 无横向溢出",
            "ok": overflow["scrollWidth"] <= overflow["clientWidth"] + 1
            and overflow["bodyScrollWidth"] <= overflow["clientWidth"] + 1,
            "detail": overflow,
        }
    )
    checks.append(
        {
            "name": f"{name} 截图已生成",
            "ok": path.exists() and path.stat().st_size > 1000,
            "detail": {
                "path": str(path),
                "width": width,
                "height": height,
                "bytes": path.stat().st_size,
            },
        }
    )


def _review_body(context: dict[str, Any]) -> str:
    return (
        f"## 当前批次\n{context['counts']['line_count']} 条平台、{context['counts']['bank_count']} 条银行；"
        f"待核对 {context['counts']['open_count']} 项。\n\n"
        "## 关批前必须处理\nBK-261125-002 先核对，O-1002 的候选到账逐笔确认。\n\n"
        "## 交给复核人\n交接本页、未平 CSV/Markdown 和原 CSV 行号；状态改变仍需财务提交。\n\n"
        "## 边界\n只依据本机对账结果，不验证银行流水真伪。"
    )


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--base", default="http://127.0.0.1:8015")
    parser.add_argument("--shots", default="assets/shots")
    parser.add_argument("--evidence", default="assets/evidence/payout-match-v0.1.4-review-ui.json")
    parser.add_argument("--markdown", default="assets/evidence/payout-match-v0.1.4-review.md")
    args = parser.parse_args()
    base = args.base.rstrip("/")
    shots = Path(args.shots)
    checks: list[dict[str, Any]] = []
    screenshot_paths: list[str] = []
    review_url = ""
    actual_review_id = ""

    with sync_playwright() as p:
        browser = p.chromium.launch(channel="msedge", headless=True)
        context = browser.new_context(viewport={"width": 1280, "height": 900}, device_scale_factor=1)
        page = context.new_page()

        page.goto(f"{base}/app/batches/b-261125-a", wait_until="networkidle")
        link = page.locator("a.review-start")
        checks.append({"name": "批次页有 AI 复核入口", "ok": link.count() == 1, "detail": "a.review-start"})
        if link.count() == 1:
            href = link.get_attribute("href") or ""
            checks.append(
                {
                    "name": "入口指向本批确认页",
                    "ok": href == "/app/batches/b-261125-a/review",
                    "detail": href,
                }
            )
        checks.append(
            {
                "name": "批次页含真实差额",
                "ok": "¥128.00" in page.locator("body").inner_text(),
                "detail": "¥128.00",
            }
        )
        shot = shots / "payout-match-v0.1.4-batch-1280.png"
        _shot(page, shot, checks, "批次页 1280")
        screenshot_paths.append(str(shot))

        page.goto(f"{base}/app/batches/b-261125-a/review", wait_until="networkidle")
        consent_text = page.locator("body").inner_text()
        checks.append({"name": "确认页含会发送什么", "ok": "会发送什么" in consent_text, "detail": "scope yes"})
        checks.append({"name": "确认页含不会发送", "ok": "不会发送" in consent_text, "detail": "scope no"})
        checks.append(
            {
                "name": "确认页不显示源文件名",
                "ok": "platform-20261125-a.csv" not in consent_text and "bank-20261125-a.csv" not in consent_text,
                "detail": "source files excluded",
            }
        )
        checks.append(
            {
                "name": "确认页不显示 Key",
                "ok": "sk-" not in consent_text and "api_key" not in consent_text,
                "detail": "key excluded",
            }
        )
        checks.append(
            {
                "name": "确认页有发送确认框",
                "ok": page.locator('input[name="confirm_send"]').count() == 1,
                "detail": "confirm_send",
            }
        )
        shot = shots / "payout-match-v0.1.4-consent-1280.png"
        _shot(page, shot, checks, "确认页 1280")
        screenshot_paths.append(str(shot))

        page.check('input[name="confirm_send"]')
        with page.expect_response(lambda r: r.url.endswith("/review") and r.request.method == "POST") as info:
            page.get_by_role("button", name="生成回款复核单").click()
        checks.append({"name": "生成复核返回 303", "ok": info.value.status == 303, "detail": info.value.status})
        page.wait_for_load_state("networkidle")
        review_url = page.url
        actual_review_id = review_url.split("?")[0].rstrip("/").rsplit("/", 1)[-1]
        checks.append(
            {
                "name": "已生成新的回款复核单",
                "ok": actual_review_id.startswith("payout-review-"),
                "detail": actual_review_id,
            }
        )
        checks.append(
            {
                "name": "复核页 5 步轨迹",
                "ok": page.locator(".trace-table tbody tr").count() == 5,
                "detail": f"rows={page.locator('.trace-table tbody tr').count()}",
            }
        )
        checks.append(
            {
                "name": "复核页高风险判断",
                "ok": page.locator(".review-chip.high").count() == 1,
                "detail": page.locator(".review-chip.high").inner_text()
                if page.locator(".review-chip.high").count()
                else "",
            }
        )
        checks.append(
            {
                "name": "复核页含不能关批",
                "ok": "不能关批" in page.locator(".review-verdict").inner_text(),
                "detail": page.locator(".review-verdict").inner_text()[:240],
            }
        )
        checks.append(
            {
                "name": "复核页含阻断银行流水",
                "ok": "bk-261125-002" in page.locator("body").inner_text()
                or "BK-261125-002" in page.locator("body").inner_text(),
                "detail": "blocking bank entry",
            }
        )
        checks.append(
            {
                "name": "复核页有可编辑正文",
                "ok": page.locator('textarea[name="body"]').count() == 1,
                "detail": "textarea[name=body]",
            }
        )
        checks.append(
            {
                "name": "复核页显示 revision 1",
                "ok": "revision 1"
                in page.locator(".review-chip.muted").filter(has_text="revision").inner_text().lower(),
                "detail": page.input_value('input[name="base_revision"]'),
            }
        )
        shot = shots / "payout-match-v0.1.4-review-1280.png"
        _shot(page, shot, checks, "复核页 1280")
        screenshot_paths.append(str(shot))

        page.fill('input[name="title"]', "复核版回款复核单")
        body = page.input_value('textarea[name="body"]')
        page.fill('textarea[name="body"]', body + "\n\n交接备注：BK-261125-002 处理后再重新复核。")
        with page.expect_response(lambda r: r.url.endswith("/memo") and r.request.method == "POST") as info:
            page.get_by_role("button", name="保存复核单").click()
        checks.append({"name": "首次保存返回 303", "ok": info.value.status == 303, "detail": info.value.status})
        page.wait_for_load_state("networkidle")
        checks.append({"name": "保存后提示", "ok": "已保存" in page.locator("body").inner_text(), "detail": page.url})
        checks.append(
            {
                "name": "保存后标题保留",
                "ok": page.input_value('input[name="title"]') == "复核版回款复核单",
                "detail": page.input_value('input[name="title"]'),
            }
        )
        checks.append(
            {
                "name": "保存后 revision 2",
                "ok": "revision 2"
                in page.locator(".review-chip.muted").filter(has_text="revision").inner_text().lower(),
                "detail": page.input_value('input[name="base_revision"]'),
            }
        )
        shot = shots / "payout-match-v0.1.4-review-saved-1280.png"
        _shot(page, shot, checks, "保存后 1280")
        screenshot_paths.append(str(shot))

        old_revision = page.input_value('input[name="base_revision"]')
        bump = context.request.post(
            f"{base}/app/reviews/{actual_review_id}/memo",
            form={
                "title": "后台并发更新",
                "body": _review_body(
                    {
                        "counts": {
                            "line_count": 3,
                            "bank_count": 3,
                            "open_count": 3,
                        }
                    }
                ),
                "base_revision": old_revision,
            },
            max_redirects=0,
        )
        checks.append({"name": "后台更新返回 303", "ok": bump.status == 303, "detail": bump.status})
        page.fill('input[name="title"]', "旧页面这次编辑不能丢")
        with page.expect_response(lambda r: r.url.endswith("/memo") and r.request.method == "POST") as info:
            page.get_by_role("button", name="保存复核单").click()
        checks.append({"name": "旧页面保存返回 409", "ok": info.value.status == 409, "detail": info.value.status})
        page.wait_for_load_state("networkidle")
        checks.append(
            {
                "name": "409 保留旧页面标题",
                "ok": page.input_value('input[name="title"]') == "旧页面这次编辑不能丢",
                "detail": page.input_value('input[name="title"]'),
            }
        )
        checks.append(
            {
                "name": "409 回填当前 revision 3",
                "ok": "revision 3"
                in page.locator(".review-chip.muted").filter(has_text="revision").inner_text().lower(),
                "detail": page.input_value('input[name="base_revision"]'),
            }
        )
        shot = shots / "payout-match-v0.1.4-review-conflict-409-1280.png"
        _shot(page, shot, checks, "409 冲突 1280")
        screenshot_paths.append(str(shot))

        page.fill('input[name="title"]', "冲突恢复后的回款复核单")
        page.fill(
            'textarea[name="body"]',
            "## 当前批次\n3 条平台、3 条银行；待核对 3 项，其中 1 项阻断关批；差额 ¥128.00。\n\n"
            "## 关批前必须处理\nBK-261125-002 先核对，O-1002 的候选到账逐笔确认。\n\n"
            "## 交给复核人\n交接本页、未平 CSV/Markdown 和原 CSV 行号；状态改变仍需财务提交。\n\n"
            "## 边界\n只依据本机对账结果，不验证银行流水真伪。",
        )
        with page.expect_response(lambda r: r.url.endswith("/memo") and r.request.method == "POST") as info:
            page.get_by_role("button", name="保存复核单").click()
        checks.append({"name": "恢复后保存返回 303", "ok": info.value.status == 303, "detail": info.value.status})
        page.wait_for_load_state("networkidle")
        checks.append(
            {
                "name": "恢复后标题保留",
                "ok": page.input_value('input[name="title"]') == "冲突恢复后的回款复核单",
                "detail": page.input_value('input[name="title"]'),
            }
        )
        checks.append(
            {
                "name": "恢复后 revision 4",
                "ok": "revision 4"
                in page.locator(".review-chip.muted").filter(has_text="revision").inner_text().lower(),
                "detail": page.input_value('input[name="base_revision"]'),
            }
        )
        shot = shots / "payout-match-v0.1.4-review-recovered-1280.png"
        _shot(page, shot, checks, "恢复后 1280")
        screenshot_paths.append(str(shot))

        export_url = f"{base}/app/reviews/{actual_review_id}/export.md"
        markdown = page.request.get(export_url)
        text = markdown.text()
        markdown_path = Path(args.markdown)
        markdown_path.parent.mkdir(parents=True, exist_ok=True)
        markdown_path.write_text(text, encoding="utf-8", newline="")
        digest = hashlib.sha256(markdown_path.read_bytes()).hexdigest()
        checks.append(
            {
                "name": "Markdown 含四段",
                "ok": all(
                    heading in text for heading in ("## 当前批次", "## 关批前必须处理", "## 交给复核人", "## 边界")
                ),
                "detail": digest,
            }
        )
        checks.append(
            {
                "name": "Markdown 含工具轨迹",
                "ok": "## 工具轨迹" in text and "batch_context" in text,
                "detail": digest,
            }
        )
        checks.append(
            {
                "name": "Markdown 不含 Key 和源文件名",
                "ok": "sk-" not in text and "platform-20261125-a.csv" not in text and "C:\\\\" not in text,
                "detail": "secrets and source file names excluded",
            }
        )
        context.close()

        mobile = browser.new_context(viewport={"width": 390, "height": 844}, device_scale_factor=1)
        mpage = mobile.new_page()
        mpage.goto(review_url, wait_until="networkidle")
        checks.append(
            {
                "name": "手机 390 可见高风险",
                "ok": mpage.locator(".review-chip.high").count() == 1,
                "detail": "high",
            }
        )
        checks.append(
            {
                "name": "手机 390 可见正文",
                "ok": mpage.locator('textarea[name="body"]').count() == 1,
                "detail": "textarea",
            }
        )
        checks.append(
            {
                "name": "手机 390 轨迹表单列可读",
                "ok": mpage.locator(".trace-table tbody tr").count() == 5,
                "detail": f"rows={mpage.locator('.trace-table tbody tr').count()}",
            }
        )
        shot = shots / "payout-match-v0.1.4-review-390.png"
        _shot(mpage, shot, checks, "复核页 390")
        screenshot_paths.append(str(shot))
        mobile.close()
        browser.close()

    payload = {
        "version": "0.1.4",
        "base": base,
        "review_id": actual_review_id,
        "review_url": review_url,
        "checks": checks,
        "all_true": all(item["ok"] for item in checks),
        "screenshots": screenshot_paths,
        "markdown": {
            "path": str(Path(args.markdown)),
            "sha256": hashlib.sha256(Path(args.markdown).read_bytes()).hexdigest(),
            "bytes": Path(args.markdown).stat().st_size,
        },
    }
    evidence = Path(args.evidence)
    evidence.parent.mkdir(parents=True, exist_ok=True)
    evidence.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    print(
        json.dumps(
            {
                "all_true": payload["all_true"],
                "checks": len(checks),
                "review_id": actual_review_id,
                "evidence": str(evidence),
            },
            ensure_ascii=False,
        )
    )


if __name__ == "__main__":
    main()
