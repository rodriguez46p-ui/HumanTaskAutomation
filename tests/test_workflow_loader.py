import textwrap
from pathlib import Path

import pytest

from automation_agent.planner import WorkflowLoader


def _write(path: Path, body: str) -> Path:
    path.write_text(textwrap.dedent(body), encoding="utf-8")
    return path


def test_loads_minimal_workflow(tmp_path: Path):
    yaml = pytest.importorskip("yaml")  # noqa: F841 - skip if PyYAML missing
    path = _write(tmp_path / "wf.yaml", """
        title: Minimal
        steps:
          - name: greet
            action: type
            params:
              text: hello
    """)
    plan = WorkflowLoader().load(path)
    assert plan.title == "Minimal"
    assert len(plan.steps) == 1
    assert plan.steps[0].name == "greet"
    assert plan.steps[0].action == "type"
    assert plan.steps[0].params == {"text": "hello"}


def test_loads_full_workflow_with_risks_and_notes(tmp_path: Path):
    pytest.importorskip("yaml")
    path = _write(tmp_path / "wf.yaml", """
        title: Calculator
        description: Compute 1+1
        require_backend: pywinauto
        notes:
          - "Uses UI Automation IDs"
        steps:
          - name: open
            action: open_app
            risk: moderate
            params:
              name: calc.exe
          - name: hit_equals
            action: find_and_click
            target: "title=Calculator,auto_id=equalButton"
            retries: 3
    """)
    plan = WorkflowLoader().load(path)
    assert plan.require_backend == "pywinauto"
    assert plan.notes == ["Uses UI Automation IDs"]
    assert plan.steps[0].risk == "moderate"
    assert plan.steps[1].retries == 3
    assert plan.steps[1].target == "title=Calculator,auto_id=equalButton"


def test_rejects_non_list_steps(tmp_path: Path):
    pytest.importorskip("yaml")
    path = _write(tmp_path / "wf.yaml", """
        title: Bad
        steps: not-a-list
    """)
    with pytest.raises(ValueError):
        WorkflowLoader().load(path)
