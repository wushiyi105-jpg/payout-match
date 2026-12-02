"""CI/发布前迁移核对：空库建到 head，旧 v0.1.1 records 库升级后仍保留旧数据。"""

from __future__ import annotations

import json
import os
import sqlite3
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
VERSIONS = ROOT / "migrations" / "versions"


def _upgrade(db: Path) -> None:
    from alembic import command
    from alembic.config import Config

    os.environ["PAYOUT_MATCH_DB"] = str(db)
    cfg = Config(str(ROOT / "alembic.ini"))
    cfg.set_main_option("script_location", str(ROOT / "migrations"))
    cfg.set_main_option("sqlalchemy.url", f"sqlite:///{db}")
    command.upgrade(cfg, "head")


def _tables(db: Path) -> list[str]:
    with sqlite3.connect(db) as conn:
        return sorted(row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'"))


def check_empty() -> dict[str, object]:
    with tempfile.TemporaryDirectory(prefix="payout-match-empty-", ignore_cleanup_errors=True) as temp:
        db = Path(temp) / "empty.db"
        _upgrade(db)
        tables = _tables(db)
        required = {
            "payout_batches",
            "payout_lines",
            "bank_entries",
            "match_decisions",
            "assistant_drafts",
            "payout_reviews",
            "records",
        }
        from payout_match.adapters.db import engine

        engine.dispose()
        return {"database": "empty", "tables": tables, "required_present": required.issubset(set(tables))}


def check_legacy() -> dict[str, object]:
    with tempfile.TemporaryDirectory(prefix="payout-match-legacy-", ignore_cleanup_errors=True) as temp:
        db = Path(temp) / "legacy.db"
        with sqlite3.connect(db) as conn:
            conn.execute(
                "CREATE TABLE records (id VARCHAR(24) PRIMARY KEY, kind VARCHAR(48) NOT NULL, "
                "status VARCHAR(16) NOT NULL, fields JSON NOT NULL, result JSON NOT NULL, "
                "created_at DATETIME NOT NULL, updated_at DATETIME NOT NULL)"
            )
            conn.execute(
                "INSERT INTO records VALUES (?,?,?,?,?,?,?)",
                ("r-legacy-1", "old", "done", "{}", "{}", "2026-11-01 00:00:00", "2026-11-01 00:00:00"),
            )
            conn.execute("CREATE TABLE alembic_version (version_num VARCHAR(32) NOT NULL PRIMARY KEY)")
            conn.execute("INSERT INTO alembic_version VALUES ('0001')")
            conn.commit()
        _upgrade(db)
        with sqlite3.connect(db) as conn:
            old_count = conn.execute("SELECT COUNT(*) FROM records").fetchone()[0]
            new_tables = [
                name
                for name in _tables(db)
                if name
                in {
                    "payout_batches",
                    "payout_lines",
                    "bank_entries",
                    "match_decisions",
                    "assistant_drafts",
                    "payout_reviews",
                }
            ]
        from payout_match.adapters.db import engine

        engine.dispose()
        return {"database": "legacy-v0.1.1", "records_preserved": old_count == 1, "new_tables": new_tables}


if __name__ == "__main__":
    result = {"empty": check_empty(), "legacy": check_legacy()}
    assert result["empty"]["required_present"], result
    assert result["legacy"]["records_preserved"], result
    assert len(result["legacy"]["new_tables"]) == 6, result
    print(json.dumps(result, ensure_ascii=False, indent=2))
