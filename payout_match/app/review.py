"""AI 回款复核：判断批次能不能关、解释待平项、生成复核单，并做有限只读规划。

模型只读取本机对账结果中的批次摘要、平台净额行、银行到账行和未平项；
不读取 CSV 原文件、原始行对象、模型 Key 或设置文件，也不替财务接受匹配或关批。
"""

from __future__ import annotations

import json
import re
from datetime import datetime, timezone
from typing import Any, Callable, Literal

from pydantic import BaseModel, Field, ValidationError

from payout_match.domain.matching import format_minor
from payout_match.ports.model_client import ModelClient, ModelError

MAX_STEPS = 5
MAX_TEXT = 6000
LIMITS = "只依据本机对账结果和规则；不验证银行流水真伪、平台结算完整性、对方付款用途、未登记的回款或真实到账时间。"
ALLOWED_TOOLS = {
    "batch_context": "读取本批的平台/银行总额、差额、待核对计数和阻断项编号；无参数。",
    "unresolved_items": "读取本批全部待核对平台行和银行行；无参数。",
    "item_context": "读取本批一条待核对明细；参数 item 只能是 line:<id> 或 bank:<id>。",
    "close_basis": "读取关批规则、阻断项和下一步人工动作；无参数。",
    "finish": "资料足够时结束规划；无参数。",
}
LINE_FIELDS = {
    "id",
    "ref",
    "amount",
    "amount_minor",
    "date",
    "source_row",
    "status",
    "status_label",
    "reason",
    "candidate_count",
}
BANK_FIELDS = {
    "id",
    "ref",
    "amount",
    "amount_minor",
    "date",
    "source_row",
    "status",
    "status_label",
    "reason",
}
LINE_FIELD_LABELS = {
    "id": "平台行编号",
    "ref": "订单号",
    "amount": "平台净额",
    "amount_minor": "平台净额（分）",
    "date": "结算日期",
    "source_row": "CSV 原行",
    "status": "状态",
    "status_label": "状态文字",
    "reason": "未平原因",
    "candidate_count": "候选到账数",
}
BANK_FIELD_LABELS = {
    "id": "银行行编号",
    "ref": "银行流水/摘要",
    "amount": "到账金额",
    "amount_minor": "到账金额（分）",
    "date": "到账日期",
    "source_row": "CSV 原行",
    "status": "状态",
    "status_label": "状态文字",
    "reason": "未平原因",
}


class ReviewError(ValueError):
    """用户可读的复核失败；页面保留现场并给重试入口。"""


class Citation(BaseModel):
    source: str = Field(default="", max_length=120)
    label: str = Field(default="", max_length=160)
    value: str = Field(default="", max_length=240)


class Judgment(BaseModel):
    severity: Literal["none", "low", "medium", "high"]
    categories: list[str] = Field(default_factory=list, max_length=8)
    rationale: str = Field(min_length=1, max_length=2000)
    citations: list[Citation] = Field(default_factory=list, max_length=12)
    uncertainties: list[str] = Field(default_factory=list, max_length=8)


class Explanation(BaseModel):
    summary: str = Field(min_length=1, max_length=2000)
    points: list[str] = Field(default_factory=list, max_length=8)
    citations: list[Citation] = Field(default_factory=list, max_length=12)
    uncertainty: str = Field(default="", max_length=600)


class Memo(BaseModel):
    title: str = Field(min_length=1, max_length=160)
    body: str = Field(min_length=1, max_length=MAX_TEXT)
    citations: list[Citation] = Field(default_factory=list, max_length=12)


class PlanDecision(BaseModel):
    action: str = Field(min_length=1, max_length=40)
    args: dict[str, Any] = Field(default_factory=dict)
    reason: str = Field(default="", max_length=600)


def _text(value: Any, limit: int = 240) -> str:
    return " ".join(str(value if value is not None else "").split())[:limit]


