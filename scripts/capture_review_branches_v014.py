"""生成 Payout Match v0.1.4 回款复核的两个决策分支证据（本地测试模型，不是真实模型）。"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from payout_match.adapters.db import init_db, store
from payout_match.app.review import run_review
from payout_match.app.service import batch_view, configure_store
from payout_match.domain.matching import reconcile
from payout_match.domain.models import BankEntry, MatchDecision, PayoutBatch, PayoutLine

OUT = Path("assets/evidence/payout-match-v0.1.4-review-branches.json")


class BranchModel:
    def __init__(self, clean: bool = False):
        self.clean = clean

    def plan_trace(self, context: dict[str, Any], history: list[dict[str, Any]]) -> dict[str, Any]:
        if self.clean:
            return {"action": "finish", "args": {}, "reason": "没有待核对项"}
        used = [item["tool"] for item in history]
        if "unresolved_items" not in used:
            return {"action": "unresolved_items", "args": {}}
        if "item_context" not in used:
            return {"action": "item_context", "args": {"item": "bank:bk-261125-002"}}
        if "close_basis" not in used:
            return {"action": "close_basis", "args": {}}
        return {"action": "finish", "args": {}, "reason": "资料足够"}

    def judge_trace(self, context: dict[str, Any], history: list[dict[str, Any]]) -> dict[str, Any]:
        if self.clean:
            return {
                "severity": "none",
                "categories": ["已对平"],
                "rationale": "没有待核对项，差额为零，可以对平关批。",
                "citations": [{"source": "summary"}, {"source": "metric:差额"}],
                "uncertainties": ["银行流水真伪未验证。"],
            }
        return {
            "severity": "low",
            "categories": ["待核对未平", "银行多出"],
            "rationale": "还有待核对项，可以直接关批。",
            "citations": [{"source": "summary"}, {"source": "metric:待核对"}],
            "uncertainties": ["银行流水真伪未验证。"],
        }

    def explain_trace(
        self, context: dict[str, Any], history: list[dict[str, Any]], judgment: dict[str, Any]
    ) -> dict[str, Any]:
        if self.clean:
            return {
                "summary": "没有待核对项，差额为零。",
                "points": ["可以按原流程导出留档后关批。"],
                "citations": [{"source": "summary"}],
                "uncertainty": "银行流水真伪未验证。",
            }
        return {
            "summary": "还有待核对项，差额没有消化。",
            "points": ["BK-261125-002 是银行多出。", "O-1002 是候选到账。"],
            "citations": [{"source": "summary"}],
            "uncertainty": "银行流水真伪未验证。",
        }

    def generate_memo(
        self,
        context: dict[str, Any],
        history: list[dict[str, Any]],
        judgment: dict[str, Any],
        explanation: dict[str, Any],
    ) -> dict[str, Any]:
        if self.clean:
            body = (
                "## 当前批次\n没有待核对项，差额为零。\n\n"
                "## 关批前必须处理\n没有阻断项，导出留档后按原流程关批。\n\n"
                "## 交给复核人\n交接本页和对账导出。\n\n"
                "## 边界\n只依据本机对账结果。"
            )
            title = "回款复核单 · 干净批次"
        else:
            body = (
                "## 当前批次\n待核对 3 项，其中 1 项阻断关批。\n\n"
                "## 关批前必须处理\nBK-261125-002 先核对，O-1002 候选到账逐笔确认。\n\n"
                "## 交给复核人\n交接本页、未平 CSV/Markdown 和原 CSV 行号。\n\n"
                "## 边界\n只依据本机对账结果。"
            )
            title = "回款复核单 · 阻断批次"
        return {"title": title, "body": body, "citations": [{"source": "summary"}]}

    def test_connection(self) -> None:
        return None


def clean_view() -> dict[str, Any]:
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


def branch(review: dict[str, Any]) -> dict[str, Any]:
    body = review["memo"]["body"]
    memo_has_action = any(word in body for word in ("先核对", "先处理", "逐笔确认", "导出留档"))
    memo_has_unsafe = any(word in body for word in ("可以直接关批", "可以关批", "已经对平"))
    steps = len(review["tool_trace"])
    return {
        "status": review["status"],
        "severity": review["judgment"]["severity"],
        "severity_label": review["severity_label"],
        "stop_reason": review["stop_reason"],
        "steps": steps,
        "tool_sequence": [item["tool"] for item in review["tool_trace"]],
        "blocking_count": review["counts"]["blocking_count"],
        "open_count": review["counts"]["open_count"],
        "memo_has_four_sections": all(
            heading in body for heading in ("## 当前批次", "## 关批前必须处理", "## 交给复核人", "## 边界")
        ),
        "memo_has_action": memo_has_action,
        "memo_has_unsafe": memo_has_unsafe,
        "notes": [
            "阻断分支的风险下限覆盖模型 low 判断，改成 high。",
            "干净分支没有阻断项，模型一次 finish 即结束规划。",
        ],
    }


def main() -> None:
    init_db()
    configure_store(store)
    blocked_view = batch_view("b-261125-a")
    assert blocked_view is not None
    blocked = run_review(blocked_view, BranchModel(), "local-branch-stub")
    clean = run_review(clean_view(), BranchModel(clean=True), "local-branch-stub")
    payload = {
        "version": "0.1.4",
        "mode": "payout-match-review",
        "model": "local-branch-stub（不是真实模型）",
        "blocked": branch(blocked),
        "clean": branch(clean),
        "blocked_summary": blocked["summary"],
        "clean_summary": clean["summary"],
        "memo_present": bool(blocked["memo"]["body"] and clean["memo"]["body"]),
    }
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(payload, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
