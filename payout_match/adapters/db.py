"""SQLite 适配器：ORM 读模型 + 原始连接 IMMEDIATE 写事务。业务层不导入这里。"""

from __future__ import annotations

import json
import os
import sqlite3
from collections.abc import Callable
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from uuid import uuid4

from sqlalchemy import JSON, DateTime, ForeignKey, Integer, String, UniqueConstraint, create_engine, select, update
from sqlalchemy.orm import DeclarativeBase, Mapped, Session, mapped_column, sessionmaker

from payout_match.domain.models import BankEntry, MatchDecision, PayoutBatch, PayoutLine
from payout_match.ports.store import RevisionConflict
from payout_match.seed import SEED_BATCHES

ROOT = Path(__file__).resolve().parents[2]
DB_PATH = Path(os.getenv("PAYOUT_MATCH_DB", str(ROOT / "data" / "payout-match.db")))


class Base(DeclarativeBase):
    pass


class PayoutBatchRow(Base):
    __tablename__ = "payout_batches"
    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    label: Mapped[str] = mapped_column(String(120), nullable=False)
    platform: Mapped[str] = mapped_column(String(80), nullable=False)
    account: Mapped[str] = mapped_column(String(120), nullable=False)
    bank_account: Mapped[str] = mapped_column(String(120), nullable=False)
    currency: Mapped[str] = mapped_column(String(3), nullable=False)
    timezone: Mapped[str] = mapped_column(String(40), nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="open")
    revision: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    platform_source: Mapped[str] = mapped_column(String(160), nullable=False)
    bank_source: Mapped[str] = mapped_column(String(160), nullable=False)
    platform_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    bank_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    import_key: Mapped[str] = mapped_column(String(64), nullable=False, unique=True, index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class PayoutLineRow(Base):
    __tablename__ = "payout_lines"
    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    batch_id: Mapped[str] = mapped_column(String(32), ForeignKey("payout_batches.id"), nullable=False, index=True)
    order_ref: Mapped[str] = mapped_column(String(80), nullable=False, index=True)
    gross_minor: Mapped[int] = mapped_column(Integer, nullable=False)
    fee_minor: Mapped[int] = mapped_column(Integer, nullable=False)
    refund_minor: Mapped[int] = mapped_column(Integer, nullable=False)
    net_minor: Mapped[int] = mapped_column(Integer, nullable=False)
    occurred_on: Mapped[str] = mapped_column(String(10), nullable=False)
    source_row: Mapped[int] = mapped_column(Integer, nullable=False)
    raw: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    __table_args__ = (
        # 同一批同一订单只允许一条平台行；重复订单在导入阶段给出可纠正错误。
        UniqueConstraint("batch_id", "order_ref", name="uq_batch_order"),
    )


class BankEntryRow(Base):
    __tablename__ = "bank_entries"
    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    batch_id: Mapped[str] = mapped_column(String(32), ForeignKey("payout_batches.id"), nullable=False, index=True)
    bank_ref: Mapped[str] = mapped_column(String(120), nullable=False, index=True)
    amount_minor: Mapped[int] = mapped_column(Integer, nullable=False)
    occurred_on: Mapped[str] = mapped_column(String(10), nullable=False)
    source_row: Mapped[int] = mapped_column(Integer, nullable=False)
    raw: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)


