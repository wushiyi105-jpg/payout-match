"""FastAPI + Jinja 页面装配：导入、双边对账、决定、导出。"""

from __future__ import annotations

import os
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from fastapi import FastAPI, Form, Request
from fastapi.responses import HTMLResponse, JSONResponse, PlainTextResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates

from payout_match.adapters.db import init_db, store
from payout_match.adapters.model_api import OpenAICompatibleClient
from payout_match.app import review_task
from payout_match.app.assistant import generate_draft
from payout_match.app.review import (
    ReviewError,
    build_context,
    normalize_memo_body,
    review_markdown,
)
from payout_match.app.service import (
    accept_match,
    batch_view,
    close_batch,
    commit_import,
    configure_store,
    dashboard,
    export_bundle,
    ignore_bank,
    ignore_line,
    preview_import,
)
from payout_match.domain.matching import DomainError
from payout_match.iface.config import PRODUCT
from payout_match.iface.settings_store import SettingsError, SettingsStore
from payout_match.ports.model_client import ModelClient, ModelError
from payout_match.ports.store import RevisionConflict

ROOT = Path(__file__).resolve().parents[2]
SETTINGS_PATH = Path(os.getenv("PAYOUT_MATCH_SETTINGS", str(ROOT / "data" / "settings.json")))
SLUG = PRODUCT.get("slug") or PRODUCT.get("repo") or "payout-match"
settings_store = SettingsStore(SETTINGS_PATH, default_unit="CNY")
TEMPLATES = Jinja2Templates(directory=str(ROOT / "templates"))
TEMPLATES.env.globals["config_fingerprint"] = (
    lambda: review_task.config_fingerprint(settings_store.ai_config() or {})
)
TEMPLATES.env.globals["current_destination"] = lambda: review_task.destination_label(settings_store.ai_config() or {})
TEMPLATES.env.globals["current_model"] = lambda: (settings_store.ai_config() or {}).get("model", "")
TEMPLATES.env.globals["p"] = PRODUCT
try:
    _dist_version = __import__("importlib.metadata", fromlist=["version"]).version
    PRODUCT["version"] = _dist_version(PRODUCT.get("slug") or PRODUCT["name"].lower())
except Exception:
    pass

app = FastAPI(title=PRODUCT["name"])
app.mount("/static", StaticFiles(directory=str(ROOT / "static")), name="static")
init_db()
configure_store(store)

PLATFORM_MAP_FIELDS = ("order", "net", "date", "batch", "gross", "fee", "refund")
BANK_MAP_FIELDS = ("ref", "amount", "date")


def load_settings() -> dict[str, Any]:
    return settings_store.read()


def build_model_client(config: dict[str, str]) -> ModelClient:
    return OpenAICompatibleClient(
        config["base_url"],
        config["model"],
        config["api_key"],
        ROOT / "prompts" / f"{SLUG}_extract.md",
    )


def _read_upload(upload: Any) -> str:
    if upload is None or not getattr(upload, "filename", ""):
        return ""
    try:
        raw = upload.file.read()
    finally:
        upload.file.close()
    for encoding in ("utf-8-sig", "gb18030"):
        try:
            return raw.decode(encoding)
        except UnicodeDecodeError:
            continue
    raise DomainError(f"文件 {upload.filename} 不是 UTF-8 或 GB18030 文本")


def _meta_from_form(form: dict[str, Any]) -> dict[str, str]:
    return {
        key: str(form.get(key) or "").strip()
        for key in (
            "label",
            "platform",
            "account",
            "bank_account",
            "currency",
            "timezone",
            "amount_unit",
        )
    }


def _preview_payload(request_form: dict[str, Any]) -> dict[str, Any]:
    platform_text = str(request_form.get("platform_text") or "").strip()
    bank_text = str(request_form.get("bank_text") or "").strip()
    platform_text = platform_text or _read_upload(request_form.get("platform_file"))
    bank_text = bank_text or _read_upload(request_form.get("bank_file"))
    data = preview_import(platform_text, bank_text, _meta_from_form(request_form))
    data["platform_source"] = getattr(request_form.get("platform_file"), "filename", "") or "粘贴的平台 CSV"
    data["bank_source"] = getattr(request_form.get("bank_file"), "filename", "") or "粘贴的银行 CSV"
    return data


