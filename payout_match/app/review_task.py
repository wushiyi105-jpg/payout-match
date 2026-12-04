"""带日志重放的 AI 复核任务。

一次请求只推进到下一次模型/工具调用；每次调用成功即落检查点。进程退出或
请求中断后，重放已记录的结果、从第一个未完成调用继续，不重复执行已完成步骤。
"""

from __future__ import annotations

import hashlib
import json
from datetime import datetime, timedelta, timezone
from typing import Any, Callable
from urllib.parse import urlsplit
from uuid import uuid4

from sqlalchemy import select, text, update

from payout_match.adapters.db import Record, SessionLocal
from payout_match.app import review as review_mod
from payout_match.ports.model_client import ModelError

TASK_KIND = "payout-task"
MAX_MODEL_CALLS = 8
TASK_TTL = timedelta(minutes=15)
MODEL_METHODS = {"plan_trace", "judge_trace", "explain_trace", "generate_memo"}


class TaskCancelled(Exception):
    pass


class TaskBudget(Exception):
    pass


class TaskConflict(Exception):
    def __init__(self, task_id: str):
        super().__init__(f"任务 {task_id} 已被其他请求推进")
        self.task_id = task_id


def now() -> str:
    return datetime.now(timezone.utc).isoformat()


def config_fingerprint(config: dict[str, str]) -> str:
    raw = "|".join(
        [
            config.get("base_url", "").strip(),
            config.get("model", "").strip(),
            hashlib.sha256(config.get("api_key", "").encode("utf-8")).hexdigest(),
        ]
    )
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:16]


def destination_label(config: dict[str, str]) -> str:
    parts = urlsplit(config.get("base_url", ""))
    host = parts.hostname or ""
    if parts.port:
        host = f"{host}:{parts.port}"
    return f"{parts.scheme}://{host}{parts.path.rstrip('/')}" if host else "未配置"


def new_task(run: dict[str, Any], config: dict[str, str], key: str, source_version: str = "") -> dict[str, Any]:
    key = key.strip() or uuid4().hex
    created = now()
    return {
        "task_id": "T-" + hashlib.sha256(key.encode("utf-8")).hexdigest()[:10].upper(),
        "run_id": run["id"],
        "source_version": source_version or str(run.get("created_at") or ""),
        "status": "running",
        "journal": [],
        "model_calls": 0,
        "version": 0,
        "last_error": "",
        "created_at": created,
        "updated_at": created,
        "deadline_at": (datetime.now(timezone.utc) + TASK_TTL).isoformat(),
        "config_fingerprint": config_fingerprint(config),
        "destination": destination_label(config),
        "model_label": config["model"],
        "idempotency_key": key,
        "review_id": "",
    }


def create_task(state: dict[str, Any]) -> tuple[dict[str, Any], bool]:
    with SessionLocal.begin() as db:
        row = db.get(Record, state["task_id"])
        if row is not None and row.kind == TASK_KIND:
            return dict(row.result or {}), False
        db.add(
            Record(
                id=state["task_id"],
                kind=TASK_KIND,
                status=state["status"],
                fields={"run_id": state["run_id"], "idempotency_key": state["idempotency_key"]},
                result=state,
                created_at=datetime.now(timezone.utc),
                updated_at=datetime.now(timezone.utc),
            )
        )
    return state, True


def get_task(task_id: str) -> dict[str, Any] | None:
    with SessionLocal() as db:
        row = db.get(Record, task_id)
        if row is None or row.kind != TASK_KIND:
            return None
        return dict(row.result or {})


def save_task(state: dict[str, Any], expected: int) -> None:
    payload = dict(state)
    execution_owner = str(payload.pop("_execution_owner", "") or "")
    with SessionLocal.begin() as db:
        latest = db.execute(
            select(Record.result).where(Record.id == state["task_id"], Record.kind == TASK_KIND)
        ).scalar_one_or_none()
        if latest is not None:
            lease_until = str(latest.get("lease_until") or "")
            lease_owner = str(latest.get("lease_owner") or "")
            if (
                payload.get("status") == "running"
                and str(latest.get("status") or "") == "running"
                and lease_until > now()
                and lease_owner
                and lease_owner != execution_owner
            ):
                raise TaskConflict(state["task_id"])
        if payload.get("status") != "running":
            payload.pop("lease_owner", None)
            payload.pop("lease_until", None)
        changed = db.execute(
            update(Record)
            .where(
                Record.id == state["task_id"],
                Record.kind == TASK_KIND,
                Record.result["version"].as_integer() == expected,
            )
            .values(result=payload, status=payload["status"], updated_at=datetime.now(timezone.utc))
        )
        if changed.rowcount != 1:  # type: ignore[attr-defined]
            raise TaskConflict(state["task_id"])



