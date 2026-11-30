"""平台净额、银行到账与人工决定的对账规则。纯函数，不导入数据库或 Web。"""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from typing import Any

from .models import BankEntry, MatchDecision, PayoutBatch, PayoutLine


class DomainError(ValueError):
    """用户可纠正的业务错误。"""


LINE_STATUS = {
    "matched": "已匹配",
    "refund": "退款抵扣",
    "candidate": "有候选",
    "near": "近似候选",
    "ambiguous": "多笔同额",
    "missing": "平台未到账",
    "ignored": "已标差异",
}

BANK_STATUS = {
    "matched": "已匹配",
    "candidate": "待确认",
    "extra": "银行多出",
    "ignored": "已标差异",
}

OPEN_REASON = {
    "missing": "平台有净额，银行没有到账",
    "near": "金额相同但单号不同，需人工确认",
    "ambiguous": "同单号同金额有多笔，需人工选择",
    "candidate": "有候选到账，待确认",
    "extra": "银行有到账，平台没有对应净额",
}


def parse_minor(value: Any, field: str, *, unit: str = "yuan", allow_negative: bool = False) -> int:
    """把金额转换为整数分。unit=cent 时按整数分读取，不做再换算。"""
    text = str(value or "").strip()
    if not text:
        raise DomainError(f"{field}不能为空")
    negative = text.startswith("(") and text.endswith(")")
    if negative:
        text = text[1:-1]
    text = (
        text.replace(" ", "").replace(",", "").replace("¥", "").replace("￥", "").replace("CNY", "").replace("RMB", "")
    )
    try:
        if "e" in text.lower():
            raise DomainError(f"{field}不能使用科学计数法：{value!r}")
        amount = Decimal(text)
    except (InvalidOperation, ValueError):
        raise DomainError(f"{field}不是有效金额：{value!r}") from None
    except DomainError:
        raise
    if negative:
        amount = -amount
    if not amount.is_finite():
        raise DomainError(f"{field}不是有限金额：{value!r}")
    if unit == "cent":
        if amount != amount.to_integral_value():
            raise DomainError(f"{field}按分导入时必须是整数：{value!r}")
        minor = int(amount)
    elif unit == "yuan":
        exponent = amount.as_tuple().exponent
        if not isinstance(exponent, int) or exponent < -2:
            raise DomainError(f"{field}最多两位小数：{value!r}")
        minor = int(amount * 100)
        if Decimal(minor) / 100 != amount:
            raise DomainError(f"{field}精度超出分：{value!r}")
    else:
        raise DomainError(f"未知金额单位：{unit}")
    if not allow_negative and minor < 0:
        raise DomainError(f"{field}不能为负数：{value!r}")
    return minor


def format_minor(minor: int) -> str:
    return f"{minor / 100:,.2f}"


def parse_date(value: Any, field: str) -> str:
    text = str(value or "").strip()
    if not text:
        raise DomainError(f"{field}不能为空")
    for fmt in ("%Y-%m-%d", "%Y/%m/%d", "%Y.%m.%d", "%Y%m%d"):
        try:
            return datetime.strptime(text[:10] if fmt != "%Y%m%d" else text[:8], fmt).date().isoformat()
        except ValueError:
            continue
    raise DomainError(f"{field}不是有效日期：{value!r}，请用 YYYY-MM-DD")


def day_gap(left: str, right: str) -> int:
    return abs((date.fromisoformat(left) - date.fromisoformat(right)).days)