def _public_context(context: dict[str, Any]) -> dict[str, Any]:
    return {key: value for key, value in context.items() if not key.startswith("_")}


def _candidate_ref(item: dict[str, Any]) -> dict[str, Any]:
    entry = item.get("entry")
    if isinstance(entry, dict):
        return {
            "id": _text(entry.get("id"), 32),
            "ref": _text(entry.get("bank_ref"), 100),
            "amount": format_minor(int(entry.get("amount_minor") or 0)),
        }
    return {
        "id": _text(getattr(entry, "id", ""), 32),
        "ref": _text(getattr(entry, "bank_ref", ""), 100),
        "amount": format_minor(getattr(entry, "amount_minor", 0)),
    }


def _line_row(row: dict[str, Any]) -> dict[str, Any]:
    line = row["line"]
    candidates = row.get("candidates") or []
    return {
        "target": "line",
        "id": _text(line.id, 32),
        "ref": _text(line.order_ref, 100),
        "amount": format_minor(line.net_minor),
        "amount_minor": int(line.net_minor),
        "date": _text(line.occurred_on, 10),
        "source_row": int(line.source_row),
        "status": _text(row.get("status"), 16),
        "status_label": _text(row.get("status_label"), 40),
        "reason": _text(row.get("reason"), 200),
        "candidate_count": len(candidates),
        "candidate_refs": [_candidate_ref(item) for item in candidates[:6]],
    }


def _bank_row(row: dict[str, Any]) -> dict[str, Any]:
    bank = row["bank"]
    return {
        "target": "bank",
        "id": _text(bank.id, 32),
        "ref": _text(bank.bank_ref, 100),
        "amount": format_minor(bank.amount_minor),
        "amount_minor": int(bank.amount_minor),
        "date": _text(bank.occurred_on, 10),
        "source_row": int(bank.source_row),
        "status": _text(row.get("status"), 16),
        "status_label": _text(row.get("status_label"), 40),
        "reason": _text(row.get("reason"), 200),
    }


def _is_blocking(item: dict[str, Any]) -> bool:
    return item.get("status") in {"missing", "ambiguous", "extra"}


