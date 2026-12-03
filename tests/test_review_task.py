"""复核任务：检查点重放、取消、幂等、并发、预算与反馈分支。"""

from __future__ import annotations

import json
from concurrent.futures import ThreadPoolExecutor

from test_review import FakeReviewModel, _clean_view

from payout_match.app import review as review_mod
from payout_match.app import review_task
from payout_match.app.review import run_review
from payout_match.app.service import batch_view
from payout_match.ports.model_client import ModelError

CONFIG = {"base_url": "https://api.example.com/v1", "model": "fake-model", "api_key": "sk-test"}


class FlakyModel(FakeReviewModel):
    def __init__(self, fail_times: int = 1) -> None:
        super().__init__()
        self.fail_times = fail_times
        self.plan_calls = 0

    def plan_trace(self, context, history):
        self.plan_calls += 1
        if self.plan_calls <= self.fail_times:
            raise ModelError("timeout", "模型请求超时")
        return {"action": "finish", "args": {}, "reason": "当前没有待核对项"}


class CountingModel(FakeReviewModel):
    def __init__(self) -> None:
        super().__init__()
        self.calls = 0

    def plan_trace(self, context, history):
        self.calls += 1
        return super().plan_trace(context, history)

    def judge_trace(self, context, history):
        self.calls += 1
        return super().judge_trace(context, history)

    def explain_trace(self, context, history, judgment):
        self.calls += 1
        return super().explain_trace(context, history, judgment)

    def generate_memo(self, context, history, judgment, explanation):
        self.calls += 1
        return super().generate_memo(context, history, judgment, explanation)


def _save(state: dict, expected: int) -> None:
    review_task.save_task(state, expected)


def _drive(state: dict, run: dict, client, source_version: str = "1") -> dict:
    state = review_task.drive(state, run, client, CONFIG, _save, source_version=source_version)
    expected = int(state["version"])
    state["version"] = expected + 1
    review_task.save_task(state, expected)
    return state


def _task(run: dict, key: str) -> dict:
    batch = run["batch"]
    ref = {"id": batch.id, "created_at": batch.created_at, "revision": batch.revision}
    state = review_task.new_task(ref, CONFIG, key, "1")
    created, _ = review_task.create_task(state)
    return created


def test_failure_resumes_without_replaying_finished_tool(monkeypatch):
    run = _clean_view()
    executed: list[str] = []
    real = review_mod.execute_tool

    def spy(name, args, context):
        executed.append(name)
        return real(name, args, context)

    monkeypatch.setattr(review_mod, "execute_tool", spy)
    model = FlakyModel(fail_times=1)
    state = _task(run, "resume-key")

    state = _drive(state, run, model)
    assert state["status"] == "paused"
    assert "超时" in state["last_error"]
    assert executed == ["batch_context"]
    assert len(state["journal"]) == 1

    state["status"] = "running"
    state["last_error"] = ""
    state = _drive(state, run, model)
    assert state["status"] == "done", state.get("last_error")
    # 首步 batch_context 只真实执行过一次，恢复时走检查点重放。
    assert executed.count("batch_context") == 1
    assert state["result"]["tool_trace"][-1]["tool"] == "finish"


def test_cancel_stops_before_next_call():
    run = _clean_view()
    state = _task(run, "cancel-key")
    state = _drive(state, run, FlakyModel(fail_times=1))
    cancelled = review_task.cancel_task(state, int(state["version"]))
    model = CountingModel()
    after = _drive(cancelled, run, model)
    assert after["status"] == "cancelled"
    assert model.calls == 0


def test_idempotency_key_reuses_task():
    run = _clean_view()
    first = _task(run, "same-key")
    batch = run["batch"]
    ref = {"id": batch.id, "created_at": batch.created_at, "revision": batch.revision}
    again, is_new = review_task.create_task(review_task.new_task(ref, CONFIG, "same-key", "1"))
    assert is_new is False
    assert again["task_id"] == first["task_id"]


def test_concurrent_checkpoint_single_writer():
    run = _clean_view()
    state = _task(run, "concurrent-key")
    state = review_task.drive(state, run, FlakyModel(fail_times=1), CONFIG, _save, source_version="1")
    expected = int(state["version"])

    def write(mark: str):
        copy = json.loads(json.dumps(state))
        copy["last_error"] = mark
        copy["version"] = expected + 1
        try:
            review_task.save_task(copy, expected)
            return "ok"
        except review_task.TaskConflict:
            return "conflict"

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(write, ["a", "b"]))
    assert sorted(results) == ["conflict", "ok"]


def test_budget_stops_before_model_call():
    run = _clean_view()
    state = _task(run, "budget-key")
    state["model_calls"] = review_task.MAX_MODEL_CALLS
    model = CountingModel()
    state = _drive(state, run, model)
    assert state["status"] == "paused"
    assert "上限" in state["last_error"]
    assert model.calls == 0


def test_source_change_marks_task_stale():
    run = _clean_view()
    state = _task(run, "stale-key")
    seen = _drive(state, run, FakeReviewModel(), source_version="2")
    assert seen["status"] == "stale"
    assert "源批次" in seen["last_error"]


class ObservationPlanner(FakeReviewModel):
    """同一决策器：根据上一步工具结果决定继续查未平项还是收尾。"""

    def plan_trace(self, context, history):
        last = history[-1]
        if last["tool"] == "batch_context" and last["result"]["counts"]["open_count"] > 0:
            return {"action": "unresolved_items", "args": {}}
        return {"action": "finish", "args": {}, "reason": "当前没有待核对项"}


def test_same_planner_changes_action_when_observation_changes():
    dirty = batch_view("b-261125-a")
    clean = _clean_view()
    assert dirty is not None
    assert run_review(dirty, ObservationPlanner())["tool_trace"][1]["tool"] == "unresolved_items"
    clean_trace = run_review(clean, ObservationPlanner())["tool_trace"]
    assert [step["tool"] for step in clean_trace] == ["batch_context", "finish"]
