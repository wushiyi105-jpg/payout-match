"""FastAPI + Jinja 页面装配。"""
from __future__ import annotations

import csv
import io
import json
from pathlib import Path
from typing import Any
from uuid import uuid4

from fastapi import FastAPI, Form, Request
from fastapi.responses import HTMLResponse, PlainTextResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates

from payout_match.adapters.db import init_db, store
from payout_match.app.service import execute
from payout_match.domain.reconcile import DomainError
from payout_match.iface.config import PRODUCT

ROOT = Path(__file__).resolve().parents[2]
SETTINGS_PATH = ROOT / "data" / "settings.json"
TEMPLATES = Jinja2Templates(directory=str(ROOT / "templates"))
TEMPLATES.env.globals["p"] = PRODUCT

app = FastAPI(title="Payout Match")
app.mount("/static", StaticFiles(directory=str(ROOT / "static")), name="static")
init_db()


def load_settings() -> dict[str, Any]:
    defaults = {"display_name": "本机用户", "unit": "件"}
    data = json.loads(SETTINGS_PATH.read_text("utf-8")) if SETTINGS_PATH.exists() else {}
    return {**defaults, **data}


def load_ai() -> dict[str, Any]:
    data = json.loads(SETTINGS_PATH.read_text("utf-8")) if SETTINGS_PATH.exists() else {}
    ai = data.get("ai", {})
    key = ai.get("api_key", "")
    return {"base_url": ai.get("base_url", ""), "model": ai.get("model", ""),
            "key_mask": ("••••" + key[-4:]) if key else "未保存"}


def save_settings(**patch: Any) -> None:
    data = json.loads(SETTINGS_PATH.read_text("utf-8")) if SETTINGS_PATH.exists() else {}
    data.update(patch)
    SETTINGS_PATH.parent.mkdir(parents=True, exist_ok=True)
    SETTINGS_PATH.write_text(json.dumps(data, ensure_ascii=False, indent=2), "utf-8")


def values(request: Request) -> dict[str, str]:
    return {name: request.query_params.get(name, "") for name in request.query_params}


@app.get("/", response_class=HTMLResponse)
def landing(request: Request):
    sample = execute(PRODUCT["sample"])["result"]
    return TEMPLATES.TemplateResponse(request, "landing.html", {"sample": sample})


@app.get("/app", response_class=HTMLResponse)
def workbench(request: Request):
    draft = None
    vals = {}
    draft_id = request.query_params.get("draft")
    if draft_id:
        rec = store.get(draft_id)
        if rec and rec["kind"] == "assistant-draft":
            draft = rec
            vals = rec["fields"]
    return TEMPLATES.TemplateResponse(request, "index.html", {
        "values": vals, "records": store.list("payout-match", 6), "draft": draft, "error": None,
    })


@app.post("/app/run")
async def run_product(request: Request):
    form = await request.form()
    fields = {}
    for item in PRODUCT["fields"]:
        name = item["name"]
        if item.get("type") == "file":
            upload = form.get(name)
            if upload and getattr(upload, "filename", ""):
                fields[name] = {"filename": upload.filename, "size": 0}
            else:
                fields[name] = ""
        else:
            fields[name] = str(form.get(name, ""))
    try:
        data = execute(fields)
        store.save("payout-match", data["status"], data["fields"], data["result"], data["id"])
    except DomainError as exc:
        return TEMPLATES.TemplateResponse(request, "index.html", {
            "values": fields, "records": store.list("payout-match", 6), "draft": None, "error": str(exc),
        }, status_code=400)
    return RedirectResponse(f"/app/records/{data['id']}", status_code=303)


@app.get("/app/records", response_class=HTMLResponse)
def record_list(request: Request):
    return TEMPLATES.TemplateResponse(request, "list.html", {"records": store.list("payout-match", 40)})


@app.get("/app/records/{record_id}.md", response_class=PlainTextResponse)
def export_md(record_id: str):
    rec = store.get(record_id)
    if rec is None:
        return PlainTextResponse("记录不存在", status_code=404)
    return PlainTextResponse(_markdown(rec), media_type="text/markdown; charset=utf-8",
                             headers={"Content-Disposition": f'attachment; filename="{record_id}.md"'})