def build_context(view: dict[str, Any]) -> dict[str, Any]:
    """从本机 reconcile 结果重算复核摘要，不信任页面上的旧计数。"""
    batch = view.get("batch")
    summary = view.get("summary")
    line_rows = view.get("lines")
    bank_rows = view.get("banks")
    if (
        batch is None
        or not isinstance(summary, dict)
        or not isinstance(line_rows, list)
        or not isinstance(bank_rows, list)
    ):
        raise ReviewError("本批缺少对账结果，先刷新工作台再复核。")
    lines = [_line_row(row) for row in line_rows]
    banks = [_bank_row(row) for row in bank_rows]
    pending_lines = [row for row in lines if row["status"] in {"candidate", "near", "ambiguous", "missing"}]
    pending_banks = [row for row in banks if row["status"] in {"candidate", "extra"}]
    unresolved = pending_lines + pending_banks
    blocking = [item for item in unresolved if _is_blocking(item)]
    counts = {
        "line_count": int(summary.get("line_count", 0)),
        "bank_count": int(summary.get("bank_count", 0)),
        "matched_count": int(summary.get("matched_count", 0)),
        "matched_bank_count": int(summary.get("matched_bank_count", 0)),
        "pending_line_count": len(pending_lines),
        "pending_bank_count": len(pending_banks),
        "open_count": len(unresolved),
        "blocking_count": len(blocking),
        "refund_count": int(summary.get("refund_count", 0)),
        "ignored_line_count": int(summary.get("ignored_line_count", 0)),
        "ignored_bank_count": int(summary.get("ignored_bank_count", 0)),
    }
    difference_minor = int(summary.get("difference_minor", 0))
    ignored_count = counts["ignored_line_count"] + counts["ignored_bank_count"]
    if str(batch.status) == "closed":
        status = "closed"
        status_label = "已关批，只读复核"
    elif blocking:
        status = "blocked"
        status_label = "不能关批"
    elif unresolved:
        status = "conditional"
        status_label = "先核对再关批"
    elif difference_minor != 0 or ignored_count:
        status = "explained"
        status_label = "已平，有已解释差异"
    else:
        status = "clean"
        status_label = "可以对平关批"
    summary_text = (
        f"{counts['line_count']} 条平台 / {counts['bank_count']} 条银行；"
        f"待核对 {counts['open_count']} 项，差额 ¥{summary.get('difference_text', '0.00')}"
    )
    metrics = [
        {"label": "待核对", "value": str(counts["open_count"]), "tone": "bad" if counts["open_count"] else "good"},
        {
            "label": "差额",
            "value": f"¥{summary.get('difference_text', '0.00')}",
            "tone": "bad" if difference_minor else "good",
        },
        {"label": "已匹配", "value": str(counts["matched_count"]), "tone": "good"},
        {
            "label": "银行多出",
            "value": str(sum(1 for row in banks if row["status"] == "extra")),
            "tone": "bad" if any(row["status"] == "extra" for row in banks) else "good",
        },
    ]
    return {
        "batch_id": _text(batch.id, 32),
        "title": _text(batch.label, 160),
        "platform": _text(batch.platform, 80),
        "account": _text(batch.account, 120),
        "bank_account": _text(batch.bank_account, 120),
        "currency": _text(batch.currency, 3),
        "timezone": _text(batch.timezone, 40),
        "batch_status": _text(batch.status, 16),
        "revision": int(batch.revision),
        "status": status,
        "status_label": status_label,
        "summary": summary_text,
        "counts": counts,
        "difference_minor": difference_minor,
        "difference_text": _text(summary.get("difference_text", "0.00"), 40),
        "metrics": metrics,
        "lines": lines,
        "banks": banks,
        "unresolved": unresolved,
        "blocking_items": blocking,
        "source": {
            "batch_id": _text(batch.id, 32),
            "revision": int(batch.revision),
            "platform_sha256": _text(batch.platform_sha256, 64),
            "bank_sha256": _text(batch.bank_sha256, 64),
            "created_at": _text(batch.created_at, 40),
        },
        "allowed_tools": ALLOWED_TOOLS,
        "limits": LIMITS,
        "_lines": lines,
        "_banks": banks,
        "_unresolved": unresolved,
    }


def _tool_batch_context(context: dict[str, Any]) -> dict[str, Any]:
    counts = context["counts"]
    return {
        "title": context["title"],
        "platform": context["platform"],
        "account": context["account"],
        "bank_account": context["bank_account"],
        "currency": context["currency"],
        "batch_status": context["batch_status"],
        "status": context["status"],
        "status_label": context["status_label"],
        "summary": context["summary"],
        "metrics": context["metrics"],
        "counts": counts,
        "pending_ids": [item["id"] for item in context["_unresolved"]],
        "blocking_ids": [item["id"] for item in context["blocking_items"]],
        "quick_summary": (
            f"{counts['line_count']} 条平台、{counts['bank_count']} 条银行；"
            f"待核对 {counts['open_count']} 项，其中 {counts['blocking_count']} 项阻断关批；"
            f"差额 ¥{context['difference_text']}。"
        ),
    }


def _tool_unresolved_items(context: dict[str, Any]) -> dict[str, Any]:
    rows = context["_unresolved"]
    blocking = context["blocking_items"]
    return {
        "items": rows,
        "count": len(rows),
        "line_count": sum(1 for item in rows if item["target"] == "line"),
        "bank_count": sum(1 for item in rows if item["target"] == "bank"),
        "blocking_count": len(blocking),
        "blocking_ids": [item["id"] for item in blocking],
        "blocking_targets": [f"{item['target']}:{item['id']}" for item in blocking],
        "blocking_kinds": sorted({item["status"] for item in blocking}),
        "summary": (
            f"{len(rows)} 项待核对，{len(blocking)} 项阻断关批。"
            if rows
            else "没有待核对项；差额已由已解释差异消化或为零。"
        ),
        "limits": LIMITS,
    }