def _apply_draft_mapping(preview_data: dict[str, Any], draft: dict[str, Any] | None) -> None:
    if not draft:
        return
    fields = draft.get("fields", {})
    for key in PLATFORM_MAP_FIELDS:
        value = str(fields.get(key) or "").strip()
        if value and value in preview_data["platform"]["headers"]:
            preview_data["platform"]["mapping"][key] = value
    for key in ("ref", "amount"):
        value = str(fields.get(key) or "").strip()
        if value and value in preview_data["bank"]["headers"]:
            preview_data["bank"]["mapping"][key] = value
    # AI 的字段名是 bank_date；页面映射键是 date，提交表单仍是 bank_date。
    value = str(fields.get("bank_date") or fields.get("date") or "").strip()
    if value and value in preview_data["bank"]["headers"]:
        preview_data["bank"]["mapping"]["date"] = value
    unit = str(fields.get("amount_unit") or "").strip()
    if unit in {"yuan", "cent"}:
        preview_data["meta"]["amount_unit"] = unit


def _render_import(
    request: Request,
    *,
    draft: dict[str, Any] | None = None,
    draft_id: str = "",
    error: str = "",
    form: dict[str, Any] | None = None,
    status_code: int = 200,
) -> HTMLResponse:
    return TEMPLATES.TemplateResponse(
        request,
        "import.html",
        {"draft": draft, "draft_id": draft_id, "error": error, "form": form or {}},
        status_code=status_code,
    )


def _render_preview(
    request: Request, data: dict[str, Any], draft: dict[str, Any] | None = None, error: str = ""
) -> HTMLResponse:
    _apply_draft_mapping(data, draft)
    return TEMPLATES.TemplateResponse(request, "import_preview.html", {"preview": data, "draft": draft, "error": error})


def _mapping(form: dict[str, Any], kind: str) -> dict[str, str]:
    fields = PLATFORM_MAP_FIELDS if kind == "platform" else BANK_MAP_FIELDS
    return {field: str(form.get(f"{kind}_{field}") or "").strip() for field in fields}


def _conflict(request: Request, exc: RevisionConflict, batch_id: str) -> HTMLResponse:
    current = batch_view(batch_id)
    return TEMPLATES.TemplateResponse(
        request,
        "conflict.html",
        {"current": current, "stale_revision": exc.current, "batch_id": batch_id},
        status_code=409,
    )


def _not_found(request: Request, message: str = "找不到这个页面。") -> HTMLResponse:
    return TEMPLATES.TemplateResponse(request, "not_found.html", {"message": message}, status_code=404)


def _render_review_consent(
    request: Request,
    view: dict[str, Any],
    *,
    error: str = "",
    status_code: int = 200,
) -> HTMLResponse:
    ai = settings_store.ai_view()
    return TEMPLATES.TemplateResponse(
        request,
        "review_consent.html",
        {
            "view": view,
            "scope": build_context(view),
            "ai": ai,
            "error": error,
            "configured": ai["configured"],
            "verified": ai["verified"],
        },
        status_code=status_code,
    )


def _render_review(
    request: Request,
    review: dict[str, Any],
    *,
    saved: bool = False,
    error: str = "",
    stale: bool = False,
    conflict_current: int = 0,
    draft_title: str = "",
    draft_body: str = "",
    status_code: int = 200,
) -> HTMLResponse:
    result = review["result"]
    batch_id = str(result.get("source", {}).get("batch_id", ""))
    view = batch_view(batch_id)
    if view is not None:
        stale = stale or int(view["batch"].revision) != int(result.get("source", {}).get("revision", 0))
    return TEMPLATES.TemplateResponse(
        request,
        "review.html",
        {
            "review": review,
            "result": result,
            "view": view,
            "saved": saved,
            "error": error,
            "stale": stale,
            "conflict_current": conflict_current,
            "draft_title": draft_title,
            "draft_body": draft_body,
        },
        status_code=status_code,
    )


def _batch_token(view: dict[str, Any]) -> str:
    batch = view["batch"]
    return str(getattr(batch, "revision", "") or getattr(batch, "created_at", "") or getattr(batch, "id", ""))