def resume_task(state: dict[str, Any]) -> dict[str, Any]:
    """把 paused/failed 任务原子地改回 running，保留检查点和版本。"""
    if state.get("status") not in ("paused", "failed"):
        return state
    expected = int(state["version"])
    resumed = dict(state)
    resumed["status"] = "running"
    resumed["last_error"] = ""
    resumed["version"] = expected + 1
    resumed["deadline_at"] = (datetime.now(timezone.utc) + TASK_TTL).isoformat()
    # paused 时数据库已清租约，但内存快照可能还带着旧 owner；恢复必须显式清掉。
    resumed.pop("lease_owner", None)
    resumed.pop("lease_until", None)
    save_task(resumed, expected)
    return resumed


def cancel_task(state: dict[str, Any], expected: int) -> dict[str, Any]:
    state = dict(state)
    state["status"] = "cancelled"
    state["last_error"] = "已取消；不会再有模型调用"
    state["version"] = expected + 1
    state["updated_at"] = now()
    save_task(state, expected)
    return state


def claim_attempt(
    state: dict[str, Any], checkpoint: Callable[[dict[str, Any], int], None], owner: str = ""
) -> None:
    """在发起模型调用前占住这一次执行权和 attempt。

    读取数据库中的最新任务，而不是只看当前进程里的 state：另一请求取消、另一
    worker 已推进或租约已过期，都不能再发起新的供应商调用。
    """
    latest = get_task(state["task_id"])
    if latest is None or latest.get("status") != "running":
        raise TaskCancelled
    if int(latest.get("version", 0)) != int(state.get("version", 0)):
        raise TaskConflict(state["task_id"])
    deadline = datetime.fromisoformat(str(latest["deadline_at"]))
    if deadline <= datetime.now(timezone.utc):
        raise TaskBudget("任务超过绝对截止时间；不再发起新的模型调用")
    attempts = max(
        int(latest.get("attempts", 0)),
        int(latest.get("model_calls", 0)),
        int(state.get("attempts", 0)),
        int(state.get("model_calls", 0)),
    )
    if attempts >= MAX_MODEL_CALLS:
        raise TaskBudget("模型调用尝试已达上限 8 次")
    old = int(state["version"])
    execution_owner = str(owner or state.get("_execution_owner") or "")
    current_owner = str(latest.get("lease_owner") or "")
    active = str(latest.get("lease_until") or "") > now()
    if active and current_owner and current_owner != execution_owner:
        raise TaskConflict(state["task_id"])
    owner = current_owner if active else execution_owner or uuid4().hex
    lease_until = (datetime.now(timezone.utc) + timedelta(minutes=2)).isoformat()
    candidate = dict(state)
    candidate["attempts"] = attempts + 1
    candidate["version"] = old + 1
    candidate["lease_owner"] = owner
    candidate["lease_until"] = lease_until
    # 租约 CAS：只有旧版本仍未到期（或已过期）时才允许抢占，避免两个进程先后
    # 读到同一版本后都发出模型请求。checkpoint 参数仅为兼容旧调用签名。
    del checkpoint
    persisted = dict(candidate)
    persisted.pop("_execution_owner", None)
    with SessionLocal.begin() as db:
        claimed = db.execute(
            update(Record)
            .where(
                Record.id == state["task_id"],
                Record.kind == TASK_KIND,
                text(
                    "json_extract(result, '$.version') = :old AND "
                    "(coalesce(json_extract(result, '$.lease_until'), '') <= :now "
                    "OR json_extract(result, '$.lease_owner') = :owner)"
                ).bindparams(old=old, now=now(), owner=owner),
            )
            .values(result=persisted, status=candidate["status"])
        )
        if claimed.rowcount != 1:  # type: ignore[attr-defined]
            raise TaskConflict(state["task_id"])
    state.update(candidate)