def _tool_item_context(context: dict[str, Any], args: dict[str, Any]) -> dict[str, Any]:
    if set(args) - {"item"}:
        raise ReviewError("item_context 只接受 item 参数")
    raw = _text(args.get("item"), 80).strip()
    if not raw:
        raise ReviewError("item_context 需要本批的 line:<id> 或 bank:<id>")
    if ":" not in raw:
        raise ReviewError("item 必须写成 line:<id> 或 bank:<id>")
    kind, item_id = raw.split(":", 1)
    if kind not in {"line", "bank"} or not item_id:
        raise ReviewError("item 必须写成 line:<id> 或 bank:<id>")
    rows = context["_lines"] if kind == "line" else context["_banks"]
    row = next((item for item in rows if item["id"] == item_id), None)
    if row is None:
        raise ReviewError("明细不在本批对账结果中，不能读取任意记录")
    return {
        **row,
        "summary": (
            f"{kind}:{item_id} · {row['ref']} · ¥{row['amount']} · {row['status_label']}"
            + (f"；{row['reason']}" if row["reason"] else "")
            + (f"；候选 {row['candidate_count']} 笔" if kind == "line" and row.get("candidate_count") else "")
        ),
        "meaning": "金额、状态、原行号和候选来自本机对账结果，不是模型改账。",
    }


def _tool_close_basis(context: dict[str, Any]) -> dict[str, Any]:
    counts = context["counts"]
    blocking = context["blocking_items"]
    unresolved = context["_unresolved"]
    actions: list[str] = []
    for item in blocking[:4]:
        reason = item["reason"] or item["status_label"]
        actions.append(f"先处理 {item['target']}:{item['id']}（{item['ref']}，¥{item['amount']}）：{reason}。")
    if unresolved and not blocking:
        actions.append("逐笔确认候选/近似到账；确认前不能把待核对写成已平。")
    difference_minor = int(context["difference_minor"])
    if not unresolved and difference_minor:
        actions.append(f"差额 ¥{context['difference_text']} 仍存在；先解释差额来源，再决定是否关批。")
    if not actions:
        actions.append("没有待核对项；导出未平 CSV/Markdown 留档后，按原流程关批。")
    return {
        "counts": counts,
        "rules": (
            "平台净额、银行到账和退款抵扣由本机规则计算；待核对未清零不能关批；"
            "同额多笔、近似单号、平台未到账和银行多出必须由财务逐笔处理；"
            "模型只做复核建议，接受匹配、标差异和关批必须由人按原流程提交。"
        ),
        "can_close": counts["open_count"] == 0 and context["batch_status"] != "closed",
        "closed": context["batch_status"] == "closed",
        "blocking_items": blocking,
        "actions": actions,
        "limits": LIMITS,
        "summary": (f"{len(blocking)} 项阻断关批，不能直接关批。" if blocking else "没有阻断项，按待核对清单收口。"),
    }


def execute_tool(name: str, args: dict[str, Any], context: dict[str, Any]) -> dict[str, Any]:
    if name not in ALLOWED_TOOLS:
        raise ReviewError(f"未登记的工具：{name}")
    if not isinstance(args, dict):
        raise ReviewError("工具参数必须是对象")
    if name == "finish":
        return {"summary": "规划结束", "finished": True}
    if name not in {"item_context"} and args:
        raise ReviewError(f"{name} 不接受参数")
    if name == "batch_context":
        return _tool_batch_context(context)
    if name == "unresolved_items":
        return _tool_unresolved_items(context)
    if name == "item_context":
        return _tool_item_context(context, args)
    if name == "close_basis":
        return _tool_close_basis(context)
    raise ReviewError(f"未登记的工具：{name}")


