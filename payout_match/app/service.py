"""应用用例：导入批次、双边对账、接受/忽略差异、关批和导出。"""

from __future__ import annotations

import hashlib
from datetime import datetime, timezone
from typing import Any
from uuid import uuid4

from payout_match.domain.importing import parse_bank, parse_platform, preview
from payout_match.domain.matching import DomainError, format_minor, reconcile, validate_accept
from payout_match.domain.models import MatchDecision
from payout_match.ports.store import RevisionConflict, Store

_store: Store | None = None


def configure_store(impl: Store) -> None:
    """由 iface/CLI 在启动时注入具体存储适配器。"""
    global _store
    _store = impl


def _resolve(store_impl: Store | None) -> Store:
    if store_impl is not None:
        return store_impl
    if _store is None:
        raise RuntimeError("store 未配置；iface/CLI 启动时先调用 configure_store()")
    return _store


def _now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def _sha(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def _clean_meta(meta: dict[str, Any]) -> dict[str, str]:
    result = {
        "label": str(meta.get("label") or "").strip()[:120],
        "platform": str(meta.get("platform") or "").strip()[:80],
        "account": str(meta.get("account") or "").strip()[:120],
        "bank_account": str(meta.get("bank_account") or "").strip()[:120],
        "currency": str(meta.get("currency") or "CNY").strip().upper()[:3],
        "timezone": str(meta.get("timezone") or "Asia/Shanghai").strip()[:40],
        "amount_unit": str(meta.get("amount_unit") or "yuan").strip(),
    }
    if not result["label"]:
        raise DomainError("请填写结算批次名称")
    if not result["platform"]:
        raise DomainError("请填写平台名称")
    if not result["account"]:
        raise DomainError("请填写店铺/账户")
    if not result["bank_account"]:
        raise DomainError("请填写银行账户")
    if len(result["currency"]) != 3 or not result["currency"].isalpha():
        raise DomainError("币种必须为三位字母，例如 CNY")
    if result["amount_unit"] not in {"yuan", "cent"}:
        raise DomainError("金额单位必须是元或分")
    return result


def preview_import(platform_text: str, bank_text: str, meta: dict[str, Any]) -> dict[str, Any]:
    return {
        "meta": _clean_meta(meta),
        "platform": preview(platform_text, "platform"),
        "bank": preview(bank_text, "bank"),
        "platform_text": platform_text,
        "bank_text": bank_text,
    }


def _mapping_from_form(form: dict[str, Any], prefix: str, fields: tuple[str, ...]) -> dict[str, str]:
    return {field: str(form.get(f"{prefix}_{field}") or "").strip() for field in fields}


def commit_import(
    *,
    platform_text: str,
    bank_text: str,
    meta: dict[str, Any],
    platform_mapping: dict[str, str],
    bank_mapping: dict[str, str],
    platform_source: str = "",
    bank_source: str = "",
    store_impl: Store | None = None,
) -> dict[str, Any]:
    store_impl = _resolve(store_impl)
    clean = _clean_meta(meta)
    unit = clean["amount_unit"]
    platform_sha = _sha(platform_text)
    bank_sha = _sha(bank_text)
    import_key = _sha(
        "\0".join(
            [
                platform_sha,
                bank_sha,
                clean["label"],
                clean["platform"],
                clean["account"],
                clean["bank_account"],
                clean["currency"],
                clean["timezone"],
                unit,
                repr(sorted(platform_mapping.items())),
                repr(sorted(bank_mapping.items())),
            ]
        )
    )
    batch_id = f"pm-{import_key[:10]}"
    lines = parse_platform(
        platform_text,
        platform_mapping,
        batch_id=batch_id,
        amount_unit=unit,
        id_prefix=f"ln-{import_key[:8]}",
    )
    banks = parse_bank(
        bank_text,
        bank_mapping,
        batch_id=batch_id,
        amount_unit=unit,
        id_prefix=f"bk-{import_key[:8]}",
    )
    created = _now()
    batch = {
        "id": batch_id,
        "label": clean["label"],
        "platform": clean["platform"],
        "account": clean["account"],
        "bank_account": clean["bank_account"],
        "currency": clean["currency"],
        "timezone": clean["timezone"],
        "status": "open",
        "revision": 1,
        "platform_source": platform_source[:160] or "platform.csv",
        "bank_source": bank_source[:160] or "bank.csv",
        "platform_sha256": platform_sha,
        "bank_sha256": bank_sha,
        "import_key": import_key,
        "created_at": created,
    }
    created_id, duplicate = store_impl.create_batch(batch, lines, banks)
    return {"batch_id": created_id, "duplicate": duplicate}


def batch_view(batch_id: str, store_impl: Store | None = None) -> dict[str, Any] | None:
    store_impl = _resolve(store_impl)
    state = store_impl.get_batch(batch_id)
    if state is None:
        return None
    return reconcile(state["batch"], state["lines"], state["banks"], state["decisions"])


def list_views(store_impl: Store | None = None) -> list[dict[str, Any]]:
    store_impl = _resolve(store_impl)
    views = []
    for state in store_impl.list_batches():
        views.append(reconcile(state["batch"], state["lines"], state["banks"], state["decisions"]))
    return views


def dashboard(store_impl: Store | None = None) -> dict[str, Any]:
    views = list_views(store_impl)
    open_items = []
    for view in views:
        for row in view["unresolved"]:
            open_items.append({**row, "batch_id": view["batch"].id, "batch_label": view["batch"].label})
    totals = {
        "batch_count": len(views),
        "open_count": sum(view["summary"]["open_count"] for view in views),
        "difference_minor": sum(view["summary"]["difference_minor"] for view in views),
        "difference_text": format_minor(sum(view["summary"]["difference_minor"] for view in views)),
        "platform_due_minor": sum(view["summary"]["platform_due_minor"] for view in views),
        "platform_due_text": format_minor(sum(view["summary"]["platform_due_minor"] for view in views)),
        "bank_total_minor": sum(view["summary"]["bank_total_minor"] for view in views),
        "bank_total_text": format_minor(sum(view["summary"]["bank_total_minor"] for view in views)),
        "matched_count": sum(view["summary"]["matched_count"] for view in views),
    }
    return {"views": views, "open_items": open_items, "totals": totals}


def _state_map(state: dict[str, Any]) -> dict[tuple[str, str], MatchDecision]:
    return {(item.target_type, item.target_id): item for item in state["decisions"]}


def accept_match(
    batch_id: str,
    line_id: str,
    bank_entry_id: str,
    expected_revision: int,
    decided_by: str = "本机用户",
    note: str = "",
    store_impl: Store | None = None,
) -> int:
    store_impl = _resolve(store_impl)

    def transform(state: dict[str, Any]) -> dict[str, Any]:
        if state["batch"].status == "closed":
            raise DomainError("这一批已经关闭，不能再接受匹配")
        lines = {line.id: line for line in state["lines"]}
        banks = {bank.id: bank for bank in state["banks"]}
        if line_id not in lines or bank_entry_id not in banks:
            raise DomainError("找不到平台行或银行行，请刷新后重试")
        decisions = _state_map(state)
        validate_accept(
            lines[line_id],
            banks[bank_entry_id],
            line_decided=("line", line_id) in decisions,
            bank_decided=("bank", bank_entry_id) in decisions,
        )
        pair_id = uuid4().hex[:12]
        return {
            "decisions": [
                {
                    "id": f"md-{pair_id}-l",
                    "target_type": "line",
                    "target_id": line_id,
                    "counterpart_id": bank_entry_id,
                    "state": "accepted",
                    "note": note[:240],
                    "decided_by": decided_by,
                },
                {
                    "id": f"md-{pair_id}-b",
                    "target_type": "bank",
                    "target_id": bank_entry_id,
                    "counterpart_id": line_id,
                    "state": "accepted",
                    "note": note[:240],
                    "decided_by": decided_by,
                },
            ],
            "status": state["batch"].status,
        }

    return store_impl.mutate_batch(batch_id, expected_revision, transform)


def ignore_line(
    batch_id: str,
    line_id: str,
    expected_revision: int,
    decided_by: str = "本机用户",
    note: str = "人工确认平台差异",
    store_impl: Store | None = None,
) -> int:
    store_impl = _resolve(store_impl)

    def transform(state: dict[str, Any]) -> dict[str, Any]:
        if state["batch"].status == "closed":
            raise DomainError("这一批已经关闭")
        line = next((item for item in state["lines"] if item.id == line_id), None)
        if line is None:
            raise DomainError("找不到这条平台净额")
        if line.is_refund:
            raise DomainError("退款抵扣行已经是已解释状态")
        if ("line", line_id) in _state_map(state):
            raise DomainError("这条平台净额已经处理过")
        return {
            "decisions": [
                {
                    "id": f"md-{uuid4().hex[:12]}",
                    "target_type": "line",
                    "target_id": line_id,
                    "counterpart_id": "",
                    "state": "ignored",
                    "note": note[:240],
                    "decided_by": decided_by,
                }
            ],
            "status": state["batch"].status,
        }

    return store_impl.mutate_batch(batch_id, expected_revision, transform)


def ignore_bank(
    batch_id: str,
    bank_entry_id: str,
    expected_revision: int,
    decided_by: str = "本机用户",
    note: str = "人工确认银行多出",
    store_impl: Store | None = None,
) -> int:
    store_impl = _resolve(store_impl)

    def transform(state: dict[str, Any]) -> dict[str, Any]:
        if state["batch"].status == "closed":
            raise DomainError("这一批已经关闭")
        bank = next((item for item in state["banks"] if item.id == bank_entry_id), None)
        if bank is None:
            raise DomainError("找不到这笔银行到账")
        if ("bank", bank_entry_id) in _state_map(state):
            raise DomainError("这笔银行到账已经处理过")
        return {
            "decisions": [
                {
                    "id": f"md-{uuid4().hex[:12]}",
                    "target_type": "bank",
                    "target_id": bank_entry_id,
                    "counterpart_id": "",
                    "state": "ignored",
                    "note": note[:240],
                    "decided_by": decided_by,
                }
            ],
            "status": state["batch"].status,
        }

    return store_impl.mutate_batch(batch_id, expected_revision, transform)


def close_batch(
    batch_id: str,
    expected_revision: int,
    store_impl: Store | None = None,
) -> int:
    store_impl = _resolve(store_impl)

    def transform(state: dict[str, Any]) -> dict[str, Any]:
        if state["batch"].status == "closed":
            raise DomainError("这一批已经关闭")
        view = reconcile(state["batch"], state["lines"], state["banks"], state["decisions"])
        if view["summary"]["open_count"]:
            raise DomainError(f"还有 {view['summary']['open_count']} 项待核对，不能关闭批次")
        return {"decisions": [], "status": "closed"}

    return store_impl.mutate_batch(batch_id, expected_revision, transform)


def unresolved_csv(view: dict[str, Any]) -> str:
    import csv
    import io

    out = io.StringIO()
    writer = csv.writer(out)
    writer.writerow(["kind", "ref", "amount", "currency", "date", "source_row", "status", "reason"])
    for row in view["unresolved"]:
        writer.writerow(
            [
                row["kind"],
                row["ref"],
                row["amount_text"],
                view["batch"].currency,
                row["date"],
                row["source_row"],
                row["status"],
                row["reason"],
            ]
        )
    return out.getvalue()


def unresolved_markdown(view: dict[str, Any]) -> str:
    batch = view["batch"]
    summary = view["summary"]
    lines = [
        f"# {batch.label} · 未平差异",
        "",
        f"- 店铺：{batch.account}",
        f"- 平台：{batch.platform}；银行：{batch.bank_account}",
        f"- 币种：{batch.currency}；金额单位：分",
        f"- 平台应到：¥{summary['platform_due_text']}；银行到账：¥{summary['bank_total_text']}",
        f"- 差额：¥{summary['difference_text']}；待核对：{summary['open_count']} 项",
        "",
        "| 类型 | 单号/流水 | 金额 | 日期 | CSV 行 | 状态 | 原因 |",
        "| --- | --- | ---: | --- | ---: | --- | --- |",
    ]
    for row in view["unresolved"]:
        lines.append(
            f"| {row['kind_label']} | {row['ref']} | {row['amount_text']} | {row['date']} | "
            f"{row['source_row']} | {row['status']} | {row['reason']} |"
        )
    if not view["unresolved"]:
        lines.append("| — | — | 0.00 | — | — | 已平 | 无待核项 |")
    return "\n".join(lines) + "\n"


def export_bundle(view: dict[str, Any]) -> dict[str, str]:
    return {"csv": unresolved_csv(view), "markdown": unresolved_markdown(view)}


__all__ = [
    "RevisionConflict",
    "accept_match",
    "batch_view",
    "close_batch",
    "commit_import",
    "configure_store",
    "dashboard",
    "export_bundle",
    "ignore_bank",
    "ignore_line",
    "list_views",
    "preview_import",
    "unresolved_csv",
    "unresolved_markdown",
]