@app.get("/app/records/{record_id}.csv", response_class=PlainTextResponse)
def export_csv(record_id: str):
    rec = store.get(record_id)
    if rec is None:
        return PlainTextResponse("记录不存在", status_code=404)
    content = rec["result"].get("artifact", {}).get("content", "")
    if not content:
        rows = [{"label": m["label"], "value": m["value"]} for m in rec["result"].get("metrics", [])]
        out = io.StringIO()
        w = csv.DictWriter(out, fieldnames=["label", "value"])
        w.writeheader()
        w.writerows(rows)
        content = out.getvalue()
    return PlainTextResponse(content, media_type="text/csv; charset=utf-8",
                             headers={"Content-Disposition": f'attachment; filename="{record_id}.csv"'})


@app.get("/app/records/{record_id}", response_class=HTMLResponse)
def record_detail(request: Request, record_id: str):
    rec = store.get(record_id)
    if rec is None:
        return PlainTextResponse("记录不存在", status_code=404)
    return TEMPLATES.TemplateResponse(request, "record.html", {"rec": rec})


def _markdown(rec: dict[str, Any]) -> str:
    lines = [f"# {rec['result']['title']}", "", rec["result"]["summary"], ""]
    for m in rec["result"].get("metrics", []):
        lines.append(f"- **{m['label']}**：{m['value']}")
    for section in rec["result"].get("sections", []):
        lines += ["", f"## {section['heading']}"]
        if section.get("type") == "table":
            lines.append("| " + " | ".join(section["columns"]) + " |")
            lines.append("| " + " | ".join("---" for _ in section["columns"]) + " |")
            for row in section["rows"]:
                lines.append("| " + " | ".join(str(v) for v in row) + " |")
        elif section.get("type") == "list":
            for item in section.get("items", []):
                lines.append(f"- {item}")
        else:
            lines.append(section.get("text", ""))
    return "\n".join(lines) + "\n"


@app.get("/app/assistant", response_class=HTMLResponse)
def assistant(request: Request):
    return TEMPLATES.TemplateResponse(request, "assistant.html", {"proposal": None, "text": ""})


@app.post("/app/assistant", response_class=HTMLResponse)
async def assistant_run(request: Request, text: str = Form("")):
    from payout_match.domain.reconcile import assistant_proposal
    proposal = assistant_proposal(text)
    draft_id = None
    fields = {k: str(v) for k, v in proposal.get("fields", {}).items()}
    record_id = "draft-" + uuid4().hex[:8]
    store.save("assistant-draft", "draft", fields, {"summary": "AI 草稿", "title": "字段草稿", "metrics": [], "sections": []}, record_id)
    draft_id = record_id
    return TEMPLATES.TemplateResponse(request, "assistant.html", {"proposal": proposal, "text": text, "draft_id": draft_id})


@app.get("/app/me", response_class=HTMLResponse)
def me(request: Request):
    return TEMPLATES.TemplateResponse(request, "me.html", {"settings": load_settings()})


@app.get("/app/settings", response_class=HTMLResponse)
def settings_page(request: Request):
    return TEMPLATES.TemplateResponse(request, "settings.html", {"settings": load_settings(), "ai": load_ai()})


@app.post("/app/settings")
def save_profile(display_name: str = Form("本机用户"), unit: str = Form("件")):
    save_settings(display_name=display_name, unit=unit)
    return RedirectResponse("/app/settings", status_code=303)


@app.post("/app/settings/ai")
def save_ai(base_url: str = Form(""), model: str = Form(""), api_key: str = Form("")):
    data = json.loads(SETTINGS_PATH.read_text("utf-8")) if SETTINGS_PATH.exists() else {}
    ai = data.get("ai", {})
    ai.update({"base_url": base_url, "model": model})
    if api_key.strip():
        ai["api_key"] = api_key.strip()
    data["ai"] = ai
    SETTINGS_PATH.parent.mkdir(parents=True, exist_ok=True)
    SETTINGS_PATH.write_text(json.dumps(data, ensure_ascii=False, indent=2), "utf-8")
    return RedirectResponse("/app/settings", status_code=303)


@app.get("/help", response_class=HTMLResponse)
def help_page(request: Request):
    return TEMPLATES.TemplateResponse(request, "help.html", {})