def _batch_ref(view: dict[str, Any]) -> dict[str, Any]:
    batch = view["batch"]
    return {
        "id": str(getattr(batch, "id", "")),
        "created_at": str(getattr(batch, "created_at", "")),
        "revision": int(getattr(batch, "revision", 0)),
    }


def _drive_task(state: dict[str, Any], view: dict[str, Any], config: dict[str, str]) -> dict[str, Any]:
    def save(st: dict[str, Any], expected: int) -> None:
        review_task.save_task(st, expected)

    state = review_task.drive(
        state, view, build_model_client(config), config, save, source_version=_batch_token(view)
    )
    if state["status"] == "done" and not state.get("review_id"):
        _save_completed_review(state)
        return state
    expected = int(state["version"])
    state["version"] = expected + 1
    review_task.save_task(state, expected)
    return state


def _save_completed_review(state: dict[str, Any]) -> str:
    """任务完成时落复核单；重复调用返回已有 review_id。"""
    if state.get("review_id"):
        return str(state["review_id"])
    result = dict(state.get("result") or {})
    memo = dict(result.get("memo") or {})
    memo["saved_at"] = datetime.now(timezone.utc).isoformat()
    result["memo"] = memo
    review_id = f"payout-review-{state['task_id']}"
    store.save_review(str(state["run_id"]), result, review_id)
    expected = int(state["version"])
    state["version"] = expected + 1
    state["result"] = result
    state["review_id"] = review_id
    review_task.save_task(state, expected)
    return review_id


@app.get("/", response_class=HTMLResponse)
def landing(request: Request):
    data = dashboard()
    first = data["views"][0] if data["views"] else None
    return TEMPLATES.TemplateResponse(request, "landing.html", {"data": data, "first": first})


@app.get("/app", response_class=HTMLResponse)
def workbench(request: Request):
    return TEMPLATES.TemplateResponse(request, "workbench.html", {"data": dashboard()})


@app.get("/app/batches", response_class=HTMLResponse)
def batch_list(request: Request):
    return TEMPLATES.TemplateResponse(request, "batch_list.html", {"data": dashboard()})


@app.get("/app/batches/{batch_id}", response_class=HTMLResponse)
def batch_detail(request: Request, batch_id: str):
    view = batch_view(batch_id)
    if view is None:
        return _not_found(request, "找不到这个结算批次。")
    duplicate = bool(request.query_params.get("duplicate"))
    accepted = bool(request.query_params.get("accepted"))
    error = request.query_params.get("error", "")
    return TEMPLATES.TemplateResponse(
        request,
        "batch.html",
        {
            "view": view,
            "duplicate": duplicate,
            "accepted": accepted,
            "error": error,
        },
    )


@app.get("/app/batches/{batch_id}/export/unresolved.csv", response_class=PlainTextResponse)
def export_unresolved_csv(batch_id: str):
    view = batch_view(batch_id)
    if view is None:
        return PlainTextResponse("批次不存在", status_code=404)
    content = export_bundle(view)["csv"]
    return PlainTextResponse(
        "\ufeff" + content,
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{batch_id}-unresolved.csv"'},
    )


@app.get("/app/batches/{batch_id}/export/unresolved.md", response_class=PlainTextResponse)
def export_unresolved_md(batch_id: str):
    view = batch_view(batch_id)
    if view is None:
        return PlainTextResponse("批次不存在", status_code=404)
    return PlainTextResponse(
        export_bundle(view)["markdown"],
        media_type="text/markdown; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{batch_id}-unresolved.md"'},
    )


@app.get("/app/imports/new", response_class=HTMLResponse)
def import_page(request: Request):
    draft = None
    draft_id = request.query_params.get("draft", "")
    if draft_id:
        draft = store.get_draft(draft_id)
    return _render_import(request, draft=draft, draft_id=draft_id)


@app.post("/app/imports/preview", response_class=HTMLResponse)
async def import_preview(request: Request):
    form = await request.form()
    try:
        data = _preview_payload(dict(form))
    except DomainError as exc:
        return _render_import(
            request,
            draft=None,
            draft_id=str(form.get("draft_id") or ""),
            error=str(exc),
            form=dict(form),
            status_code=400,
        )
    draft = store.get_draft(str(form.get("draft_id") or "")) if form.get("draft_id") else None
    return _render_preview(request, data, draft)