class MatchDecisionRow(Base):
    __tablename__ = "match_decisions"
    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    batch_id: Mapped[str] = mapped_column(String(32), ForeignKey("payout_batches.id"), nullable=False, index=True)
    target_type: Mapped[str] = mapped_column(String(8), nullable=False)
    target_id: Mapped[str] = mapped_column(String(32), nullable=False)
    counterpart_id: Mapped[str] = mapped_column(String(32), nullable=False, default="")
    state: Mapped[str] = mapped_column(String(16), nullable=False)
    note: Mapped[str] = mapped_column(String(240), nullable=False, default="")
    decided_by: Mapped[str] = mapped_column(String(80), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    __table_args__ = (UniqueConstraint("batch_id", "target_type", "target_id", name="uq_decision_target"),)


class AssistantDraftRow(Base):
    __tablename__ = "assistant_drafts"
    id: Mapped[str] = mapped_column(String(24), primary_key=True)
    fields: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    result: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class Record(Base):
    """旧 records 表：AI 复核任务检查点沿用这张表（kind=payout-task）。"""

    __tablename__ = "records"
    id: Mapped[str] = mapped_column(String(24), primary_key=True)
    kind: Mapped[str] = mapped_column(String(48), nullable=False, index=True)
    status: Mapped[str] = mapped_column(String(16), nullable=False)
    fields: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    result: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class PayoutReviewRow(Base):
    __tablename__ = "payout_reviews"
    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    batch_id: Mapped[str] = mapped_column(String(32), ForeignKey("payout_batches.id"), nullable=False, index=True)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="ok")
    result: Mapped[dict] = mapped_column(JSON, nullable=False)
    revision: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


DB_PATH.parent.mkdir(parents=True, exist_ok=True)
engine = create_engine(f"sqlite:///{DB_PATH}", future=True)
SessionLocal = sessionmaker(bind=engine, expire_on_commit=False, class_=Session)


def _dt(value: str) -> datetime:
    return datetime.fromisoformat(value)


def init_db() -> None:
    """用 Alembic 建/升级 schema，再补内置样例。旧 records 表保留。"""
    import logging

    from alembic import command
    from alembic.config import Config

    # CLI 的 --json-out 必须只输出 JSON；迁移日志降到 WARNING，保留真实错误。
    logging.getLogger("alembic").setLevel(logging.WARNING)
    cfg = Config(str(ROOT / "alembic.ini"))
    cfg.set_main_option("script_location", str(ROOT / "migrations"))
    cfg.set_main_option("sqlalchemy.url", f"sqlite:///{DB_PATH}")
    command.upgrade(cfg, "head")
    ensure_seed()


def reset_db() -> None:
    """测试用：只重置新工作台表，不删除旧 records 表。"""
    Base.metadata.drop_all(engine)
    Base.metadata.create_all(engine)
    ensure_seed()


def ensure_seed() -> None:
    with SessionLocal() as db:
        if db.scalar(select(PayoutBatchRow.id).limit(1)) is not None:
            return
    with SessionLocal.begin() as db:
        for raw in SEED_BATCHES:
            batch = PayoutBatchRow(
                **{
                    k: raw[k]
                    for k in (
                        "id",
                        "label",
                        "platform",
                        "account",
                        "bank_account",
                        "currency",
                        "timezone",
                        "status",
                        "revision",
                        "platform_source",
                        "bank_source",
                        "platform_sha256",
                        "bank_sha256",
                        "import_key",
                    )
                },
                created_at=_dt(raw["created_at"]),
                updated_at=_dt(raw["created_at"]),
            )
            db.add(batch)
            db.flush()
            for line in raw["lines"]:
                db.add(PayoutLineRow(batch_id=raw["id"], raw={}, **line))
            for bank in raw["banks"]:
                db.add(BankEntryRow(batch_id=raw["id"], raw={}, **bank))
            for decision in raw["decisions"]:
                db.add(
                    MatchDecisionRow(
                        id=decision["id"],
                        batch_id=raw["id"],
                        target_type=decision["target_type"],
                        target_id=decision["target_id"],
                        counterpart_id=decision["counterpart_id"],
                        state=decision["state"],
                        note=decision["note"],
                        decided_by=decision["decided_by"],
                        created_at=_dt(decision["created_at"]),
                    )
                )


def _batch_obj(row: PayoutBatchRow) -> PayoutBatch:
    return PayoutBatch(
        id=row.id,
        label=row.label,
        platform=row.platform,
        account=row.account,
        bank_account=row.bank_account,
        currency=row.currency,
        timezone=row.timezone,
        status=row.status,
        revision=row.revision,
        platform_source=row.platform_source,
        bank_source=row.bank_source,
        platform_sha256=row.platform_sha256,
        bank_sha256=row.bank_sha256,
        import_key=row.import_key,
        created_at=row.created_at.isoformat() if row.created_at else "",
    )


