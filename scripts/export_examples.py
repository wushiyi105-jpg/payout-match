"""用临时数据库重放内置样例，导出可复核的示例文件；不污染 data/。"""

from __future__ import annotations

import json
import os
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "examples"

with tempfile.TemporaryDirectory(prefix="payout-match-examples-", ignore_cleanup_errors=True) as temp:
    os.environ["PAYOUT_MATCH_DB"] = str(Path(temp) / "examples.db")
    from payout_match.adapters.db import engine, init_db, store
    from payout_match.app.service import batch_view, configure_store, dashboard, export_bundle

    init_db()
    configure_store(store)
    summary = dashboard()["totals"]
    a = batch_view("b-261125-a")
    b = batch_view("b-261126-b")
    if a is None or b is None:
        raise SystemExit("seed batch missing")

    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "unresolved-b-261125-a.csv").write_text(
        export_bundle(a)["csv"], encoding="utf-8", newline=""
    )
    (OUT / "unresolved-b-261126-b.csv").write_text(
        export_bundle(b)["csv"], encoding="utf-8", newline=""
    )
    (OUT / "unresolved-b-261126-b.md").write_text(
        export_bundle(b)["markdown"], encoding="utf-8", newline=""
    )
    (OUT / "demo-b-261125-a.json").write_text(
        json.dumps(
            {
                "totals": summary,
                "batch": a["batch"].id,
                "summary": a["summary"],
                "unresolved": a["unresolved"],
            },
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    print("written:", *[str(path.relative_to(ROOT)) for path in sorted(OUT.glob("unresolved-*"))], sep="\n- ")
    engine.dispose()