@app.post("/app/imports/commit", response_class=HTMLResponse)
async def import_commit(request: Request):
    form = await request.form()
    try:
        result = commit_import(
            platform_text=str(form.get("platform_text") or ""),
            bank_text=str(form.get("bank_text") or ""),
            meta=_meta_from_form(dict(form)),
            platform_mapping=_mapping(dict(form), "platform"),
            bank_mapping=_mapping(dict(form), "bank"),
            platform_source=str(form.get("platform_source") or ""),
            bank_source=str(form.get("bank_source") or ""),
        )
    except (DomainError, ValueError) as exc:
        try:
            data = _preview_payload(dict(form))
        except DomainError:
            return _render_import(
                request,
                draft=None,
                draft_id=str(form.get("draft_id") or ""),
                error=str(exc),
                form=dict(form),
                status_code=400,
            )
        return _render_preview(request, data, None, str(exc))
    return RedirectResponse(f"/app/batches/{result['batch_id']}?duplicate={int(result['duplicate'])}", status_code=303)


@app.post("/app/batches/{batch_id}/accept")
def accept(
    request: Request,
    batch_id: str,
    line_id: str = Form(...),
    bank_entry_id: str = Form(...),
    base_revision: int = Form(...),
    note: str = Form(""),
):
    try:
        accept_match(batch_id, line_id, bank_entry_id, base_revision, note=note)
    except RevisionConflict as exc:
        return _conflict(request, exc, batch_id)
    except DomainError as exc:
        return RedirectResponse(f"/app/batches/{batch_id}?error={str(exc)}", status_code=303)
    return RedirectResponse(f"/app/batches/{batch_id}?accepted=1", status_code=303)


@app.post("/app/batches/{batch_id}/ignore-line")
def ignore_platform(
    request: Request,
    batch_id: str,
    line_id: str = Form(...),
    base_revision: int = Form(...),
    note: str = Form("人工确认平台差异"),
):
    try:
        ignore_line(batch_id, line_id, base_revision, note=note)
    except RevisionConflict as exc:
        return _conflict(request, exc, batch_id)
    except DomainError as exc:
        return RedirectResponse(f"/app/batches/{batch_id}?error={str(exc)}", status_code=303)
    return RedirectResponse(f"/app/batches/{batch_id}?accepted=1", status_code=303)


@app.post("/app/batches/{batch_id}/ignore-bank")
def ignore_bank_entry(
    request: Request,
    batch_id: str,
    bank_entry_id: str = Form(...),
    base_revision: int = Form(...),
    note: str = Form("人工确认银行多出"),
):
    try:
        ignore_bank(batch_id, bank_entry_id, base_revision, note=note)
    except RevisionConflict as exc:
        return _conflict(request, exc, batch_id)
    except DomainError as exc:
        return RedirectResponse(f"/app/batches/{batch_id}?error={str(exc)}", status_code=303)
    return RedirectResponse(f"/app/batches/{batch_id}?accepted=1", status_code=303)


@app.post("/app/batches/{batch_id}/close")
def close(request: Request, batch_id: str, base_revision: int = Form(...)):
    try:
        close_batch(batch_id, base_revision)
    except RevisionConflict as exc:
        return _conflict(request, exc, batch_id)
    except DomainError as exc:
        return RedirectResponse(f"/app/batches/{batch_id}?error={str(exc)}", status_code=303)
    return RedirectResponse(f"/app/batches/{batch_id}?accepted=1", status_code=303)


@app.get("/app/batches/{batch_id}/review", response_class=HTMLResponse)
def review_consent(request: Request, batch_id: str):
    view = batch_view(batch_id)
    if view is None:
        return _not_found(request, "找不到这个结算批次。")
    return _render_review_consent(request, view)