def _line_obj(row: PayoutLineRow) -> PayoutLine:
    return PayoutLine(
        id=row.id,
        batch_id=row.batch_id,
        order_ref=row.order_ref,
        gross_minor=row.gross_minor,
        fee_minor=row.fee_minor,
        refund_minor=row.refund_minor,
        net_minor=row.net_minor,
        occurred_on=row.occurred_on,
        source_row=row.source_row,
        raw=row.raw or {},
    )


def _bank_obj(row: BankEntryRow) -> BankEntry:
    return BankEntry(
        id=row.id,
        batch_id=row.batch_id,
        bank_ref=row.bank_ref,
        amount_minor=row.amount_minor,
        occurred_on=row.occurred_on,
        source_row=row.source_row,
        raw=row.raw or {},
    )


def _review_dict(row: PayoutReviewRow) -> dict[str, Any]:
    return {
        "id": row.id,
        "batch_id": row.batch_id,
        "status": row.status,
        "result": row.result,
        "revision": row.revision,
        "created_at": row.created_at.isoformat() if row.created_at else "",
        "updated_at": row.updated_at.isoformat() if row.updated_at else "",
    }


def _decision_obj(row: MatchDecisionRow) -> MatchDecision:
    return MatchDecision(
        id=row.id,
        batch_id=row.batch_id,
        target_type=row.target_type,
        target_id=row.target_id,
        counterpart_id=row.counterpart_id,
        state=row.state,
        note=row.note,
        decided_by=row.decided_by,
        created_at=row.created_at.isoformat() if row.created_at else "",
    )


