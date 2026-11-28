"""领域公共工具：CSV 读取、表格/清单段落、CSV 产物。无 Web 依赖。"""
from __future__ import annotations

import csv
import io
from typing import Any


class DomainError(ValueError):
    """用户可纠正的业务错误。"""


def rows(text: str, required: tuple[str, ...], label: str) -> list[dict[str, str]]:
    text = text.strip()
    if not text:
        raise DomainError(f"{label}为空")
    reader = csv.DictReader(io.StringIO(text))
    if not reader.fieldnames:
        raise DomainError(f"{label}缺少表头")
    missing = [name for name in required if name not in reader.fieldnames]
    if missing:
        raise DomainError(f"{label}缺少列：{', '.join(missing)}")
    return [{(k or "").strip(): (v or "").strip() for k, v in row.items()} for row in reader]


def table_section(heading: str, columns: list[str], data: list[list[Any]]) -> dict[str, Any]:
    return {"heading": heading, "type": "table", "columns": columns, "rows": data}


def list_section(heading: str, items: list[str]) -> dict[str, Any]:
    return {"heading": heading, "type": "list", "items": items}


def finish(status: str, title: str, summary: str, metrics: list[dict[str, Any]],
           sections: list[dict[str, Any]], csv_name: str, header: list[str],
           data: list[list[Any]]) -> dict[str, Any]:
    out = io.StringIO()
    writer = csv.writer(out)
    writer.writerow(header)
    writer.writerows(data)
    return {"status": status, "title": title, "summary": summary, "metrics": metrics,
            "sections": sections, "artifact": {"name": csv_name, "content": out.getvalue()},
            "raw": {"rows": data}}