@app.post("/app/batches/{batch_id}/review", response_class=HTMLResponse)
def review_run(request: Request, batch_id: str, confirm_send: str = Form(""), config_fingerprint: str = Form("")):
    view = batch_view(batch_id)
    if view is None:
        return _not_found(request, "找不到这个结算批次。")
    if confirm_send not in {"yes", "on", "1"}:
        return _render_review_consent(request, view, error="请先核对发送范围并勾选确认，再发送给模型。", status_code=400)
    try:
        config = settings_store.ai_config()
        if config is None or config_fingerprint != review_task.config_fingerprint(config):
            return _render_review_consent(request, view, error="确认页已过期；请重新打开确认页后再发送。", status_code=409)
        if config is None:
            return _render_review_consent(
                request,
                view,
                error="尚未保存完整的模型 Base URL、模型名和 Key；先到设置页配置。",
                status_code=400,
            )
        token = _batch_token(view)
        state = review_task.new_task(_batch_ref(view), config, f"review:{batch_id}:{token}", token)
        state, _created = review_task.create_task(state)
        if state["status"] == "done":
            return RedirectResponse(f"/app/reviews/{_save_completed_review(state)}", status_code=303)
        state = _drive_task(state, view, config)
        if state["status"] != "done":
            return RedirectResponse(f"/app/review-tasks/{state['task_id']}", status_code=303)
        return RedirectResponse(f"/app/reviews/{_save_completed_review(state)}", status_code=303)
    except (SettingsError, ModelError, ReviewError) as exc:
        message = exc.message if isinstance(exc, ModelError) else str(exc)
        return _render_review_consent(request, view, error=message, status_code=502)


@app.get("/app/review-tasks/{task_id}", response_class=HTMLResponse)
def review_task_page(request: Request, task_id: str):
    state = review_task.get_task(task_id)
    if state is None:
        return _not_found(request, "找不到这个复核任务。")
    view = batch_view(str(state["run_id"]))
    stale = view is not None and _batch_token(view) != str(state.get("source_version") or "")
    return TEMPLATES.TemplateResponse(
        request,
        "review_task.html",
        {"task": state, "view": view, "stale": stale},
    )

@app.post("/app/review-tasks/{task_id}/advance")
def review_task_advance(task_id: str):
    state = review_task.get_task(task_id)
    if state is None:
        return RedirectResponse("/app/batches", status_code=303)
    view = batch_view(str(state["run_id"]))
    if view is None:
        return RedirectResponse(f"/app/review-tasks/{task_id}", status_code=303)
    config = settings_store.ai_config()
    if config is None:
        return RedirectResponse(f"/app/review-tasks/{task_id}", status_code=303)
    if state["status"] == "done":
        return RedirectResponse(f"/app/reviews/{_save_completed_review(state)}", status_code=303)
    if state["status"] in ("paused", "failed"):
        try:
            review_task.resume_task(state)
        except review_task.TaskConflict:
            pass
        state = review_task.get_task(task_id) or state

    try:
        state = _drive_task(state, view, config)
    except review_task.TaskConflict:
        state = review_task.get_task(task_id) or state
    if state["status"] == "done":
        return RedirectResponse(f"/app/reviews/{_save_completed_review(state)}", status_code=303)
    return RedirectResponse(f"/app/review-tasks/{task_id}", status_code=303)

@app.post("/app/review-tasks/{task_id}/cancel")
def review_task_cancel(task_id: str):
    state = review_task.get_task(task_id)
    if state is not None and state["status"] in ("running", "paused", "failed"):
        try:
            review_task.cancel_task(state, int(state["version"]))
        except review_task.TaskConflict:
            pass
    return RedirectResponse(f"/app/review-tasks/{task_id}", status_code=303)

@app.post("/app/review-tasks/{task_id}/reconfirm")
def review_task_reconfirm(task_id: str, config_fingerprint: str = Form("")):
    state = review_task.get_task(task_id)
    if state is None:
        return RedirectResponse("/app/batches", status_code=303)
    view = batch_view(str(state["run_id"]))
    config = settings_store.ai_config()
    if view is None or config is None:
        return RedirectResponse(f"/app/review-tasks/{task_id}", status_code=303)
    if state["status"] != "config_changed":
        return RedirectResponse(f"/app/review-tasks/{task_id}", status_code=303)
    if config_fingerprint != review_task.config_fingerprint(config):
        return PlainTextResponse("确认页已过期；请重新打开任务页后再确认。", status_code=409)
    expected = int(state["version"])
    state["version"] = expected + 1
    state["status"] = "running"
    state["config_fingerprint"] = review_task.config_fingerprint(config)
    state["destination"] = review_task.destination_label(config)
    state["model_label"] = config["model"]
    state["deadline_at"] = (datetime.now(timezone.utc) + review_task.TASK_TTL).isoformat()
    state["last_error"] = ""
    review_task.save_task(state, expected)
    return RedirectResponse(f"/app/review-tasks/{task_id}", status_code=303)


