"""CLI 入口：python -m payout_match web / demo / doctor。"""

from __future__ import annotations

import json
import os
from pathlib import Path

import typer
import uvicorn

from payout_match.adapters.db import DB_PATH, init_db, store
from payout_match.app.service import batch_view, configure_store
from payout_match.iface.settings_store import SettingsStore

ROOT = Path(__file__).resolve().parents[1]
settings_store = SettingsStore(
    Path(os.getenv("PAYOUT_MATCH_SETTINGS", str(ROOT / "data" / "settings.json"))),
    default_unit="CNY",
)

app = typer.Typer(help="Payout Match：平台结算与银行到账双边对账")


def _boot() -> None:
    init_db()
    configure_store(store)


@app.command()
def web(host: str = "127.0.0.1", port: int = 8000) -> None:
    """启动 Web 工作台。"""
    _boot()
    uvicorn.run("payout_match.iface.web:app", host=host, port=port, reload=False)


@app.command()
def demo(json_out: bool = False) -> None:
    """用内置样例跑一次双边对账。"""
    _boot()
    view = batch_view("b-261125-a")
    if view is None:
        raise typer.Exit(code=1)
    if json_out:
        payload = {
            "batch": view["batch"].id,
            "summary": view["summary"],
            "unresolved": view["unresolved"],
        }
        typer.echo(json.dumps(payload, ensure_ascii=False, indent=2))
        return
    summary = view["summary"]
    typer.echo(f"{view['batch'].label}：{summary['open_count']} 项待核对，差额 ¥{summary['difference_text']}")
    for item in view["unresolved"]:
        typer.echo(f"- {item['kind_label']} {item['ref']} ¥{item['amount_text']}（CSV 第 {item['source_row']} 行）")


@app.command()
def doctor(json_out: bool = False) -> None:
    """检查数据库、样例和模型配置；不发送模型请求。"""
    _boot()
    view = batch_view("b-261125-a")
    ai = settings_store.ai_view()
    checks = {
        "database": str(DB_PATH),
        "database_exists": DB_PATH.exists(),
        "seed_batch": view["batch"].id if view else None,
        "open_items": view["summary"]["open_count"] if view else None,
        "model_configured": ai["configured"],
        "model_verified": ai["verified"],
        "prompt_exists": (ROOT / "prompts" / "payout-match_extract.md").exists(),
    }
    if json_out:
        typer.echo(json.dumps(checks, ensure_ascii=False, indent=2))
    else:
        for key, value in checks.items():
            typer.echo(f"{key}: {value}")


if __name__ == "__main__":
    app()
