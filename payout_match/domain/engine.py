"""平台净额与银行到账：整数分、单号优先、重复不合并。"""
from __future__ import annotations

from decimal import Decimal
from typing import Any

from ._base import DomainError, finish, list_section, rows, table_section


def cents(value: str, field: str) -> int:
    try:
        return int((Decimal(value.strip()) * 100).quantize(Decimal("1")))
    except Exception:
        raise DomainError(f"{field} 不是有效金额：{value!r}") from None


def run(fields: dict[str, Any]) -> dict[str, Any]:
    platform = rows(str(fields.get("platform", "")), ("order", "net", "date", "batch"), "平台结算")
    bank = rows(str(fields.get("bank", "")), ("ref", "amount", "date"), "银行流水")
    used = set()
    out, pending = [], []
    for p in platform:
        net = cents(p["net"], "平台净额")
        candidates = [(i, b) for i, b in enumerate(bank) if i not in used and b["ref"] == p["order"] and cents(b["amount"], "银行金额") == net]
        if not candidates:
            if net < 0:
                out.append([p["order"], f"{net / 100:.2f}", "退款", "无需到账", "已解释"])
            else:
                pending.append(f"{p['order']}：没有同单号同金额的到账")
                out.append([p["order"], f"{net / 100:.2f}", "—", "未匹配", "待核对"])
            continue
        if len(candidates) > 1:
            pending.append(f"{p['order']}：同单号同金额有 {len(candidates)} 笔，需人工选一笔")
            out.append([p["order"], f"{net / 100:.2f}", f"{len(candidates)} 笔", "重复", "待核对"])
            continue
        i, b = candidates[0]
        used.add(i)
        out.append([p["order"], f"{net / 100:.2f}", f"{b['amount']}", b["date"], "已匹配"])
    extras = [b for i, b in enumerate(bank) if i not in used]
    for b in extras:
        pending.append(f"银行 {b['ref']} {b['amount']}：找不到对应平台单")
    status = "partial" if pending else "ok"
    summary = f"{len(platform) - len([x for x in out if x[4] == '待核对'])} 笔已匹配，{len(pending)} 项待核对。"
    sections = [table_section("逐笔匹配", ["平台单号", "净额", "银行", "日期", "状态"], out),
                list_section("待核对", pending or ["全部平账。"])]
    return finish(status, "平台回款对账", summary,
                  [{"label": "平台笔数", "value": str(len(platform))}, {"label": "银行流水", "value": str(len(bank))},
                   {"label": "待核对", "value": str(len(pending)), "tone": "bad" if pending else "good"}],
                  sections, "回款差异.csv", ["order", "net", "bank", "date", "status"], out)