def _as_text(value: Any) -> str:
    if isinstance(value, bool):
        return "是" if value else "否"
    if isinstance(value, list):
        return "、".join(str(item) for item in value) if value else "无"
    return str(value)


def _resolve_source(
    context: dict[str, Any],
    history: list[dict[str, Any]],
    source: str,
) -> tuple[str, str] | None:
    source = source.strip()
    if source == "summary":
        return "批次摘要", context["summary"]
    if source.startswith("metric:"):
        label = source.split(":", 1)[1]
        metric = next((item for item in context["metrics"] if item["label"] == label), None)
        if metric is None:
            return None
        return f"指标 · {label}", metric["value"]
    if source.startswith("line:") or source.startswith("bank:"):
        kind, rest = source.split(":", 1)
        item_id, _, field = rest.partition(".")
        rows = context["_lines"] if kind == "line" else context["_banks"]
        row = next((item for item in rows if item["id"] == item_id), None)
        if row is None:
            return None
        field = field or "status"
        allowed = LINE_FIELDS if kind == "line" else BANK_FIELDS
        labels = LINE_FIELD_LABELS if kind == "line" else BANK_FIELD_LABELS
        if field not in allowed:
            return None
        return (
            f"{'平台行' if kind == 'line' else '银行行'} · {item_id} · {labels.get(field, field)}",
            _as_text(row.get(field, "")),
        )
    if source.startswith("tool:"):
        try:
            step_no = int(source.split(":", 1)[1])
        except ValueError:
            return None
        step = next((item for item in history if int(item.get("step", 0)) == step_no), None)
        if step is None or step.get("error"):
            return None
        return f"工具 {step['tool']} 第 {step_no} 步", str(step.get("summary") or "")[:200]
    return None


def _normalize_citations(
    context: dict[str, Any],
    history: list[dict[str, Any]],
    raw: list[Citation],
) -> tuple[list[dict[str, str]], list[str]]:
    citations: list[dict[str, str]] = []
    dropped: list[str] = []
    seen: set[str] = set()
    for citation in raw:
        source = citation.source.strip()
        if not source or source in seen:
            continue
        resolved = _resolve_source(context, history, source)
        if resolved is None:
            dropped.append(source)
            continue
        label, value = resolved
        citations.append({"source": source, "label": label, "value": value})
        seen.add(source)
    return citations, dropped


SEVERITY_RANK = {"none": 0, "low": 1, "medium": 2, "high": 3}


def _floor(context: dict[str, Any]) -> str:
    counts = context["counts"]
    if context["batch_status"] == "closed":
        return "none"
    if counts["blocking_count"]:
        return "high"
    if counts["open_count"]:
        return "medium"
    if context["difference_minor"] or (counts["ignored_line_count"] + counts["ignored_bank_count"]):
        return "medium" if context["difference_minor"] else "low"
    return "none"


def _guard_close_text(text: str, blocking: bool) -> str:
    if not blocking:
        return text
    text = re.sub(r"(?<!不)可以直接关批", "不能直接关批", text)
    text = re.sub(r"(?<!不)可直接关批", "不能直接关批", text)
    text = re.sub(r"(?<!不)可以先关批", "不能先关批", text)
    text = re.sub(r"(?<!不)可以关批", "不能关批", text)
    text = re.sub(r"(?<!不)可关批", "不能关批", text)
    text = re.sub(r"(?<!不)已经对平", "还没有对平", text)
    return text