def _replay(
    state: dict[str, Any],
    kind: str,
    call: Callable[[], Any],
    save: Callable[[], None],
    model: bool = False,
    claim: Callable[[], None] | None = None,
    meta: dict[str, Any] | None = None,
) -> Any:
    if state["status"] != "running":
        raise TaskCancelled
    index = int(state.get("cursor", 0))
    if index < len(state["journal"]):
        entry = state["journal"][index]
        if entry["kind"] != kind:
            raise RuntimeError(f"检查点顺序不一致：期望 {kind}，实际 {entry['kind']}")
        if meta is not None and entry.get("meta") is not None and entry["meta"] != meta:
            raise RuntimeError(f"检查点参数不一致：{kind}")
        state["cursor"] = index + 1
        return entry["result"]
    if model:
        if claim is None:
            raise RuntimeError("模型调用缺少执行权申请")
        claim()
    result = call()
    if model:
        state["model_calls"] = int(state["model_calls"]) + 1
    entry = {"kind": kind, "result": result}
    if meta is not None:
        entry["meta"] = meta
    state["journal"].append(entry)
    state["cursor"] = index + 1
    state["updated_at"] = now()
    save()
    return result


class _ReplayClient:
    def __init__(self, inner: Any, state: dict[str, Any], save: Callable[[], None], claim: Callable[[], None]) -> None:
        self._inner = inner
        self._state = state
        self._save = save
        self._claim = claim

    def __getattr__(self, name: str) -> Any:
        attr = getattr(self._inner, name)
        if name in MODEL_METHODS:
            return lambda *a, **k: _replay(
                self._state,
                "model:" + name,
                lambda: attr(*a, **k),
                self._save,
                model=True,
                claim=self._claim,
            )
        return attr


def _run(
    state: dict[str, Any], run: dict[str, Any], client: Any, save: Callable[[], None], claim: Callable[[], None]
) -> dict[str, Any]:
    def tool(name: str, args: dict[str, Any], context: dict[str, Any]) -> Any:
        return _replay(
            state,
            "tool:" + name,
            lambda: review_mod.execute_tool(name, args, context),
            save,
            meta={
                "tool": name,
                "args": json.dumps(args, sort_keys=True, ensure_ascii=False, default=str),
                "source_revision": int(state.get("source_revision", 1)),
            },
        )

    return review_mod.run_review(
        run, _ReplayClient(client, state, save, claim), model_label=state["model_label"], tool_executor=tool
    )


def drive(
    state: dict[str, Any],
    run: dict[str, Any],
    client: Any,
    config: dict[str, str],
    checkpoint: Callable[[dict[str, Any], int], None],
    source_version: str = "",
) -> dict[str, Any]:
    """把任务推到完成/暂停；返回最新状态。"""
    if state["status"] != "running":
        return state
    if source_version and state.get("source_version") and source_version != state["source_version"]:
        state["status"] = "stale"
        state["last_error"] = "源批次在任务开始后发生变化；请重新发起复核"
        return state
    if config_fingerprint(config) != state["config_fingerprint"]:
        state["status"] = "config_changed"
        state["last_error"] = "模型目的地或模型名在任务开始后发生变化；请重新确认"
        return state
    deadline = datetime.fromisoformat(str(state["deadline_at"]))
    if deadline <= datetime.now(timezone.utc):
        state["status"] = "paused"
        state["last_error"] = "任务超过 15 分钟预算；可恢复后继续"
        return state
    state["cursor"] = 0
    execution_owner = uuid4().hex
    state["_execution_owner"] = execution_owner

    def save() -> None:
        old = int(state["version"])
        state["version"] = old + 1
        checkpoint(state, old)

    def claim() -> None:
        claim_attempt(state, checkpoint, owner=execution_owner)

    try:
        result = _run(state, run, client, save, claim)
    except TaskCancelled:
        state["status"] = "cancelled"
        state["last_error"] = "已取消；不会再有模型调用"
    except TaskBudget as exc:
        state["status"] = "paused"
        state["last_error"] = str(exc)
    except ModelError as exc:
        state["status"] = "paused"
        state["last_error"] = exc.message
    except review_mod.ReviewError as exc:
        state["status"] = "paused"
        state["last_error"] = str(exc)
    except Exception as exc:  # 未预期异常也要留检查点
        state["status"] = "paused"
        state["last_error"] = f"未预期错误：{type(exc).__name__}: {exc}"
    else:
        state["result"] = result
        state["status"] = "done"
    return state

__all__ = [
    "MAX_MODEL_CALLS",
    "TASK_KIND",
    "TaskBudget",
    "TaskCancelled",
    "TaskConflict",
    "cancel_task",
    "config_fingerprint",
    "create_task",
    "destination_label",
    "drive",
    "get_task",
    "new_task",
    "save_task",
]
