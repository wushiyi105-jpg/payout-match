"""产品配置：文案、字段、样例和主题只在这里改。"""

PRODUCT = {
  "name": "Payout Match",
  "scope": "local",
  "slug": "payout-match",
  "pkg": "payout_match",
  "cn": "回款对账",
  "kicker": "平台实收与银行到账",
  "headline": "平台说打了，银行说少了，差在哪一笔。",
  "deck": "平台净额与银行入账按单号和金额对齐；同日同额不自动合并，未确认的匹配留在待核对区。",
  "action": "核对回款差异",
  "steps": [
    "导入结算与银行流水",
    "按单号和金额匹配",
    "导出未平差异"
  ],
  "fields": [
    {
      "name": "platform",
      "label": "平台结算（order,net,date,batch）",
      "rows": 8
    },
    {
      "name": "bank",
      "label": "银行到账（ref,amount,date）",
      "rows": 8
    }
  ],
  "sample": {
    "platform": "order,net,date,batch\nO-1001,128.00,2026-11-25,B1\nO-1002,64.50,2026-11-25,B1\nO-1003,-12.00,2026-11-25,B1\nO-2001,220.00,2026-11-26,B2\nO-2002,35.00,2026-11-26,B2",
    "bank": "ref,amount,date\nO-1001,128.00,2026-11-25\nO-1002,64.50,2026-11-25\nO-2001,220.00,2026-11-26\nO-2001,220.00,2026-11-26\nDUPE-1,35.00,2026-11-26"
  },
  "theme": {
    "bg": "#eef0f0",
    "surface": "#ffffff",
    "ink": "#1f2b2a",
    "muted": "#687573",
    "line": "#d3dddb",
    "accent": "#146c63",
    "accent2": "#b05a27",
    "radius": "4px",
    "font": "system-ui, sans-serif",
    "serif": "Georgia, serif"
  },
  "layout": "split"
}