@app.post("/app/review-tasks/{task_id}/resume")
def review_task_resume(task_id: str):
    state = review_task.get_task(task_id)
    if state is not None:
        try:
            review_task.resume_task(state)
        except review_task.TaskConflict:
            pass
    return review_task_advance(task_id)

@app.get("/app/reviews/{review_id}", response_class=HTMLResponse)
def review_detail(request: Request, review_id: str, saved: int = 0):
    review = store.get_review(review_id)
    if review is None:
        return _not_found(request, "找不到这张回款复核单。")
    return _render_review(request, review, saved=bool(saved))


@app.post("/app/reviews/{review_id}/memo", response_class=HTMLResponse)
def review_memo_save(
    request: Request,
    review_id: str,
    title: str = Form(""),
    body: str = Form(""),
    base_revision: int = Form(...),
):
    review = store.get_review(review_id)
    if review is None:
        return _not_found(request, "找不到这张回款复核单。")
    if int(review["revision"]) != int(base_revision):
        return _render_review(
            request,
            review,
            error="这张复核单已被其他人更新；页面保留你的输入，请先看当前版本。",
            conflict_current=int(review["revision"]),
            draft_title=title,
            draft_body=body,
            status_code=409,
        )
    batch_id = str(review["result"].get("source", {}).get("batch_id", ""))
    view = batch_view(batch_id)
    if view is None:
        return _not_found(request, "源批次已不存在，复核单不能保存。")
    try:
        cleaned = normalize_memo_body(view, body)
    except ReviewError as exc:
        return _render_review(
            request,
            review,
            error=str(exc),
            draft_title=title,
            draft_body=body,
            status_code=400,
        )
    result = dict(review["result"])
    memo = dict(result.get("memo") or {})
    memo["title"] = (title.strip() or str(memo.get("title") or "回款复核单"))[:160]
    memo["body"] = cleaned
    memo["edited_at"] = datetime.now(timezone.utc).isoformat()
    result["memo"] = memo
    try:
        store.update_review(review_id, result, int(base_revision))
    except RevisionConflict as exc:
        current = store.get_review(review_id) or review
        return _render_review(
            request,
            current,
            error="复核单已被其他人更新，本次没有覆盖；页面保留你的输入。",
            conflict_current=int(exc.current),
            draft_title=title,
            draft_body=body,
            status_code=409,
        )
    return RedirectResponse(f"/app/reviews/{review_id}?saved=1", status_code=303)


@app.get("/app/reviews/{review_id}/export.md", response_class=PlainTextResponse)
def review_export_md(review_id: str):
    review = store.get_review(review_id)
    if review is None:
        return PlainTextResponse("复核单不存在", status_code=404)
    return PlainTextResponse(
        review_markdown(review["result"]),
        media_type="text/markdown; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{review_id}.md"'},
    )


@app.get("/app/assistant")
def assistant_page(request: Request):
    return TEMPLATES.TemplateResponse(
        request,
        "assistant.html",
        {
            "p": PRODUCT,
            "ai": settings_store.ai_view(),
            "text": "",
            "proposal": None,
            "draft_id": "",
            "error": "",
        },
    )