def _parse_judgment(
    payload: dict[str, Any],
    context: dict[str, Any],
    history: list[dict[str, Any]],
) -> dict[str, Any]:
    try:
        judgment = Judgment.model_validate(payload)
    except ValidationError as exc:
        raise ReviewError(f"模型判断字段不符合约定：{exc.errors()[0].get('msg', '校验失败')}") from None
    citations, dropped = _normalize_citations(context, history, judgment.citations)
    floor = _floor(context)
    severity: str = judgment.severity
    if floor == "none":
        severity = "none"
    elif SEVERITY_RANK[severity] < SEVERITY_RANK[floor]:
        severity = floor
    counts = context["counts"]
    blocking = bool(counts["blocking_count"])
    uncertainties = [str(item)[:400] for item in judgment.uncertainties] + [f"来源未定位：{item}" for item in dropped]
    if blocking:
        note = f"当前有 {counts['blocking_count']} 项阻断关批，不能写成可以直接关批或已经对平。"
        if not any("阻断" in item or "不能" in item for item in uncertainties):
            uncertainties.append(note)
    if not any("流水" in item or "平台" in item for item in uncertainties):
        uncertainties.append(LIMITS)
    return {
        "severity": severity,
        "categories": [str(item)[:60] for item in judgment.categories],
        "rationale": _guard_close_text(judgment.rationale, blocking),
        "citations": citations,
        "uncertainties": uncertainties,
    }


def _parse_explanation(
    payload: dict[str, Any],
    context: dict[str, Any],
    history: list[dict[str, Any]],
) -> dict[str, Any]:
    try:
        explanation = Explanation.model_validate(payload)
    except ValidationError as exc:
        raise ReviewError(f"模型解释字段不符合约定：{exc.errors()[0].get('msg', '校验失败')}") from None
    citations, dropped = _normalize_citations(context, history, explanation.citations)
    counts = context["counts"]
    fact = (
        f"领域层结果：{counts['line_count']} 条平台、{counts['bank_count']} 条银行；"
        f"待核对 {counts['open_count']} 项，其中 {counts['blocking_count']} 项阻断关批；"
        f"差额 ¥{context['difference_text']}。"
    )
    blocking = bool(counts["blocking_count"])
    points = [fact] + [_guard_close_text(str(item)[:500], blocking) for item in explanation.points]
    uncertainty = explanation.uncertainty
    if dropped:
        uncertainty = (uncertainty + "；" if uncertainty else "") + f"来源未定位：{', '.join(dropped)}"
    if not uncertainty:
        uncertainty = LIMITS
    return {
        "summary": _guard_close_text(explanation.summary, blocking),
        "points": points,
        "citations": citations,
        "uncertainty": uncertainty,
    }


def _append_block(body: str, text: str) -> str:
    if not text or text in body:
        return body
    room = MAX_TEXT - len(text) - 2
    if room <= 0:
        return text[:MAX_TEXT]
    return (body[:room].rstrip() + "\n\n" + text).strip()


def _replace_section(body: str, heading: str, content: str) -> str:
    marker = f"## {heading}"
    lines = body.splitlines()
    out: list[str] = []
    skipping = False
    found = False
    for line in lines:
        if line.strip().startswith("## "):
            if line.strip() == marker:
                out.append(marker)
                out.append(content)
                out.append("")
                skipping = True
                found = True
                continue
            skipping = False
        if not skipping:
            out.append(line)
    if not found:
        out.append("")
        out.append(marker)
        out.append(content)
    return "\n".join(out).strip()


