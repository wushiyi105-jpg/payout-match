from __future__ import annotations

import pytest

from payout_match.app.service import batch_view
from payout_match.domain.matching import (
    DomainError,
    build_bank,
    build_line,
    parse_date,
    parse_minor,
    reconcile,
    validate_accept,
)
from payout_match.domain.models import BankEntry, MatchDecision, PayoutBatch, PayoutLine


def _batch(batch_id: str = "b-test") -> PayoutBatch:
    return PayoutBatch(
        id=batch_id,
        label="测试批次",
        platform="抖音电商",
        account="青禾家居",
        bank_account="招商银行 6225",
        currency="CNY",
        timezone="Asia/Shanghai",
        status="open",
        revision=1,
        platform_source="p.csv",
        bank_source="b.csv",
        platform_sha256="a" * 64,
        bank_sha256="b" * 64,
        import_key="test",
        created_at="2026-11-30T10:00:00+08:00",
    )


def _line(line_id: str, order: str, net: int, day: str = "2026-11-25") -> PayoutLine:
    return PayoutLine(
        id=line_id,
        batch_id="b-test",
        order_ref=order,
        gross_minor=max(net, 0),
        fee_minor=0,
        refund_minor=max(-net, 0),
        net_minor=net,
        occurred_on=day,
        source_row=2,
        raw={"订单号": order},
    )


def _bank(bank_id: str, ref: str, amount: int, day: str = "2026-11-25") -> BankEntry:
    return BankEntry(
        id=bank_id,
        batch_id="b-test",
        bank_ref=ref,
        amount_minor=amount,
        occurred_on=day,
        source_row=2,
        raw={"摘要": ref},
    )


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("1,234.56", 123456),
        ("¥1,234.56", 123456),
        ("CNY 1,234.56", 123456),
        ("(1,234.56)", -123456),
        ("1.5", 150),
        ("0.01", 1),
    ],
)
def test_parse_minor_supports_real_csv_amounts(value, expected):
    assert parse_minor(value, "金额", allow_negative=True) == expected


@pytest.mark.parametrize("value", ["", "abc", "1.234", "1e3", "12,34.5.6"])
def test_parse_minor_rejects_bad_amounts(value):
    with pytest.raises(DomainError):
        parse_minor(value, "金额")


def test_parse_minor_cent_is_integer_only():
    assert parse_minor("12800", "金额", unit="cent") == 12800
    with pytest.raises(DomainError):
        parse_minor("128.5", "金额", unit="cent")


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("2026-11-25", "2026-11-25"),
        ("2026/11/25", "2026-11-25"),
        ("2026.11.25", "2026-11-25"),
        ("20261125", "2026-11-25"),
    ],
)
def test_parse_date_accepts_common_exports(value, expected):
    assert parse_date(value, "日期") == expected


def test_parse_date_rejects_bad_date():
    with pytest.raises(DomainError):
        parse_date("25/11/2026", "日期")


def test_build_line_checks_net_equals_gross_minus_fee_minus_refund():
    line = build_line(
        line_id="ln-1",
        batch_id="b-test",
        order_ref="O-1",
        occurred_on="2026-11-25",
        source_row=3,
        gross_value="80.00",
        fee_value="6.50",
        refund_value="9.00",
    )
    assert (line.gross_minor, line.fee_minor, line.refund_minor, line.net_minor) == (8000, 650, 900, 6450)
    with pytest.raises(DomainError, match="净额不一致"):
        build_line(
            line_id="ln-2",
            batch_id="b-test",
            order_ref="O-2",
            occurred_on="2026-11-25",
            source_row=4,
            gross_value="80",
            fee_value="6.50",
            refund_value="9",
            net_value="65",
        )


def test_build_bank_rejects_zero():
    with pytest.raises(DomainError, match="不能为 0"):
        build_bank(
            entry_id="bk-1",
            batch_id="b-test",
            bank_ref="O-1",
            amount_value="0",
            occurred_on="2026-11-25",
            source_row=2,
        )


def test_validate_accept_rejects_amount_mismatch_and_refund():
    line = _line("ln-1", "O-1", 12800)
    with pytest.raises(DomainError, match="金额不一致"):
        validate_accept(line, _bank("bk-1", "O-1", 12000), False, False)
    with pytest.raises(DomainError, match="退款"):
        validate_accept(_line("ln-2", "O-2", -1200), _bank("bk-2", "O-2", 1200), False, False)
    with pytest.raises(DomainError, match="已经处理"):
        validate_accept(line, _bank("bk-1", "O-1", 12800), True, False)


def test_reconcile_exact_match_and_summary():
    view = reconcile(
        _batch(),
        [_line("ln-1", "O-1", 12800)],
        [_bank("bk-1", "O-1", 12800)],
        [
            MatchDecision("d1", "b-test", "line", "ln-1", "bk-1", "accepted", "", "tester", ""),
            MatchDecision("d2", "b-test", "bank", "bk-1", "ln-1", "accepted", "", "tester", ""),
        ],
    )
    assert view["lines"][0]["status"] == "matched"
    assert view["banks"][0]["status"] == "matched"
    assert view["summary"]["difference_minor"] == 0
    assert view["summary"]["open_count"] == 0


def test_reconcile_same_amount_two_banks_is_ambiguous():
    view = reconcile(
        _batch(),
        [_line("ln-1", "O-1", 12800)],
        [_bank("bk-1", "O-1", 12800), _bank("bk-2", "O-1", 12800)],
        [],
    )
    assert view["lines"][0]["status"] == "ambiguous"
    assert len(view["lines"][0]["candidates"]) == 2
    assert view["summary"]["open_count"] == 3


def test_reconcile_same_amount_different_ref_is_near():
    view = reconcile(
        _batch(),
        [_line("ln-1", "O-2", 3500)],
        [_bank("bk-1", "TXN-35", 3500)],
        [],
    )
    assert view["lines"][0]["status"] == "near"
    assert view["banks"][0]["status"] == "candidate"


def test_reconcile_refund_does_not_need_bank():
    view = reconcile(_batch(), [_line("ln-1", "O-3", -1200)], [], [])
    assert view["lines"][0]["status"] == "refund"
    assert view["summary"]["refund_minor"] == 1200
    assert view["summary"]["platform_due_minor"] == 0
    assert view["summary"]["open_count"] == 0


def test_seed_dashboard_has_two_batches_and_expected_totals():
    from payout_match.app.service import dashboard

    data = dashboard()
    assert data["totals"]["batch_count"] == 2
    assert data["totals"]["open_count"] == 8
    assert data["totals"]["platform_due_minor"] == 49550
    assert data["totals"]["bank_total_minor"] == 81350
    assert data["totals"]["difference_minor"] == 31800
    a = batch_view("b-261125-a")
    assert a is not None
    assert a["summary"]["open_count"] == 3
    assert [row["status"] for row in a["lines"]] == ["matched", "candidate", "refund"]
    assert [row["status"] for row in a["banks"]] == ["matched", "extra", "candidate"]


def test_seed_partial_refund_is_64_50():
    a = batch_view("b-261125-a")
    assert a is not None
    partial = a["lines"][1]
    assert (partial["line"].gross_minor, partial["line"].fee_minor, partial["line"].refund_minor) == (8000, 650, 900)
    assert partial["line"].net_minor == 6450