def build_line(
    *,
    line_id: str,
    batch_id: str,
    order_ref: Any,
    occurred_on: Any,
    source_row: int,
    net_value: Any = None,
    gross_value: Any = None,
    fee_value: Any = None,
    refund_value: Any = None,
    unit: str = "yuan",
    raw: dict | None = None,
) -> PayoutLine:
    order = str(order_ref or "").strip()
    if not order:
        raise DomainError(f"第 {source_row} 行：订单号不能为空")
    day = parse_date(occurred_on, f"第 {source_row} 行日期")
    net = (
        parse_minor(net_value, f"第 {source_row} 行净额", unit=unit, allow_negative=True)
        if net_value not in (None, "")
        else None
    )
    has_parts = any(v not in (None, "") for v in (gross_value, fee_value, refund_value))
    if has_parts and all(v not in (None, "") for v in (gross_value, fee_value, refund_value)):
        gross = parse_minor(gross_value, f"第 {source_row} 行商品金额", unit=unit)
        fee = parse_minor(fee_value, f"第 {source_row} 行手续费", unit=unit)
        refund = parse_minor(refund_value, f"第 {source_row} 行退款", unit=unit)
        computed = gross - fee - refund
        if net is not None and computed != net:
            raise DomainError(
                f"第 {source_row} 行净额不一致：商品 {format_minor(gross)} - 手续费 {format_minor(fee)} "
                f"- 退款 {format_minor(refund)} = {format_minor(computed)}，表内写 {format_minor(net)}"
            )
        net = computed
    elif has_parts:
        raise DomainError(f"第 {source_row} 行：商品金额、手续费、退款三列要么都填，要么只填净额")
    elif net is None:
        raise DomainError(f"第 {source_row} 行：缺少净额")
    else:
        gross = max(net, 0)
        fee = 0
        refund = max(-net, 0)
    return PayoutLine(
        id=line_id,
        batch_id=batch_id,
        order_ref=order,
        gross_minor=gross,
        fee_minor=fee,
        refund_minor=refund,
        net_minor=net,
        occurred_on=day,
        source_row=source_row,
        raw=raw or {},
    )


def build_bank(
    *,
    entry_id: str,
    batch_id: str,
    bank_ref: Any,
    amount_value: Any,
    occurred_on: Any,
    source_row: int,
    unit: str = "yuan",
    raw: dict | None = None,
) -> BankEntry:
    ref = str(bank_ref or "").strip()
    if not ref:
        raise DomainError(f"第 {source_row} 行：银行流水号/订单号不能为空")
    amount = parse_minor(amount_value, f"第 {source_row} 行银行金额", unit=unit)
    if amount == 0:
        raise DomainError(f"第 {source_row} 行：银行到账金额不能为 0")
    day = parse_date(occurred_on, f"第 {source_row} 行银行日期")
    return BankEntry(
        id=entry_id,
        batch_id=batch_id,
        bank_ref=ref,
        amount_minor=amount,
        occurred_on=day,
        source_row=source_row,
        raw=raw or {},
    )


def validate_accept(line: PayoutLine, bank: BankEntry, line_decided: bool, bank_decided: bool) -> None:
    if line.is_refund:
        raise DomainError("退款抵扣行不需要银行到账，不能接受匹配")
    if line_decided or bank_decided:
        raise DomainError("这一行或这笔银行到账已经处理过，请刷新后重试")
    if line.net_minor <= 0:
        raise DomainError("平台净额必须大于 0 才能接受到账")
    if bank.amount_minor != line.net_minor:
        raise DomainError(
            f"金额不一致：平台净额 {format_minor(line.net_minor)}，银行到账 {format_minor(bank.amount_minor)}"
        )