def _ensure_sections(body: str, context: dict[str, Any]) -> str:
    counts = context["counts"]
    blocking = bool(counts["blocking_count"])
    unsafe_close = any(
        phrase in body for phrase in ("可以直接关批", "可直接关批", "可以先关批", "可以关批", "可关批", "已经对平")
    )
    facts = (
        f"{counts['line_count']} 条平台、{counts['bank_count']} 条银行；"
        f"待核对 {counts['open_count']} 项，其中 {counts['blocking_count']} 项阻断关批；"
        f"差额 ¥{context['difference_text']}。"
    )
    actions = _tool_close_basis(context)["actions"]
    body = _guard_close_text(body, blocking)
    body = _replace_section(body, "当前批次", facts)
    if blocking:
        body = _replace_section(body, "关批前必须处理", "；".join(actions))
    sections = [
        ("关批前必须处理", "；".join(actions) if actions else "按待核对清单逐项处理。"),
        (
            "交给复核人",
            "交接本页、未平 CSV/Markdown、平台与银行原始文件名摘要和每条未平项的原行号；"
            "任何接受匹配、标差异或关批仍需财务按原流程提交。",
        ),
        ("边界", LIMITS),
    ]
    for heading, content in sections:
        if f"## {heading}" not in body:
            body = _append_block(body, f"## {heading}\n{content}")
    if blocking and unsafe_close:
        body = _append_block(body, "更正：当前仍有阻断项，不能写成“可以直接关批”或“已经对平”。")
    return body[:MAX_TEXT]


def _parse_memo(
    payload: dict[str, Any],
    context: dict[str, Any],
    history: list[dict[str, Any]],
) -> dict[str, Any]:
    try:
        memo = Memo.model_validate(payload)
    except ValidationError as exc:
        raise ReviewError(f"模型生成字段不符合约定：{exc.errors()[0].get('msg', '校验失败')}") from None
    citations, dropped = _normalize_citations(context, history, memo.citations)
    body = _ensure_sections(memo.body.strip(), context)
    if not body:
        raise ReviewError("模型没有生成可保存的回款复核单")
    return {
        "title": memo.title,
        "body": body,
        "citations": citations,
        "dropped_sources": dropped,
        "saved_at": "",
        "edited_at": "",
    }


def run_review(
    view: dict[str, Any], client: ModelClient, model_label: str = "", tool_executor: Callable[..., Any] | None = None
) -> dict[str, Any]:
    tool_call = tool_executor or execute_tool

    context = build_context(view)
    public = _public_context(context)
    first = tool_call("batch_context", {}, context)
    history: list[dict[str, Any]] = [
        {
            "step": 1,
            "tool": "batch_context",
            "args": {},
            "summary": first["quick_summary"],
            "result": first,
        }
    ]
    stop_reason = "max_steps"
    for step_no in range(2, MAX_STEPS + 1):
        try:
            raw = client.plan_trace(public, history)
            decision = PlanDecision.model_validate(raw)
        except ModelError:
            raise
        except ValidationError:
            stop_reason = "invalid_action"
            break
        if decision.action == "finish":
            stop_reason = "finished"
            history.append(
                {
                    "step": step_no,
                    "tool": "finish",
                    "args": {},
                    "summary": decision.reason or "模型判断资料已足够，结束规划",
                    "result": {},
                }
            )
            break
        key_args = json.dumps(decision.args, ensure_ascii=False, sort_keys=True)
        if any(
            item["tool"] == decision.action
            and json.dumps(item.get("args", {}), ensure_ascii=False, sort_keys=True) == key_args
            for item in history
        ):
            stop_reason = "duplicate_action"
            history.append(
                {
                    "step": step_no,
                    "tool": decision.action,
                    "args": decision.args,
                    "error": "重复调用同一工具和参数，已停止",
                    "summary": "重复动作，已停止",
                }
            )
            break
        try:
            tool_result = tool_call(decision.action, decision.args, context)
        except ReviewError as exc:
            stop_reason = "tool_error"
            history.append(
                {
                    "step": step_no,
                    "tool": decision.action,
                    "args": decision.args,
                    "error": str(exc),
                    "summary": f"工具失败：{exc}",
                }
            )
            continue
        history.append(
            {
                "step": step_no,
                "tool": decision.action,
                "args": decision.args,
                "summary": str(tool_result.get("summary") or "工具返回结果"),
                "result": tool_result,
            }
        )
    judgment = _parse_judgment(client.judge_trace(public, history), context, history)
    explanation = _parse_explanation(client.explain_trace(public, history, judgment), context, history)
    memo = _parse_memo(client.generate_memo(public, history, judgment, explanation), context, history)
    severity_label_ = {
        "none": "可以对平关批",
        "low": "已平，有已解释差异",
        "medium": "先核对再关批",
        "high": "不能关批",
    }.get(judgment["severity"], judgment["severity"])
    return {
        "mode": "payout-match-review",
        "source_batch_id": context["batch_id"],
        "source": context["source"],
        "title": f"回款复核 · {context['title']}",
        "status": context["status"],
        "status_label": context["status_label"],
        "revision": 1,
        "created_at": datetime.now(timezone.utc).isoformat(),
        "model_label": model_label,
        "sent_scope": {
            "fields": "批次名称、平台/店铺、银行账户掩码、币种、对账计数、差额、平台净额行、银行到账行、工具返回",
            "excluded": ("CSV 原文与原始行对象、平台/银行源文件名、模型 Base URL、模型名、Key、设置文件、服务器路径"),
        },
        "judgment": judgment,
        "explanation": explanation,
        "memo": memo,
        "tool_trace": history,
        "stop_reason": stop_reason,
        "severity_label": severity_label_,
        "metrics": context["metrics"],
        "counts": context["counts"],
        "summary": f"{severity_label_} · {judgment['rationale'][:80]}",
    }


