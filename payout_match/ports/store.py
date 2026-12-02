"""存储契约：应用层只依赖这里，不直接碰 SQLAlchemy。"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any, Protocol

from payout_match.domain.models import BankEntry, PayoutBatch, PayoutLine


class RevisionConflict(RuntimeError):
    """乐观并发检查失败；由存储适配器抛出，应用层决定如何展示。"""

    def __init__(self, current: int) -> None:
        self.current = current
        super().__init__(f"数据已更新到 revision {current}")


class Store(Protocol):
    def get_batch(self, batch_id: str) -> dict[str, Any] | None: ...
    def list_batches(self) -> list[dict[str, Any]]: ...
    def create_batch(
        self, batch: dict[str, Any], lines: list[PayoutLine], banks: list[BankEntry]
    ) -> tuple[str, bool]: ...
    def mutate_batch(
        self, batch_id: str, expected_revision: int, transform: Callable[[dict[str, Any]], dict[str, Any]]
    ) -> int: ...
    def save_draft(self, fields: dict[str, Any], result: dict[str, Any]) -> str: ...
    def get_draft(self, draft_id: str) -> dict[str, Any] | None: ...
    def save_review(self, batch_id: str, result: dict[str, Any], review_id: str) -> dict[str, Any]: ...
    def get_review(self, review_id: str) -> dict[str, Any] | None: ...
    def update_review(self, review_id: str, result: dict[str, Any], expected_revision: int) -> dict[str, Any]: ...


__all__ = ["PayoutBatch", "RevisionConflict", "Store"]