def reconcile(
    batch: PayoutBatch,
    lines: list[PayoutLine],
    banks: list[BankEntry],
    decisions: list[MatchDecision],
) -> dict[str, Any]:
    decision_map = {(item.target_type, item.target_id): item for item in decisions}
    line_rows: list[dict[str, Any]] = []
    bank_rows: list[dict[str, Any]] = []
    bank_candidate_ids: set[str] = set()

    for line in lines:
        decision = decision_map.get(("line", line.id))
        candidates: list[dict[str, Any]] = []
        if decision:
            status = "matched" if decision.state == "accepted" else "ignored"
            counterpart = decision.counterpart_id
        elif line.is_refund:
            status = "refund"
            counterpart = ""
        else:
            exact = [
                b
                for b in banks
                if not decision_map.get(("bank", b.id))
                and b.bank_ref == line.order_ref
                and b.amount_minor == line.net_minor
            ]
            near = [
                b
                for b in banks
                if not decision_map.get(("bank", b.id))
                and b.amount_minor == line.net_minor
                and b.bank_ref != line.order_ref
                and day_gap(b.occurred_on, line.occurred_on) <= 5
            ]
            candidates = [{"entry": b, "kind": "exact"} for b in exact] + [{"entry": b, "kind": "near"} for b in near]
            bank_candidate_ids.update(b.id for b in exact)
            bank_candidate_ids.update(b.id for b in near)
            if len(exact) > 1:
                status = "ambiguous"
            elif len(exact) == 1:
                status = "candidate"
            elif near:
                status = "near"
            else:
                status = "missing"
            counterpart = ""
        line_rows.append(
            {
                "line": line,
                "status": status,
                "status_label": LINE_STATUS[status],
                "counterpart_id": counterpart,
                "candidates": candidates,
                "amount_text": format_minor(line.net_minor),
                "gross_text": format_minor(line.gross_minor),
                "fee_text": format_minor(line.fee_minor),
                "refund_text": format_minor(line.refund_minor),
                "reason": OPEN_REASON.get(status, ""),
                "can_ignore": status in {"missing", "near", "ambiguous", "candidate"},
            }
        )

    for bank in banks:
        decision = decision_map.get(("bank", bank.id))
        if decision:
            status = "matched" if decision.state == "accepted" else "ignored"
            counterpart = decision.counterpart_id
        elif bank.id in bank_candidate_ids:
            status = "candidate"
            counterpart = ""
        else:
            status = "extra"
            counterpart = ""
        bank_rows.append(
            {
                "bank": bank,
                "status": status,
                "status_label": BANK_STATUS[status],
                "counterpart_id": counterpart,
                "amount_text": format_minor(bank.amount_minor),
                "reason": OPEN_REASON.get(status, ""),
                "can_ignore": status == "extra",
            }
        )

    matched_lines = [row for row in line_rows if row["status"] == "matched"]
    matched_banks = [row for row in bank_rows if row["status"] == "matched"]
    pending_lines = [row for row in line_rows if row["status"] in {"candidate", "near", "ambiguous", "missing"}]
    pending_banks = [row for row in bank_rows if row["status"] in {"candidate", "extra"}]
    platform_due = sum(row["line"].net_minor for row in line_rows if row["line"].net_minor > 0)
    bank_total = sum(row["bank"].amount_minor for row in bank_rows)
    matched_minor = sum(row["line"].net_minor for row in matched_lines)
    refund_minor = sum(abs(row["line"].net_minor) for row in line_rows if row["status"] == "refund")
    open_platform = sum(row["line"].net_minor for row in pending_lines if row["line"].net_minor > 0)
    open_bank = sum(row["bank"].amount_minor for row in pending_banks)
    difference = bank_total - platform_due
    unresolved = [
        {
            "kind": "platform",
            "kind_label": "平台净额",
            "target_id": row["line"].id,
            "ref": row["line"].order_ref,
            "amount_minor": row["line"].net_minor,
            "amount_text": row["amount_text"],
            "date": row["line"].occurred_on,
            "source_row": row["line"].source_row,
            "status": row["status_label"],
            "reason": row["reason"],
        }
        for row in pending_lines
    ] + [
        {
            "kind": "bank",
            "kind_label": "银行到账",
            "target_id": row["bank"].id,
            "ref": row["bank"].bank_ref,
            "amount_minor": row["bank"].amount_minor,
            "amount_text": row["amount_text"],
            "date": row["bank"].occurred_on,
            "source_row": row["bank"].source_row,
            "status": row["status_label"],
            "reason": row["reason"],
        }
        for row in pending_banks
    ]
    open_count = len(pending_lines) + len(pending_banks)
    return {
        "batch": batch,
        "lines": line_rows,
        "banks": bank_rows,
        "summary": {
            "line_count": len(lines),
            "bank_count": len(banks),
            "matched_count": len(matched_lines),
            "matched_bank_count": len(matched_banks),
            "pending_line_count": len(pending_lines),
            "pending_bank_count": len(pending_banks),
            "refund_count": sum(1 for row in line_rows if row["status"] == "refund"),
            "ignored_line_count": sum(1 for row in line_rows if row["status"] == "ignored"),
            "ignored_bank_count": sum(1 for row in bank_rows if row["status"] == "ignored"),
            "platform_due_minor": platform_due,
            "platform_due_text": format_minor(platform_due),
            "bank_total_minor": bank_total,
            "bank_total_text": format_minor(bank_total),
            "matched_minor": matched_minor,
            "matched_text": format_minor(matched_minor),
            "open_platform_minor": open_platform,
            "open_platform_text": format_minor(open_platform),
            "open_bank_minor": open_bank,
            "open_bank_text": format_minor(open_bank),
            "refund_minor": refund_minor,
            "refund_text": format_minor(refund_minor),
            "difference_minor": difference,
            "difference_text": format_minor(difference),
            "open_count": open_count,
            "can_close": open_count == 0,
        },
        "unresolved": unresolved,
    }
