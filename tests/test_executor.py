"""End-to-end executor tests using the mock backend.

These are the most important tests in the suite - they exercise the planner,
the registry, the executor's orchestration loop, the audit log, and the
safety evaluator together, end-to-end, without ever touching a real desktop.
"""

from pathlib import Path

from automation_agent.audit import AuditLog
from automation_agent.backends.base import BackendError
from automation_agent.backends.mock import MockBackend
from automation_agent.executor import Executor, ExecutorOptions
from automation_agent.planner import Plan, Step
from automation_agent.safety import SafetyPolicy


def _options(tmp_path: Path) -> ExecutorOptions:
    return ExecutorOptions(
        snapshot_before=False,
        snapshot_after=False,
        snapshot_dir=tmp_path / "shots",
        audit_dir=tmp_path / "logs",
    )


def test_executor_runs_simple_plan_to_completion(tmp_path: Path):
    backend = MockBackend()
    audit = AuditLog(tmp_path / "run.jsonl", run_id="t1")
    plan = Plan(
        title="hello",
        steps=[
            Step("type_hi", "type", {"text": "hi"}),
            Step("press_enter", "press", {"key": "Enter"}),
        ],
    )
    safety = SafetyPolicy(confirm_fn=lambda *_: True)
    result = Executor(backend, safety=safety, options=_options(tmp_path), audit_log=audit).run(plan)

    assert result.succeeded
    assert [s.status for s in result.steps] == ["ok", "ok"]
    # Mock backend records both primitives.
    methods = [c.method for c in backend.calls]
    assert "type_text" in methods
    assert "press_key" in methods


def test_executor_retries_then_succeeds(tmp_path: Path):
    backend = MockBackend()
    backend.queue_failure("click", BackendError("flaky"))
    audit = AuditLog(tmp_path / "run.jsonl", run_id="t2")
    plan = Plan(
        title="retry-then-succeed",
        steps=[Step("click_once", "click", {"x": 10, "y": 20}, retries=2)],
    )
    options = _options(tmp_path)
    options.default_retry_delay_s = 0.0
    options.stall_detection = False
    safety = SafetyPolicy(confirm_fn=lambda *_: True)
    result = Executor(backend, safety=safety, options=options, audit_log=audit).run(plan)

    assert result.succeeded
    assert result.steps[0].attempts == 2
    # Audit log must record the retry transition.
    summary = AuditLog.summarize(tmp_path / "run.jsonl")
    assert summary["retried"] >= 1


def test_executor_dry_run_skips_dispatch(tmp_path: Path):
    backend = MockBackend()
    audit = AuditLog(tmp_path / "run.jsonl", run_id="t3")
    plan = Plan(title="dry", steps=[Step("type", "type", {"text": "x"})])
    safety = SafetyPolicy(dry_run=True, confirm_fn=lambda *_: True)
    result = Executor(backend, safety=safety, options=_options(tmp_path), audit_log=audit).run(plan)

    assert result.succeeded  # no steps failed, all skipped
    assert result.steps[0].status == "skipped"
    assert all(c.method != "type_text" for c in backend.calls)


def test_executor_records_failure_when_action_exhausts_retries(tmp_path: Path):
    backend = MockBackend()
    backend.queue_failure("click", BackendError("permanent1"))
    backend.queue_failure("click", BackendError("permanent2"))
    audit = AuditLog(tmp_path / "run.jsonl", run_id="t4")
    plan = Plan(
        title="exhaust",
        steps=[Step("click", "click", {"x": 1, "y": 2}, retries=2)],
    )
    options = _options(tmp_path)
    options.default_retry_delay_s = 0.0
    options.stall_detection = False
    safety = SafetyPolicy(confirm_fn=lambda *_: True)
    result = Executor(backend, safety=safety, options=options, audit_log=audit).run(plan)

    assert not result.succeeded
    assert result.steps[0].status == "failed"
    assert "permanent2" in (result.steps[0].error or "")