class SqlStore:
    def get_batch(self, batch_id: str) -> dict[str, Any] | None:
        with SessionLocal() as db:
            batch = db.get(PayoutBatchRow, batch_id)
            if batch is None:
                return None
            lines = db.scalars(
                select(PayoutLineRow).where(PayoutLineRow.batch_id == batch_id).order_by(PayoutLineRow.source_row)
            ).all()
            banks = db.scalars(
                select(BankEntryRow).where(BankEntryRow.batch_id == batch_id).order_by(BankEntryRow.source_row)
            ).all()
            decisions = db.scalars(select(MatchDecisionRow).where(MatchDecisionRow.batch_id == batch_id)).all()
            return {
                "batch": _batch_obj(batch),
                "lines": [_line_obj(row) for row in lines],
                "banks": [_bank_obj(row) for row in banks],
                "decisions": [_decision_obj(row) for row in decisions],
            }

    def list_batches(self) -> list[dict[str, Any]]:
        with SessionLocal() as db:
            batches = db.scalars(select(PayoutBatchRow).order_by(PayoutBatchRow.created_at.desc())).all()
        result = []
        for batch in batches:
            state = self.get_batch(batch.id)
            if state is not None:
                result.append(state)
        return result

    def create_batch(self, batch: dict[str, Any], lines: list[PayoutLine], banks: list[BankEntry]) -> tuple[str, bool]:
        """建批次、明细和银行行同一事务；相同 import_key 返回既有批次。"""
        conn = sqlite3.connect(str(DB_PATH), timeout=8, isolation_level=None)
        try:
            conn.row_factory = sqlite3.Row
            conn.execute("BEGIN IMMEDIATE")
            existing = conn.execute(
                "SELECT id FROM payout_batches WHERE import_key = ?", (batch["import_key"],)
            ).fetchone()
            if existing:
                conn.commit()
                return str(existing["id"]), True
            conn.execute(
                """INSERT INTO payout_batches
                (id,label,platform,account,bank_account,currency,timezone,status,revision,
                 platform_source,bank_source,platform_sha256,bank_sha256,import_key,created_at,updated_at)
                VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                (
                    batch["id"],
                    batch["label"],
                    batch["platform"],
                    batch["account"],
                    batch["bank_account"],
                    batch["currency"],
                    batch["timezone"],
                    batch.get("status", "open"),
                    int(batch.get("revision", 1)),
                    batch["platform_source"],
                    batch["bank_source"],
                    batch["platform_sha256"],
                    batch["bank_sha256"],
                    batch["import_key"],
                    batch["created_at"],
                    batch["created_at"],
                ),
            )
            for line in lines:
                conn.execute(
                    """INSERT INTO payout_lines
                    (id,batch_id,order_ref,gross_minor,fee_minor,refund_minor,net_minor,occurred_on,source_row,raw)
                    VALUES (?,?,?,?,?,?,?,?,?,?)""",
                    (
                        line.id,
                        line.batch_id,
                        line.order_ref,
                        line.gross_minor,
                        line.fee_minor,
                        line.refund_minor,
                        line.net_minor,
                        line.occurred_on,
                        line.source_row,
                        json.dumps(line.raw, ensure_ascii=False),
                    ),
                )
            for bank in banks:
                conn.execute(
                    """INSERT INTO bank_entries
                    (id,batch_id,bank_ref,amount_minor,occurred_on,source_row,raw)
                    VALUES (?,?,?,?,?,?,?)""",
                    (
                        bank.id,
                        bank.batch_id,
                        bank.bank_ref,
                        bank.amount_minor,
                        bank.occurred_on,
                        bank.source_row,
                        json.dumps(bank.raw, ensure_ascii=False),
                    ),
                )
            conn.commit()
            return batch["id"], False
        except sqlite3.IntegrityError as exc:
            conn.rollback()
            raise ValueError(f"批次写入约束失败：{exc}") from exc
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

    def mutate_batch(
        self,
        batch_id: str,
        expected_revision: int,
        transform: Callable[[dict[str, Any]], dict[str, Any]],
    ) -> int:
        """在 BEGIN IMMEDIATE 锁内读取、校验、写回。transform 抛错会回滚。"""
        conn = sqlite3.connect(str(DB_PATH), timeout=8, isolation_level=None)
        try:
            conn.row_factory = sqlite3.Row
            conn.execute("BEGIN IMMEDIATE")
            batch_row = conn.execute("SELECT * FROM payout_batches WHERE id = ?", (batch_id,)).fetchone()
            if batch_row is None:
                conn.rollback()
                raise KeyError(batch_id)
            current = int(batch_row["revision"])
            if current != expected_revision:
                conn.rollback()
                raise RevisionConflict(current)
            state = self._state_from_conn(conn, batch_row)
            outcome = transform(state)
            now = datetime.now(timezone.utc).replace(microsecond=0).isoformat()
            for decision in outcome.get("decisions", []):
                conn.execute(
                    """INSERT INTO match_decisions
                    (id,batch_id,target_type,target_id,counterpart_id,state,note,decided_by,created_at)
                    VALUES (?,?,?,?,?,?,?,?,?)""",
                    (
                        decision["id"],
                        batch_id,
                        decision["target_type"],
                        decision["target_id"],
                        decision.get("counterpart_id", ""),
                        decision["state"],
                        decision.get("note", "")[:240],
                        decision["decided_by"],
                        now,
                    ),
                )
            status = outcome.get("status", batch_row["status"])
            conn.execute(
                "UPDATE payout_batches SET revision = revision + 1, status = ?, updated_at = ? WHERE id = ?",
                (status, now, batch_id),
            )
            conn.commit()
            return current + 1
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

    def _state_from_conn(self, conn: sqlite3.Connection, batch_row: sqlite3.Row) -> dict[str, Any]:
        lines = conn.execute(
            "SELECT * FROM payout_lines WHERE batch_id = ? ORDER BY source_row", (batch_row["id"],)
        ).fetchall()
        banks = conn.execute(
            "SELECT * FROM bank_entries WHERE batch_id = ? ORDER BY source_row", (batch_row["id"],)
        ).fetchall()
        decisions = conn.execute("SELECT * FROM match_decisions WHERE batch_id = ?", (batch_row["id"],)).fetchall()
        return {
            "batch": PayoutBatch(
                id=batch_row["id"],
                label=batch_row["label"],
                platform=batch_row["platform"],
                account=batch_row["account"],
                bank_account=batch_row["bank_account"],
                currency=batch_row["currency"],
                timezone=batch_row["timezone"],
                status=batch_row["status"],
                revision=int(batch_row["revision"]),
                platform_source=batch_row["platform_source"],
                bank_source=batch_row["bank_source"],
                platform_sha256=batch_row["platform_sha256"],
                bank_sha256=batch_row["bank_sha256"],
                import_key=batch_row["import_key"],
                created_at=str(batch_row["created_at"]),
            ),
            "lines": [
                PayoutLine(
                    id=r["id"],
                    batch_id=r["batch_id"],
                    order_ref=r["order_ref"],
                    gross_minor=int(r["gross_minor"]),
                    fee_minor=int(r["fee_minor"]),
                    refund_minor=int(r["refund_minor"]),
                    net_minor=int(r["net_minor"]),
                    occurred_on=r["occurred_on"],
                    source_row=int(r["source_row"]),
                    raw=json.loads(r["raw"] or "{}"),
                )
                for r in lines
            ],
            "banks": [
                BankEntry(
                    id=r["id"],
                    batch_id=r["batch_id"],
                    bank_ref=r["bank_ref"],
                    amount_minor=int(r["amount_minor"]),
                    occurred_on=r["occurred_on"],
                    source_row=int(r["source_row"]),
                    raw=json.loads(r["raw"] or "{}"),
                )
                for r in banks
            ],
            "decisions": [
                MatchDecision(
                    id=r["id"],
                    batch_id=r["batch_id"],
                    target_type=r["target_type"],
                    target_id=r["target_id"],
                    counterpart_id=r["counterpart_id"],
                    state=r["state"],
                    note=r["note"],
                    decided_by=r["decided_by"],
                    created_at=str(r["created_at"]),
                )
                for r in decisions
            ],
        }

    def save_draft(self, fields: dict[str, Any], result: dict[str, Any]) -> str:
        draft_id = uuid4().hex[:12]
        with SessionLocal.begin() as db:
            db.add(AssistantDraftRow(id=draft_id, fields=fields, result=result, created_at=datetime.now(timezone.utc)))
        return draft_id

    def get_draft(self, draft_id: str) -> dict[str, Any] | None:
        with SessionLocal() as db:
            row = db.get(AssistantDraftRow, draft_id)
            if row is None:
                return None
            return {"id": row.id, "fields": row.fields, "result": row.result}

    def save_review(self, batch_id: str, result: dict[str, Any], review_id: str) -> dict[str, Any]:
        now = datetime.now(timezone.utc)
        with SessionLocal.begin() as db:
            if db.get(PayoutBatchRow, batch_id) is None:
                raise KeyError(batch_id)
            row = PayoutReviewRow(
                id=review_id,
                batch_id=batch_id,
                status="ok",
                result=result,
                revision=1,
                created_at=now,
                updated_at=now,
            )
            db.add(row)
            db.flush()
            return _review_dict(row)

    def get_review(self, review_id: str) -> dict[str, Any] | None:
        with SessionLocal() as db:
            row = db.get(PayoutReviewRow, review_id)
            return _review_dict(row) if row else None

    def update_review(
        self,
        review_id: str,
        result: dict[str, Any],
        expected_revision: int,
    ) -> dict[str, Any]:
        """只更新复核单，不碰源批次、匹配决定或 CSV。

        用 revision 条件 UPDATE 单次落库：两个请求同时读到同一 revision 时，
        只有一个能写入，另一个 rowcount=0 后立刻拿到最新 revision 抛冲突。
        """
        now = datetime.now(timezone.utc)
        with SessionLocal.begin() as db:
            changed = db.execute(
                update(PayoutReviewRow)
                .where(
                    PayoutReviewRow.id == review_id,
                    PayoutReviewRow.revision == int(expected_revision),
                )
                .values(
                    result=result,
                    status="ok",
                    revision=int(expected_revision) + 1,
                    updated_at=now,
                )
            )
            if changed.rowcount != 1:  # type: ignore[attr-defined]
                row = db.get(PayoutReviewRow, review_id)
                if row is None:
                    raise KeyError(review_id)
                raise RevisionConflict(int(row.revision))
            row = db.get(PayoutReviewRow, review_id)
            if row is None:
                raise KeyError(review_id)
            db.flush()
            return _review_dict(row)


store = SqlStore()