@app.post("/app/assistant")
def assistant_run(request: Request, text: str = Form("")):
    ai = settings_store.ai_view()
    try:
        config = settings_store.ai_config()
        if config is None:
            raise SettingsError("尚未保存完整的 Base URL、模型名和 Key")
        draft = generate_draft(text, build_model_client(config), PRODUCT["ai_fields"], config["model"])
        draft_id = store.save_draft(
            {k: v for k, v in draft["fields"].items() if k in {f["name"] for f in PRODUCT["ai_fields"]}}, draft
        )
        draft["draft_id"] = draft_id
    except SettingsError as exc:
        return TEMPLATES.TemplateResponse(
            request,
            "assistant.html",
            {
                "p": PRODUCT,
                "ai": ai,
                "text": text,
                "proposal": None,
                "draft_id": "",
                "error": str(exc),
            },
        )
    except ModelError as exc:
        return TEMPLATES.TemplateResponse(
            request,
            "assistant.html",
            {
                "p": PRODUCT,
                "ai": ai,
                "text": text,
                "proposal": None,
                "draft_id": "",
                "error": exc.message,
            },
        )
    return TEMPLATES.TemplateResponse(
        request,
        "assistant.html",
        {
            "p": PRODUCT,
            "ai": ai,
            "text": text,
            "proposal": draft,
            "draft_id": draft["draft_id"],
            "error": "",
        },
    )


@app.get("/app/me", response_class=HTMLResponse)
def me(request: Request):
    return TEMPLATES.TemplateResponse(request, "me.html", {"settings": load_settings()})


@app.get("/app/settings")
def settings_page(request: Request):
    return TEMPLATES.TemplateResponse(
        request,
        "settings.html",
        {
            "p": PRODUCT,
            "settings": load_settings(),
            "ai": settings_store.ai_view(),
        },
    )


@app.post("/app/settings")
def save_profile(display_name: str = Form("本机用户"), unit: str = Form("CNY")):
    settings_store.save_profile(display_name, unit)
    return RedirectResponse("/app/settings", status_code=303)


@app.get("/app/settings/ai")
def ai_settings_page(request: Request, saved: int = 0):
    return TEMPLATES.TemplateResponse(
        request,
        "settings_ai.html",
        {
            "p": PRODUCT,
            "ai": settings_store.ai_view(),
            "error": "",
            "saved": bool(saved),
        },
    )


@app.post("/app/settings/ai")
def save_ai(base_url: str = Form(""), model: str = Form(""), api_key: str = Form("")):
    settings_store.save_ai(base_url, model, api_key)
    return RedirectResponse("/app/settings/ai?saved=1", status_code=303)


@app.post("/app/settings/ai/test")
def test_ai(request: Request):
    config = settings_store.ai_config()
    if config is None:
        return TEMPLATES.TemplateResponse(
            request,
            "settings_ai.html",
            {
                "p": PRODUCT,
                "ai": settings_store.ai_view(),
                "error": "先保存 Base URL、模型名和 Key，再测试",
                "saved": False,
            },
        )
    try:
        build_model_client(config).test_connection()
    except (ModelError, SettingsError) as exc:
        message = exc.message if isinstance(exc, ModelError) else str(exc)
        settings_store.mark_test(False, message)
        return TEMPLATES.TemplateResponse(
            request,
            "settings_ai.html",
            {
                "p": PRODUCT,
                "ai": settings_store.ai_view(),
                "error": message,
                "saved": False,
            },
        )
    settings_store.mark_test(True)
    return RedirectResponse("/app/settings/ai?saved=1", status_code=303)


@app.post("/app/settings/ai/delete-key")
def delete_ai_key():
    settings_store.delete_key()
    return RedirectResponse("/app/settings/ai?saved=1", status_code=303)


@app.get("/app/records")
def legacy_records():
    return RedirectResponse("/app/batches", status_code=307)


@app.get("/app/records/{record_id}")
def legacy_record(record_id: str):
    return RedirectResponse(f"/app/batches/{record_id}", status_code=307)


@app.get("/app/run")
def legacy_run():
    return RedirectResponse("/app/imports/new", status_code=307)


@app.get("/help", response_class=HTMLResponse)
def help_page(request: Request):
    return TEMPLATES.TemplateResponse(request, "help.html", {})


@app.get("/health", response_class=JSONResponse)
def health():
    data = dashboard()
    return {
        "status": "ok",
        "version": "0.1.11",
        "batches": data["totals"]["batch_count"],
        "open_items": data["totals"]["open_count"],
    }


@app.exception_handler(404)
def handle_404(request: Request, exc: Any):  # pragma: no cover - 框架级兜底
    return _not_found(request)
