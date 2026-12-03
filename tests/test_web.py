from __future__ import annotations

from fastapi.testclient import TestClient

from payout_match.app.service import batch_view


def _fp() -> str:
    from payout_match.iface import web

    return web.review_task.config_fingerprint(web.settings_store.ai_config() or {})


PLATFORM = """订单号,结算金额,结算日期
O-7001,88.00,2026-11-28
O-7002,-8.00,2026-11-28
"""
BANK = """摘要,入账金额,入账日期
O-7001,88.00,2026-11-28
"""
META_FORM = {
    "label": "2026-11-28 · 抖音结算 D",
    "platform": "抖音电商",
    "account": "青禾家居旗舰店",
    "bank_account": "招商银行 · 尾号 6225",
    "currency": "CNY",
    "timezone": "Asia/Shanghai",
    "amount_unit": "yuan",
}


def test_public_and_app_pages_render(client: TestClient):
    for path in (
        "/",
        "/app",
        "/app/batches",
        "/app/batches/b-261125-a",
        "/app/batches/b-261126-b",
        "/app/imports/new",
        "/app/assistant",
        "/app/settings",
        "/app/settings/ai",
        "/app/me",
        "/help",
    ):
        response = client.get(path)
        assert response.status_code == 200, path
        assert "text/html" in response.headers["content-type"], path
    assert "平台说打了" in client.get("/").text
    assert "待平差异" in client.get("/app").text
    assert "¥318.00" in client.get("/app").text
    assert "8" in client.get("/app").text


def test_batch_page_shows_two_sided_ledger_and_scroll_targets(client: TestClient):
    html = client.get("/app/batches/b-261125-a").text
    assert "左栏 · 平台结算" in html
    assert "右栏 · 银行流水" in html
    assert "当前差额" in html
    assert "¥128.00" in html
    assert 'id="item-ln-261125-002"' in html
    assert 'id="item-bk-261125-002"' in html
    assert 'href="#item-bk-261125-002"' in html
    assert "CSV 第 3 行" in html
    assert "部分退款" not in html  # 页面用状态标签，不靠备注文案冒充证据


def test_batch_b_displays_near_duplicate_and_extra(client: TestClient):
    html = client.get("/app/batches/b-261126-b").text
    assert "TXN-61126-35" in html
    assert "近似" in html
    assert "银行多出" in html
    assert "¥190.00" in html


def test_csv_upload_preview_reads_encoding_and_rows(client: TestClient):
    response = client.post(
        "/app/imports/preview",
        data=META_FORM,
        files={
            "platform_file": ("platform-20261128-d.csv", PLATFORM.encode("utf-8"), "text/csv"),
            "bank_file": ("bank-20261128-d.csv", BANK.encode("gb18030"), "text/csv"),
        },
    )
    assert response.status_code == 200
    assert "确认列与金额单位" in response.text
    assert "O-7001" in response.text
    assert "平台 2 / 银行 1" in response.text
    assert "platform-20261128-d.csv" in response.text


def test_preview_upload_bad_csv_returns_correctable_error(client: TestClient):
    response = client.post(
        "/app/imports/preview",
        data=META_FORM,
        files={
            "platform_file": ("bad.csv", b"foo,bar\n1,2\n", "text/csv"),
            "bank_file": ("bank.csv", BANK.encode(), "text/csv"),
        },
    )
    assert response.status_code == 200
    assert "缺 3 列" in response.text
    assert "确认导入并建批次" in response.text


def test_commit_form_redirects_to_new_batch_and_duplicate_is_idempotent(client: TestClient):
    data = {
        **META_FORM,
        "platform_text": PLATFORM,
        "bank_text": BANK,
        "platform_order": "订单号",
        "platform_net": "结算金额",
        "platform_date": "结算日期",
        "bank_ref": "摘要",
        "bank_amount": "入账金额",
        "bank_date": "入账日期",
        "platform_source": "platform-20261128-d.csv",
        "bank_source": "bank-20261128-d.csv",
    }
    first = client.post("/app/imports/commit", data=data)
    assert first.status_code == 303
    location = first.headers["location"]
    assert location.startswith("/app/batches/pm-")
    assert location.endswith("duplicate=0")
    batch_id = location.split("?")[0].rsplit("/", 1)[-1]
    view = batch_view(batch_id)
    assert view is not None
    assert view["summary"]["line_count"] == 2
    assert view["lines"][0]["status"] == "candidate"

    second = client.post("/app/imports/commit", data=data)
    assert second.status_code == 303
    assert second.headers["location"].endswith("duplicate=1")
    assert second.headers["location"].startswith(f"/app/batches/{batch_id}")


def test_accept_flow_and_stale_revision_conflict(client: TestClient):
    ok = client.post(
        "/app/batches/b-261125-a/accept",
        data={"line_id": "ln-261125-002", "bank_entry_id": "bk-261125-003", "base_revision": "3"},
    )
    assert ok.status_code == 303
    assert ok.headers["location"].endswith("accepted=1")

    stale = client.post(
        "/app/batches/b-261125-a/accept",
        data={"line_id": "ln-261125-002", "bank_entry_id": "bk-261125-003", "base_revision": "1"},
        follow_redirects=False,
    )
    assert stale.status_code == 409
    assert "revision 1" in stale.text or "数据已更新" in stale.text


