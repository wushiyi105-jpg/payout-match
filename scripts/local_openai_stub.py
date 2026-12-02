"""本地 OpenAI 兼容桩，只用于 payout-match v0.1.4 截图与分支证据，不是真实模型。

启动：python scripts/local_openai_stub.py --port 8766
"""

from __future__ import annotations

import argparse
import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any


def _plan(payload: dict[str, Any]) -> dict[str, Any]:
    user = json.loads(payload["messages"][-1]["content"])
    history = user.get("history") or []
    used = [item.get("tool") for item in history]
    last_result = (history[-1].get("result") if history else {}) or {}
    if "unresolved_items" not in used:
        return {"action": "unresolved_items", "args": {}, "reason": "先看全部待核对项"}
    blocking = last_result.get("blocking_targets") or last_result.get("blocking_ids") or []
    if blocking and "item_context" not in used:
        target = str(blocking[0])
        if not target.startswith(("line:", "bank:")):
            target = f"bank:{target}"
        return {
            "action": "item_context",
            "args": {"item": target},
            "reason": "核对第一条阻断明细",
        }
    if "close_basis" not in used:
        return {"action": "close_basis", "args": {}, "reason": "确认关批规则和人工动作"}
    return {"action": "finish", "args": {}, "reason": "资料足够"}


def _judge(payload: dict[str, Any]) -> dict[str, Any]:
    user = json.loads(payload["messages"][-1]["content"])
    context = user.get("context") or {}
    counts = context.get("counts") or {}
    blocking = counts.get("blocking_count", 0)
    if blocking:
        rationale = (
            f"本机对账：{counts.get('line_count', 0)} 条平台、{counts.get('bank_count', 0)} 条银行；"
            f"待核对 {counts.get('open_count', 0)} 项，其中 {blocking} 项阻断关批，不能直接关批。"
        )
        severity = "high"
        categories = ["待核对未平", "银行多出", "差额未解释"]
        citations = [
            {"source": "summary"},
            {"source": "metric:待核对"},
            {"source": "bank:bk-261125-002.status"},
            {"source": "tool:2"},
        ]
    else:
        rationale = "本机对账没有阻断项，差额已解释；可以按原流程导出留档后关批。"
        severity = "none"
        categories = ["已对平"]
        citations = [{"source": "summary"}, {"source": "metric:差额"}]
    return {
        "severity": severity,
        "categories": categories,
        "rationale": rationale,
        "citations": citations,
        "uncertainties": ["银行流水真伪、平台结算完整性和实际到账时间未验证。"],
    }


def _explain(payload: dict[str, Any]) -> dict[str, Any]:
    user = json.loads(payload["messages"][-1]["content"])
    context = user.get("context") or {}
    counts = context.get("counts") or {}
    if counts.get("blocking_count"):
        summary = "本次复核仍有阻断项，差额没有消化；先处理银行多出和候选到账，再谈关批。"
        points = [
            f"{counts.get('line_count', 0)} 条平台、{counts.get('bank_count', 0)} 条银行；"
            f"待核对 {counts.get('open_count', 0)} 项，其中 {counts.get('blocking_count', 0)} 项阻断关批。",
            "BK-261125-002 是银行多出 128.00，平台没有对应净额；O-1002 的 64.50 仍是候选到账。",
            "先处理阻断项，再逐笔接受或标差异；模型不替财务提交。",
        ]
    else:
        summary = "本机对账没有待核对项，差额为零；可以按原流程导出留档后关批。"
        points = ["没有阻断项。", "导出未平 CSV/Markdown 留档后按原流程关批。"]
    return {
        "summary": summary,
        "points": points,
        "citations": [{"source": "summary"}, {"source": "bank:bk-261125-002.status"}],
        "uncertainty": "银行流水真伪、平台结算完整性和实际到账时间未验证。",
    }


def _memo(payload: dict[str, Any]) -> dict[str, Any]:
    user = json.loads(payload["messages"][-1]["content"])
    context = user.get("context") or {}
    counts = context.get("counts") or {}
    blocking = counts.get("blocking_count", 0)
    if blocking:
        body = (
            f"## 当前批次\n{counts.get('line_count', 0)} 条平台、{counts.get('bank_count', 0)} 条银行；"
            f"待核对 {counts.get('open_count', 0)} 项，其中 {blocking} 项阻断关批；"
            f"差额 ¥{context.get('difference_text', '0.00')}。\n\n"
            "## 关批前必须处理\nBK-261125-002（O-1001，¥128.00）是银行多出，"
            "O-1002（¥64.50）仍是候选到账；先逐笔接受或标差异，再重新复核，不能直接关批。\n\n"
            "## 交给复核人\n交接本页、未平 CSV/Markdown、平台与银行原始文件摘要和原 CSV 行号；"
            "任何接受匹配、标差异或关批仍需财务按原流程提交。\n\n"
            "## 边界\n只依据本机对账结果，不验证银行流水真伪、平台结算完整性、对方付款用途、"
            "未登记回款或真实到账时间。"
        )
        title = f"回款复核单 · {context.get('title', '本批')} · 阻断待处理"
    else:
        body = (
            f"## 当前批次\n{counts.get('line_count', 0)} 条平台、{counts.get('bank_count', 0)} 条银行；"
            "没有待核对项，差额为零。\n\n"
            "## 关批前必须处理\n没有阻断项；导出未平 CSV/Markdown 留档后按原流程关批。\n\n"
            "## 交给复核人\n交接本页和对账导出，状态改变仍需财务提交。\n\n"
            "## 边界\n只依据本机对账结果。"
        )
        title = f"回款复核单 · {context.get('title', '本批')} · 可对平"
    return {"title": title, "body": body, "citations": [{"source": "summary"}]}


class Handler(BaseHTTPRequestHandler):
    def do_GET(self) -> None:  # noqa: N802
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(b'{"ok":true}')

    def do_POST(self) -> None:  # noqa: N802
        length = int(self.headers.get("Content-Length", "0"))
        payload = json.loads(self.rfile.read(length) or b"{}")
        messages = payload.get("messages") or []
        system = messages[0].get("content", "") if messages else ""
        if "只读复核规划器" in system:
            content = _plan(payload)
        elif "复核判断器" in system:
            content = _judge(payload)
        elif "解释器" in system:
            content = _explain(payload)
        elif "复核单生成器" in system:
            content = _memo(payload)
        else:
            content = {"ok": True}
        body = json.dumps(
            {"choices": [{"message": {"content": json.dumps(content, ensure_ascii=False)}}]},
            ensure_ascii=False,
        ).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *_args: Any) -> None:
        return


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--port", type=int, default=8766)
    args = parser.parse_args()
    ThreadingHTTPServer(("127.0.0.1", args.port), Handler).serve_forever()


if __name__ == "__main__":
    main()
