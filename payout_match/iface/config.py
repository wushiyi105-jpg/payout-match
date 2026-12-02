"""产品配置：文案、样例、主题和 AI 允许的映射字段。"""

from typing import Any

PRODUCT: dict[str, Any] = {
    "name": "Payout Match",
    "scope": "local",
    "slug": "payout-match",
    "pkg": "payout_match",
    "cn": "平台回款对账",
    "kicker": "平台结算 × 银行到账",
    "headline": "平台说打了，银行说少了，差在哪一笔。",
    "headline_lines": ["平台说打了，", "银行说少了，", "差在哪一笔。"],
    "deck": "把平台净额、手续费、退款和银行到账放在一张双边台上；单号先匹配，金额和日期接近的留给人确认，差额可以直接点回 CSV 原行。",
    "action": "核对这批回款",
    "steps": ["导入两边 CSV", "确认列与金额单位", "逐笔接受或标差异", "导出未平项"],
    "theme": {
        "bg": "#f2eee4",
        "surface": "#fffdf7",
        "ink": "#202722",
        "muted": "#67706a",
        "line": "#d7d0bf",
        "accent": "#8a4d24",
        "accent2": "#216a5b",
        "radius": "3px",
        "font": "system-ui, -apple-system, 'Segoe UI', sans-serif",
        "serif": "Georgia, 'Times New Roman', serif",
    },
    "layout": "ledger",
    "sample_platform": (
        "order,date,batch,gross,fee,refund,net\n"
        "O-1001,2026-11-25,A,138.00,10.00,0.00,128.00\n"
        "O-1002,2026-11-25,A,80.00,6.50,9.00,64.50\n"
        "O-1003,2026-11-25,A,0.00,0.00,12.00,-12.00"
    ),
    "sample_bank": ("ref,date,amount\nO-1001,2026-11-25,128.00\nO-1001,2026-11-25,128.00\nO-1002,2026-11-25,64.50"),
    "sample_meta": {
        "label": "2026-11-25 · 抖音结算 A",
        "platform": "抖音电商",
        "account": "青禾家居旗舰店",
        "bank_account": "招商银行 · 尾号 6225",
        "currency": "CNY",
        "timezone": "Asia/Shanghai",
        "amount_unit": "yuan",
    },
    "ai_fields": [
        {"name": "order", "label": "平台订单号列", "hint": "例如 order / 订单号"},
        {"name": "net", "label": "平台净额列", "hint": "例如 net / 结算金额"},
        {"name": "date", "label": "平台结算日期列", "hint": "例如 date / 结算日期"},
        {"name": "batch", "label": "平台批次列", "hint": "可留空"},
        {"name": "gross", "label": "商品金额列", "hint": "有净额拆分时填"},
        {"name": "fee", "label": "手续费列", "hint": "有净额拆分时填"},
        {"name": "refund", "label": "退款列", "hint": "有净额拆分时填"},
        {"name": "ref", "label": "银行订单/摘要列", "hint": "例如 ref / 摘要"},
        {"name": "amount", "label": "银行金额列", "hint": "例如 amount / 入账金额"},
        {"name": "bank_date", "label": "银行日期列", "hint": "例如 date / 入账日期"},
        {"name": "amount_unit", "label": "金额单位", "hint": "元 或 分"},
        {"name": "timezone", "label": "时区", "hint": "例如 Asia/Shanghai"},
    ],
}