def test_accept_amount_mismatch_is_visible_on_page(client: TestClient):
    response = client.post(
        "/app/batches/b-261126-b/accept",
        data={"line_id": "ln-261126-002", "bank_entry_id": "bk-261126-004", "base_revision": "5"},
        follow_redirects=True,
    )
    assert response.status_code == 200
    assert "金额不一致" in response.text


def test_exports_are_real_files_with_source_rows(client: TestClient):
    csv_response = client.get("/app/batches/b-261126-b/export/unresolved.csv")
    assert csv_response.status_code == 200
    assert csv_response.text.startswith("\ufeffkind,ref,amount")
    assert "TXN-61126-35" in csv_response.text
    assert "TXN-61126-35,35.00,CNY,2026-11-26,4" in csv_response.text
    assert "attachment" in csv_response.headers["content-disposition"]

    md_response = client.get("/app/batches/b-261126-b/export/unresolved.md")
    assert md_response.status_code == 200
    assert "CSV 行" in md_response.text
    assert "2026-11-26 · 抖音结算 B" in md_response.text


def test_legacy_routes_307_to_new_workbench(client: TestClient):
    for path, target in (
        ("/app/records", "/app/batches"),
        ("/app/records/b-261125-a", "/app/batches/b-261125-a"),
        ("/app/run", "/app/imports/new"),
    ):
        response = client.get(path)
        assert response.status_code == 307
        assert response.headers["location"] == target


def test_health_reports_real_state(client: TestClient):
    response = client.get("/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok", "version": "0.1.11", "batches": 2, "open_items": 8}


class _ReviewStub:
    def plan_trace(self, context, history):
        plans = [
            {"action": "unresolved_items", "args": {}},
            {"action": "item_context", "args": {"item": "bank:bk-261125-002"}},
            {"action": "close_basis", "args": {}},
            {"action": "finish", "args": {}},
        ]
        return plans[min(len(history) - 1, len(plans) - 1)]

    def judge_trace(self, context, history):
        return {
            "severity": "low",
            "categories": ["待核对未平", "银行多出"],
            "rationale": "还有待核对项，可以先关批。",
            "citations": [{"source": "metric:待核对"}, {"source": "bank:bk-261125-002.status"}],
            "uncertainties": ["银行流水真伪未验证"],
        }

    def explain_trace(self, context, history, judgment):
        return {
            "summary": "差额来自银行多出和候选到账。",
            "points": ["领域层仍有待核对项。", "可以先关批。"],
            "citations": [{"source": "summary"}],
            "uncertainty": "平台完整性未验证",
        }

    def generate_memo(self, context, history, judgment, explanation):
        return {
            "title": "回款复核单 · 页面测试",
            "body": "## 当前批次\n可以先关批。\n\n## 关批前必须处理\n无。\n\n## 交给复核人\n财务。\n\n## 边界\n只读。",
            "citations": [{"source": "summary"}],
        }


def test_review_consent_run_export_and_stale_memo(client: TestClient, monkeypatch):
    from payout_match.iface import web as webmod

    stub = _ReviewStub()
    monkeypatch.setattr(
        webmod.settings_store,
        "ai_view",
        lambda: {"configured": True, "verified": True, "model": "stub", "last_test_error": ""},
    )
    monkeypatch.setattr(
        webmod.settings_store, "ai_config", lambda: {"base_url": "http://stub", "model": "stub", "api_key": "x"}
    )
    monkeypatch.setattr(webmod, "build_model_client", lambda config: stub)

    consent = client.get("/app/batches/b-261125-a/review")
    assert consent.status_code == 200
    assert "会发送什么" in consent.text
    assert "不会发送" in consent.text
    assert "AI 复核本批" in client.get("/app/batches/b-261125-a").text

    run = client.post(
        "/app/batches/b-261125-a/review",
        data={"confirm_send": "yes", "config_fingerprint": _fp()},
    )
    assert run.status_code == 303
    location = run.headers["location"]
    assert location.startswith("/app/reviews/payout-review-")
    review_id = location.rsplit("/", 1)[-1]
    page = client.get(location)
    assert page.status_code == 200
    assert "不能关批" in page.text
    assert "工具轨迹" in page.text
    assert "回款复核单 · 页面测试" in page.text

    exported = client.get(f"/app/reviews/{review_id}/export.md")
    assert exported.status_code == 200
    assert "## 回款复核单" in exported.text
    assert "不能写成" in exported.text

    saved = client.post(
        f"/app/reviews/{review_id}/memo",
        data={
            "title": "回款复核单 · 已编辑",
            "body": "## 当前批次\n手工正文。\n\n## 边界\n只读。",
            "base_revision": "1",
        },
    )
    assert saved.status_code == 303
    assert saved.headers["location"].endswith("saved=1")
    stale = client.post(
        f"/app/reviews/{review_id}/memo",
        data={"title": "旧页面", "body": "## 当前批次\n旧。", "base_revision": "1"},
    )
    assert stale.status_code == 409
    assert "保存冲突" in stale.text
    assert "旧页面" in stale.text