def normalize_memo_body(view: dict[str, Any], body: str) -> str:
    """页面手工编辑后仍按同一结构补段、拦阻断措辞。"""
    context = build_context(view)
    cleaned = str(body or "").strip()
    if len(cleaned) > MAX_TEXT:
        cleaned = cleaned[:MAX_TEXT].rstrip()
    if not cleaned:
        raise ReviewError("复核单正文不能为空")
    return _ensure_sections(cleaned, context)


def review_markdown(review: dict[str, Any]) -> str:
    memo = review.get("memo") or {}
    judgment = review.get("judgment") or {}
    explanation = review.get("explanation") or {}
    lines = [
        f"# {memo.get('title', '回款复核单')}",
        "",
        f"- 批次：{review.get('source', {}).get('batch_id', '')}",
        f"- 判断：{review.get('severity_label', '')}",
        f"- 批次状态：{review.get('status', '')}（{review.get('status_label', '')}）",
        "",
        "## 判断",
        "",
        str(judgment.get("rationale", "")),
        "",
    ]
    for item in judgment.get("uncertainties", []):
        lines.append(f"- 待核实：{item}")
    lines += ["", "### 判断引用", ""]
    for item in judgment.get("citations", []):
        lines.append(f"- `{item['source']}` · {item['label']}：{item['value']}")
    lines += ["", "## 解释", "", str(explanation.get("summary", "")), ""]
    for item in explanation.get("points", []):
        lines.append(f"- {item}")
    if explanation.get("uncertainty"):
        lines += ["", f"待核实：{explanation['uncertainty']}"]
    lines += ["", "## 工具轨迹", "", "| 步 | 工具 | 返回摘要 | 错误 |", "| --- | --- | --- | --- |"]
    for step in review.get("tool_trace", []):
        lines.append(
            f"| {step.get('step', '')} | `{step.get('tool', '')}` | "
            f"{str(step.get('summary', '')).replace('|', '/')} | {str(step.get('error', '') or '').replace('|', '/')} |"
        )
    lines += ["", "## 回款复核单", "", str(memo.get("body", "")), ""]
    if memo.get("edited_at"):
        lines.append(f"最后编辑：{memo['edited_at']}")
    return "\n".join(lines).rstrip() + "\n"


__all__ = [
    "ALLOWED_TOOLS",
    "Citation",
    "Explanation",
    "Judgment",
    "Memo",
    "PlanDecision",
    "ReviewError",
    "build_context",
    "execute_tool",
    "review_markdown",
    "run_review",
]
