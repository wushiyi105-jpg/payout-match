"""CSV 表头识别、列映射与导入解析。只处理文本，不碰数据库。"""

from __future__ import annotations

import csv
import io
from typing import Any

from .matching import DomainError, build_bank, build_line

PLATFORM_ALIASES: dict[str, tuple[str, ...]] = {
    "order": ("order", "order_no", "order_number", "订单号", "订单编号", "子订单号", "外部订单号"),
    "net": ("net", "net_amount", "settle_amount", "settlement", "结算金额", "应结金额", "入账金额", "净额"),
    "date": ("date", "settle_date", "payment_date", "结算日期", "入账日期", "交易日期"),
    "batch": ("batch", "batch_id", "settlement_batch", "结算批次", "批次"),
    "gross": ("gross", "gross_amount", "goods_amount", "商品金额", "订单金额"),
    "fee": ("fee", "fee_amount", "commission", "佣金", "手续费", "平台服务费"),
    "refund": ("refund", "refund_amount", "退款", "退款金额"),
}

BANK_ALIASES: dict[str, tuple[str, ...]] = {
    "ref": ("ref", "reference", "order", "order_no", "摘要", "备注", "订单号", "流水号", "用途"),
    "amount": ("amount", "credit", "credit_amount", "入账金额", "金额", "到账金额"),
    "date": ("date", "value_date", "trade_date", "入账日期", "交易日期", "记账日期"),
    "bank_ref": ("bank_ref", "transaction_id", "bank_txn_id", "交易流水号", "银行流水号"),
}

REQUIRED = {
    "platform": ("order", "net", "date"),
    "bank": ("ref", "amount", "date"),
}

LABELS = {
    "order": "订单号",
    "net": "平台净额",
    "date": "结算日期",
    "batch": "平台批次",
    "gross": "商品金额",
    "fee": "手续费",
    "refund": "退款金额",
    "ref": "银行订单/摘要",
    "amount": "银行金额",
    "bank_ref": "银行流水号",
}


def _clean_header(value: str) -> str:
    return value.replace("\ufeff", "").strip()


def read_rows(text: str, label: str) -> tuple[list[str], list[dict[str, str]]]:
    text = (text or "").replace("\ufeff", "").strip()
    if not text:
        raise DomainError(f"{label}为空；请上传或粘贴 CSV")
    reader = csv.DictReader(io.StringIO(text))
    if not reader.fieldnames:
        raise DomainError(f"{label}缺少表头")
    headers = [_clean_header(name) for name in reader.fieldnames]
    if any(not name for name in headers):
        raise DomainError(f"{label}存在空表头；请补列名后重试")
    result: list[dict[str, str]] = []
    for line_number, raw in enumerate(reader, start=2):
        cleaned = {_clean_header(k): (v or "").strip() for k, v in raw.items() if k is not None}
        if not any(cleaned.values()):
            continue
        cleaned["_source_row"] = str(line_number)
        result.append(cleaned)
    if not result:
        raise DomainError(f"{label}没有数据行")
    return headers, result


def suggest_mapping(headers: list[str], kind: str) -> dict[str, str]:
    aliases = PLATFORM_ALIASES if kind == "platform" else BANK_ALIASES
    lower = {header.lower(): header for header in headers}
    mapping: dict[str, str] = {}
    for field, names in aliases.items():
        for name in names:
            if name.lower() in lower:
                mapping[field] = lower[name.lower()]
                break
    return mapping


def preview(text: str, kind: str) -> dict[str, Any]:
    label = "平台结算" if kind == "platform" else "银行流水"
    headers, rows = read_rows(text, label)
    mapping = suggest_mapping(headers, kind)
    missing = [LABELS[field] for field in REQUIRED[kind] if not mapping.get(field)]
    return {
        "kind": kind,
        "headers": headers,
        "rows": rows[:3],
        "row_count": len(rows),
        "mapping": mapping,
        "missing": missing,
        "ready": not missing,
    }


def _pick(row: dict[str, str], mapping: dict[str, str], field: str) -> str:
    header = mapping.get(field, "")
    return str(row.get(header, "")).strip() if header else ""


def parse_platform(
    text: str,
    mapping: dict[str, str],
    *,
    batch_id: str,
    amount_unit: str = "yuan",
    id_prefix: str = "ln",
) -> list[Any]:
    missing = [LABELS[field] for field in REQUIRED["platform"] if not mapping.get(field)]
    if missing:
        raise DomainError(f"平台结算缺少映射：{', '.join(missing)}")
    _, rows = read_rows(text, "平台结算")
    lines = []
    seen: set[str] = set()
    for index, row in enumerate(rows, start=1):
        order = _pick(row, mapping, "order")
        if order in seen:
            raise DomainError(f"第 {row['_source_row']} 行：订单号 {order} 重复；同一结算批次不允许重复订单")
        seen.add(order)
        line = build_line(
            line_id=f"{id_prefix}-{index:03d}",
            batch_id=batch_id,
            order_ref=order,
            occurred_on=_pick(row, mapping, "date"),
            source_row=int(row["_source_row"]),
            net_value=_pick(row, mapping, "net") if mapping.get("net") else None,
            gross_value=_pick(row, mapping, "gross") if mapping.get("gross") else None,
            fee_value=_pick(row, mapping, "fee") if mapping.get("fee") else None,
            refund_value=_pick(row, mapping, "refund") if mapping.get("refund") else None,
            unit=amount_unit,
            raw={k: v for k, v in row.items() if k != "_source_row"},
        )
        lines.append(line)
    return lines


def parse_bank(
    text: str,
    mapping: dict[str, str],
    *,
    batch_id: str,
    amount_unit: str = "yuan",
    id_prefix: str = "bk",
) -> list[Any]:
    missing = [LABELS[field] for field in REQUIRED["bank"] if not mapping.get(field)]
    if missing:
        raise DomainError(f"银行流水缺少映射：{', '.join(missing)}")
    _, rows = read_rows(text, "银行流水")
    entries = []
    for index, row in enumerate(rows, start=1):
        entries.append(
            build_bank(
                entry_id=f"{id_prefix}-{index:03d}",
                batch_id=batch_id,
                bank_ref=_pick(row, mapping, "ref"),
                amount_value=_pick(row, mapping, "amount"),
                occurred_on=_pick(row, mapping, "date"),
                source_row=int(row["_source_row"]),
                unit=amount_unit,
                raw={k: v for k, v in row.items() if k != "_source_row"},
            )
        )
    return entries
