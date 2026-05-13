import json
from pathlib import Path

from automation_agent.audit import AuditLog


def test_audit_log_appends_jsonl(tmp_path: Path):
    log = AuditLog(tmp_path / "run.jsonl")
    log.write(phase="plan", status="info")
    log.write(phase="act", status="ok", step_index=0, step_name="click", action="click", elapsed_ms=42)
    log.write(phase="act", status="failed", step_index=1, error="boom")

    raw = (tmp_path / "run.jsonl").read_text(encoding="utf-8").strip().splitlines()
    assert len(raw) == 3
    parsed = [json.loads(line) for line in raw]
    assert [e["phase"] for e in parsed] == ["plan", "act", "act"]
    assert [e["seq"] for e in parsed] == [1, 2, 3]
    assert parsed[2]["error"] == "boom"


def test_audit_summary_counts_pass_fail(tmp_path: Path):
    log = AuditLog(tmp_path / "run.jsonl")
    log.write(phase="act", status="ok", step_index=0, step_name="a", action="type")
    log.write(phase="act", status="ok", step_index=1, step_name="b", action="press")
    log.write(phase="act", status="failed", step_index=2, step_name="c", action="click", error="x")
    log.write(phase="act", status="retry", step_index=2, step_name="c", action="click", error="x")
    summary = AuditLog.summarize(tmp_path / "run.jsonl")
    assert summary["steps"] == 4
    assert summary["succeeded"] == 2
    assert summary["failed"] == 1
    assert summary["retried"] == 1


def test_iter_entries_handles_missing_file(tmp_path: Path):
    assert list(AuditLog.iter_entries(tmp_path / "does_not_exist.jsonl")) == []
