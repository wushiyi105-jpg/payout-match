"""D2：执行者 owner 不继承数据库快照，租约互斥与边界。"""

from __future__ import annotations

import threading

import pytest

from payout_match.adapters.db import Base, Record, SessionLocal, engine
from payout_match.app import review_task

CONFIG = {"base_url": "https://api.example.com/v1", "model": "fake-model", "api_key": "sk-test"}

Base.metadata.create_all(engine)


def _checkpoint(_state, _version):
    return None


def _task(key: str) -> dict:
    run = {"id": "R-D2-OWNER", "created_at": review_task.now()}
    state = review_task.new_task(run, CONFIG, key, review_task.now())
    created, _ = review_task.create_task(state)
    return created


def test_active_claim_blocks_fresh_worker_and_holds_zero_model_request():
    state = _task("d2-active")
    ready = threading.Event()
    release = threading.Event()

    def worker_a():
        try:
            review_task.claim_attempt(state, _checkpoint, owner="worker-a")
            ready.set()
            release.wait(5)
        finally:
            ready.set()

    thread = threading.Thread(target=worker_a)
    thread.start()
    assert ready.wait(5)
    fresh = review_task.get_task(state["task_id"])
    assert fresh is not None and fresh["lease_owner"] == "worker-a"
    calls = int(fresh.get("attempts", fresh.get("model_calls", 0)))
    with pytest.raises(review_task.TaskConflict):
        review_task.claim_attempt(fresh, _checkpoint, owner="worker-b")
    after = review_task.get_task(state["task_id"])
    assert int(after.get("attempts", after.get("model_calls", 0))) == calls
    release.set()
    thread.join(5)


def test_expired_lease_takeover_and_old_owner_write_rejected():
    state = _task("d2-expired")
    review_task.claim_attempt(state, _checkpoint, owner="worker-a")
    with SessionLocal.begin() as db:
        row = db.get(Record, state["task_id"])
        assert row is not None
        stale = dict(row.result or {})
        stale["lease_until"] = "2000-01-01T00:00:00+00:00"
        row.result = stale
    fresh = review_task.get_task(state["task_id"])
    taken = fresh
    review_task.claim_attempt(taken, _checkpoint, owner="worker-b")
    assert taken["lease_owner"] == "worker-b"
    assert int(taken.get("attempts", 0)) == 2
    writeback = dict(taken)
    writeback["_execution_owner"] = "worker-a"
    with pytest.raises(review_task.TaskConflict):
        review_task.save_task(writeback, int(taken["version"]))


def test_failed_model_releases_lease_and_cancel_blocks_claim():
    state = _task("d2-failed")
    claimed = state
    review_task.claim_attempt(claimed, _checkpoint, owner="worker-a")
    paused = dict(claimed)
    paused["status"] = "paused"
    paused["last_error"] = "模型请求超时"
    paused["version"] = int(claimed["version"]) + 1
    review_task.save_task(paused, int(claimed["version"]))
    latest = review_task.get_task(state["task_id"])
    assert latest is not None and latest["status"] == "paused"
    assert not latest.get("lease_owner") and not latest.get("lease_until")
    with pytest.raises(review_task.TaskCancelled):
        review_task.claim_attempt(dict(latest), _checkpoint, owner="worker-b")
    cancelled = review_task.cancel_task(dict(latest), int(latest["version"]))
    with pytest.raises(review_task.TaskCancelled):
        review_task.claim_attempt(dict(cancelled), _checkpoint, owner="worker-b")


def test_attempts_are_counted_before_model_and_budget_stops_call():
    state = _task("d2-budget")
    for index in range(review_task.MAX_MODEL_CALLS):
        review_task.claim_attempt(state, _checkpoint, owner="worker-a")
        assert int(state.get("attempts", index + 1)) == index + 1
    with pytest.raises(review_task.TaskBudget):
        review_task.claim_attempt(state, _checkpoint, owner="worker-a")
