"""领域对象。金额一律用整数分，日期用 ISO 日期字符串。"""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(frozen=True)
class PayoutBatch:
    id: str
    label: str
    platform: str
    account: str
    bank_account: str
    currency: str
    timezone: str
    status: str
    revision: int
    platform_source: str
    bank_source: str
    platform_sha256: str
    bank_sha256: str
    import_key: str
    created_at: str


@dataclass(frozen=True)
class PayoutLine:
    id: str
    batch_id: str
    order_ref: str
    gross_minor: int
    fee_minor: int
    refund_minor: int
    net_minor: int
    occurred_on: str
    source_row: int
    raw: dict = field(default_factory=dict)

    @property
    def is_refund(self) -> bool:
        return self.net_minor < 0


@dataclass(frozen=True)
class BankEntry:
    id: str
    batch_id: str
    bank_ref: str
    amount_minor: int
    occurred_on: str
    source_row: int
    raw: dict = field(default_factory=dict)


@dataclass(frozen=True)
class MatchDecision:
    id: str
    batch_id: str
    target_type: str
    target_id: str
    counterpart_id: str
    state: str
    note: str
    decided_by: str
    created_at: str
