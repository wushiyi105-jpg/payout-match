from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor

import pytest

from payout_match.adapters.db import store
from payout_match.app.review import (
    ReviewError,
    build_context,
    execute_tool,
    normalize_memo_body,
    review_markdown,
    run_review,
)
from payout_match.app.service import batch_view
from payout_match.domain.matching import reconcile
from payout_match.domain.models import BankEntry, MatchDecision, PayoutBatch, PayoutLine
from payout_match.ports.store import RevisionConflict


def _clean_view() -> dict:
    batch = PayoutBatch(
        id="b-clean",
        label="2026-12-01 · 抖音结算 C",
        platform="抖音电商",
        account="青禾家居旗舰店",
        bank_account="招商银行 · 尾号 6225",
        currency="CNY",
        timezone="Asia/Shanghai",
        status="open",
        revision=1,
        platform_source="platform-c.csv",
        bank_source="bank-c.csv",
        platform_sha256="a" * 64,
        bank_sha256="b" * 64,
        import_key="clean-key",
        created_at="2026-12-01T00:00:00+00:00",
    )
    line = PayoutLine("ln-clean", "b-clean", "O-CLEAN", 1000, 0, 0, 1000, "2026-12-01", 2, {})
    bank = BankEntry("bk-clean", "b-clean", "O-CLEAN", 1000, "2026-12-01", 2, {})
    decisions = [
        MatchDecision("md-1", "b-clean", "line", "ln-clean", "bk-clean", "accepted", "", "测试", ""),
        MatchDecision("md-2", "b-clean", "bank", "bk-clean", "ln-clean", "accepted", "", "测试", ""),
    ]
    return reconcile(batch, [line], [bank], decisions)


class FakeReviewModel:
    def __init__(self, plan=None, severity="low", rationale="可以直接关批"):
        self.plan = plan or [
            {"action": "unresolved_items", "args": {}},
            {"action": "item_context", "args": {"item": "bank:bk-261125-002"}},
            {"action": "close_basis", "args": {}},
            {"action": "finish", "args": {}, "reason": "资料足够"},
        ]
        self.severity = severity
        self.rationale = rationale
        self.plan_calls = 0

    def plan_trace(self, context, history):
        if self.plan_calls >= len(self.plan):
            return {"action": "finish", "args": {}}
        decision = self.plan[self.plan_calls]
        self.plan_calls += 1
        return decision

    def judge_trace(self, context, history):
        return {
            "severity": self.severity,
            "categories": ["待核对未平", "银行多出"],
            "rationale": self.rationale,
            "citations": [{"source": "metric:待核对"}, {"source": "line:ln-261125-002.status"}],
            "uncertainties": ["银行流水真伪未验证"],
        }

    def explain_trace(self, context, history, judgment):
        return {
            "summary": "这一批还有待核对项，差额没有消化。",
            "points": ["领域层说还有待核对项。", "可以直接关批。"],
            "citations": [{"source": "summary"}],
            "uncertainty": "平台结算完整性未验证",
        }

    def generate_memo(self, context, history, judgment, explanation):
        return {
            "title": "回款复核单 · 测试",
            "body": (
                "## 当前批次\n可以关批。\n\n## 关批前必须处理\n暂无。\n\n## 交给复核人\n财务。\n\n## 边界\n只读。"
            ),
            "citations": [{"source": "summary"}],
        }

    def test_connection(self):
        return None


def test_build_context_keeps_financial_facts_and_strips_raw():
    view = batch_view("b-261125-a")
    assert view is not None
    context = build_context(view)
    assert context["batch_id"] == "b-261125-a"
    assert context["counts"]["line_count"] == 3
    assert context["counts"]["bank_count"] == 3
    assert context["counts"]["open_count"] >= 2
    assert context["status"] == "blocked"
    assert context["status_label"] == "不能关批"
    assert context["difference_text"] == "128.00"
    assert "raw" not in str(context["lines"])
    assert "platform_source" not in str(context["source"])


def test_execute_tool_rejects_extra_args_and_outside_item():
    view = batch_view("b-261125-a")
    context = build_context(view)
    with pytest.raises(ReviewError, match="不接受参数"):
        execute_tool("batch_context", {"path": "C:/secret"}, context)
    with pytest.raises(ReviewError, match="不在本批"):
        execute_tool("item_context", {"item": "line:not-in-batch"}, context)
    with pytest.raises(ReviewError, match="未登记"):
        execute_tool("read_file", {}, context)


def test_run_review_forces_high_and_blocks_unsafe_close_text():
    view = batch_view("b-261125-a")
    result = run_review(view, FakeReviewModel(), "fake-model")
    assert result["judgment"]["severity"] == "high"
    assert "不能直接关批" in result["judgment"]["rationale"]
    assert result["severity_label"] == "不能关批"
    assert result["counts"]["blocking_count"] > 0
    assert "## 关批前必须处理" in result["memo"]["body"]
    assert "不能写成" in result["memo"]["body"] or "不能直接关批" in result["memo"]["body"]
    assert result["stop_reason"] == "finished"
    assert result["tool_trace"][1]["tool"] == "unresolved_items"
    assert result["tool_trace"][2]["args"] == {"item": "bank:bk-261125-002"}
    markdown = review_markdown(result)
    assert "## 判断" in markdown
    assert "## 回款复核单" in markdown
    assert "## 关批前必须处理" in markdown


def test_explain_memo_edit_and_clean_branch():
    view = _clean_view()
    context = build_context(view)
    assert context["status"] == "clean"
    assert context["counts"]["open_count"] == 0
    result = run_review(view, FakeReviewModel(plan=[{"action": "finish", "args": {}}], severity="none"), "fake-model")
    assert result["judgment"]["severity"] == "none"
    assert result["stop_reason"] == "finished"
    body = normalize_memo_body(view, "## 当前批次\n手工改过的当前批次。\n\n## 边界\n只读。")
    assert "## 关批前必须处理" in body
    assert "## 交给复核人" in body
    assert "## 边界" in body


def test_store_review_revision_is_isolated_from_batch():
    view = batch_view("b-261125-a")
    review_id = "payout-review-test01"
    store.save_review(
        "b-261125-a", {"source": {"batch_id": "b-261125-a"}, "memo": {"title": "t", "body": "b"}}, review_id
    )
    first = store.get_review(review_id)
    assert first and first["revision"] == 1
    updated = store.update_review(review_id, {"memo": {"title": "t2", "body": "b2"}}, 1)
    assert updated["revision"] == 2
    assert store.get_review(review_id)["result"]["memo"]["title"] == "t2"
    from payout_match.ports.store import RevisionConflict

    with pytest.raises(RevisionConflict):
        store.update_review(review_id, {"memo": {"title": "t3"}}, 1)
    assert batch_view("b-261125-a")["batch"].revision == view["batch"].revision

def test_concurrent_memo_save_same_revision_only_one_wins():
    review_id = "payout-review-race01"
    store.save_review(
        "b-261125-a",
        {"source": {"batch_id": "b-261125-a"}, "memo": {"title": "t", "body": "b"}},
        review_id,
    )

    def save(body: str) -> str:
        try:
            store.update_review(review_id, {"source": {"batch_id": "b-261125-a"}, "memo": {"title": "t", "body": body}}, 1)
            return "ok"
        except RevisionConflict:
            return "conflict"

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(save, ["first", "second"]))
    assert sorted(results) == ["conflict", "ok"]
    latest = store.get_review(review_id)
    assert latest is not None
    assert latest["revision"] == 2
    assert latest["result"]["memo"]["body"] in ("first", "second")
