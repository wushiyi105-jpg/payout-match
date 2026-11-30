from __future__ import annotations

import csv
import io

import pytest

from payout_match.adapters.db import store
from payout_match.app.service import (
    accept_match,
    batch_view,
    close_batch,
    commit_import,
    export_bundle,
    ignore_bank,
    preview_import,
)
from payout_match.domain.importing import parse_platform, preview, suggest_mapping
from payout_match.domain.matching import DomainError
from payout_match.ports.store import RevisionConflict

PLATFORM = """订单号,结算金额,结算日期,商品金额,手续费,退款金额
O-9001,128.00,2026-11-27,138.00,10.00,0
O-9002,35.00,2026-11-27,40.00,5.00,0
"""
BANK = """摘要,入账金额,入账日期
O-9001,128.00,2026-11-27
TXN-9002,35.00,2026-11-27
FEE-9002,18.00,2026-11-27
"""
META = {
    "label": "2026-11-27 · 抖音结算 C",
    "platform": "抖音电商",
    "account": "青禾家居旗舰店",
    "bank_account": "招商银行 · 尾号 6225",
    "currency": "CNY",
    "timezone": "Asia/Shanghai",
    "amount_unit": "yuan",
}
MAPPING = {
    "platform": {
        "order": "订单号",
        "net": "结算金额",
        "date": "结算日期",
        "gross": "商品金额",
        "fee": "手续费",
        "refund": "退款金额",
    },
    "bank": {"ref": "摘要", "amount": "入账金额", "date": "入账日期"},
}


def _commit(**overrides):
    payload = {
        "platform_text": PLATFORM,
        "bank_text": BANK,
        "meta": META,
        "platform_mapping": MAPPING["platform"],
        "bank_mapping": MAPPING["bank"],
        "platform_source": "platform-20261127-c.csv",
        "bank_source": "bank-20261127-c.csv",
    }
    payload.update(overrides)
    return commit_import(**payload)


def test_preview_detects_headers_and_required_columns():
    data = preview_import(PLATFORM, BANK, META)
    assert data["platform"]["row_count"] == 2
    assert data["bank"]["row_count"] == 3
    assert data["platform"]["mapping"]["order"] == "订单号"
    assert data["bank"]["mapping"]["ref"] == "摘要"
    assert data["platform"]["ready"] is True
    assert data["bank"]["ready"] is True
    assert data["platform"]["rows"][0]["_source_row"] == "2"


def test_preview_reports_missing_required_mapping():
    data = preview("订单号,金额,日期\nO-1,10,2026-11-27", "platform")
    assert "平台净额" in data["missing"]
    assert data["ready"] is False


def test_suggest_mapping_is_case_insensitive():
    headers = ["ORDER_NO", "Settle_Amount", "settle_date"]
    mapping = suggest_mapping(headers, "platform")
    assert mapping["order"] == "ORDER_NO"
    assert mapping["net"] == "Settle_Amount"
    assert mapping["date"] == "settle_date"


def test_parse_platform_keeps_source_row_and_rejects_duplicate_order():
    lines = parse_platform(PLATFORM, MAPPING["platform"], batch_id="b-test")
    assert [line.order_ref for line in lines] == ["O-9001", "O-9002"]
    assert [line.source_row for line in lines] == [2, 3]
    assert lines[0].raw["结算金额"] == "128.00"
    with pytest.raises(DomainError, match="重复"):
        parse_platform(
            "订单号,结算金额,结算日期\nO-1,10,2026-11-27\nO-1,20,2026-11-27",
            MAPPING["platform"],
            batch_id="b-test",
        )


def test_commit_creates_real_batch_and_is_idempotent():
    first = _commit()
    assert first["duplicate"] is False
    view = batch_view(first["batch_id"])
    assert view is not None
    assert view["summary"]["line_count"] == 2
    assert view["summary"]["bank_count"] == 3
    assert view["lines"][0]["status"] == "candidate"
    assert view["lines"][1]["status"] == "near"
    assert len(store.list_batches()) == 3

    second = _commit()
    assert second == {"batch_id": first["batch_id"], "duplicate": True}
    assert len(store.list_batches()) == 3


def test_commit_with_amount_unit_cent():
    result = commit_import(
        platform_text="订单号,净额,日期\nO-9100,12800,2026-11-27",
        bank_text="摘要,金额,日期\nO-9100,12800,2026-11-27",
        meta={**META, "amount_unit": "cent"},
        platform_mapping={"order": "订单号", "net": "净额", "date": "日期"},
        bank_mapping={"ref": "摘要", "amount": "金额", "date": "日期"},
    )
    view = batch_view(result["batch_id"])
    assert view is not None
    assert view["summary"]["platform_due_minor"] == 12800
    assert view["summary"]["bank_total_minor"] == 12800


def test_accept_then_ignore_then_close():
    a = batch_view("b-261125-a")
    assert a is not None
    revision = accept_match("b-261125-a", "ln-261125-002", "bk-261125-003", 3)
    after_accept = batch_view("b-261125-a")
    assert after_accept is not None
    assert revision == 4
    assert after_accept["summary"]["matched_count"] == 2
    assert after_accept["summary"]["open_count"] == 1
    assert after_accept["banks"][1]["status"] == "extra"

    revision = ignore_bank("b-261125-a", "bk-261125-002", revision)
    after_ignore = batch_view("b-261125-a")
    assert after_ignore is not None
    assert revision == 5
    assert after_ignore["summary"]["open_count"] == 0
    assert after_ignore["summary"]["can_close"] is True

    revision = close_batch("b-261125-a", revision)
    assert revision == 6
    closed = batch_view("b-261125-a")
    assert closed is not None
    assert closed["batch"].status == "closed"
    assert closed["summary"]["open_count"] == 0


def test_stale_revision_raises_conflict():
    with pytest.raises(RevisionConflict) as exc:
        accept_match("b-261125-a", "ln-261125-002", "bk-261125-003", 1)
    assert exc.value.current == 3


def test_accept_amount_mismatch_is_business_error():
    with pytest.raises(DomainError, match="金额不一致"):
        accept_match("b-261126-b", "ln-261126-002", "bk-261126-004", 5)


def test_unresolved_exports_include_csv_row_and_both_sides():
    view = batch_view("b-261126-b")
    assert view is not None
    bundle = export_bundle(view)
    csv_rows = list(csv.DictReader(io.StringIO(bundle["csv"])))
    assert len(csv_rows) == 5
    assert {row["kind"] for row in csv_rows} == {"platform", "bank"}
    assert any(row["ref"] == "TXN-61126-35" and row["source_row"] == "4" for row in csv_rows)
    assert "b-261126-b" not in bundle["markdown"]
    assert "2026-11-26 · 抖音结算 B" in bundle["markdown"]
    assert "CSV 行" in bundle["markdown"]
