"""Task planning.

Two planners ship in this package:

  * :class:`RuleBasedPlanner` - offline, deterministic, no API keys. Recognizes
    a few canonical NL patterns ("open X", "search for Y in <browser>", "type
    Z into N", etc.) and emits a :class:`Plan`. Useful as a baseline and for
    tests.
  * :class:`AnthropicPlanner` - calls the Claude API to translate arbitrary
    natural language into the same :class:`Plan` schema. Lazily imported so the
    rest of the framework runs without ``anthropic`` installed.

A :class:`WorkflowLoader` reads YAML files in the same schema so users can
skip natural language entirely and supply a structured plan when they want
deterministic behavior.
"""

from __future__ import annotations

import os
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from .backends.base import Capability


# ---------------------------------------------------------------------------
# Schema
# ---------------------------------------------------------------------------


class Risk:
    SAFE = "safe"          # observation, harmless input (typing into Notepad)
    MODERATE = "moderate"  # opens new windows, modifies files in scratch dirs
    HIGH = "high"          # writes outside scratch, sends network requests, etc.


@dataclass
class Step:
    """One atomic action the executor will run.

    ``action`` is one of:
      open_app, open_url, click, type, hotkey, press, scroll, drag, screenshot,
      wait, verify_text, verify_pixel, find_and_click, sleep, comment.

    ``target`` is a backend-specific selector or NL hint ("the Search button").
    ``verify`` is an optional post-action assertion clause.
    """

    name: str
    action: str
    params: dict[str, Any] = field(default_factory=dict)
    target: str | None = None
    verify: dict[str, Any] | None = None
    retries: int = 1
    risk: str = Risk.SAFE

    def required_capabilities(self) -> set[Capability]:
        # OCR-backed verification advertises only SCREENSHOT here. The
        # verify_text_visible helper handles a missing pytesseract install
        # gracefully and surfaces a clear error to the audit log - much more
        # useful than silently skipping the step.
        mapping = {
            "click": {Capability.MOUSE},
            "drag": {Capability.MOUSE},
            "scroll": {Capability.MOUSE},
            "move_mouse": {Capability.MOUSE},
            "type": {Capability.KEYBOARD},
            "press": {Capability.KEYBOARD},
            "hotkey": {Capability.KEYBOARD},
            "screenshot": {Capability.SCREENSHOT},
            "verify_pixel": {Capability.SCREENSHOT},
            "verify_text": {Capability.SCREENSHOT},
            "find_and_click": {Capability.UI_TREE, Capability.MOUSE},
            "open_app": {Capability.OPEN_APP},
            "open_url": {Capability.OPEN_URL},
        }
        return mapping.get(self.action, set())


@dataclass
class Plan:
    """A planned sequence of steps plus context for the executor."""

    title: str
    description: str = ""
    steps: list[Step] = field(default_factory=list)
    require_backend: str | None = None
    notes: list[str] = field(default_factory=list)

    def max_risk(self) -> str:
        order = {Risk.SAFE: 0, Risk.MODERATE: 1, Risk.HIGH: 2}
        if not self.steps:
            return Risk.SAFE
        return max(self.steps, key=lambda s: order.get(s.risk, 0)).risk


# ---------------------------------------------------------------------------
# Planner interface + planners
# ---------------------------------------------------------------------------


class Planner:
    name = "abstract"

    def plan(self, instruction: str) -> Plan:  # pragma: no cover - abstract
        raise NotImplementedError


class RuleBasedPlanner(Planner):
    """Pattern-matching planner. Predictable, offline, useful for tests and
    sanity-checking common cases. Anything it does not recognize comes back as
    a single ``comment`` step pointing the user at a richer planner.
    """

    name = "rule_based"

    # Matches "open <target>" where target is a URL, file path, or app name.
    # Char class explicitly allows ':' '/' '\' so URLs and Windows paths work.
    _OPEN_PAT = re.compile(r"^(?:please\s+)?open\s+(?P<target>[\w .+:/\\-]+?)\s*$", re.I)
    _SEARCH_PAT = re.compile(
        r"^search(?:\s+the\s+web)?\s+for\s+(?P<query>.+?)(?:\s+in\s+(?P<browser>chrome|firefox|edge))?\s*$",
        re.I,
    )
    _TYPE_PAT = re.compile(r"^type\s+(?P<text>.+?)\s*$", re.I)
    _CALC_PAT = re.compile(r"^(?:open\s+)?(?:the\s+)?calculator(?:[,.]?\s+(?:and\s+)?compute|\s+for)?\s+(?P<expr>[\d +\-*/().]+)\s*$", re.I)

    def plan(self, instruction: str) -> Plan:
        instruction = instruction.strip()

        m = self._CALC_PAT.search(instruction)
        if m:
            return self._plan_calculator(m.group("expr"))

        m = self._SEARCH_PAT.match(instruction)
        if m:
            return self._plan_search(m.group("query"), m.group("browser") or "chrome")

        m = self._OPEN_PAT.match(instruction)
        if m:
            return self._plan_open(m.group("target"))

        m = self._TYPE_PAT.match(instruction)
        if m:
            return self._plan_type(m.group("text"))

        return Plan(
            title="Unrecognized instruction",
            description=instruction,
            steps=[
                Step(
                    name="explain",
                    action="comment",
                    params={
                        "message": (
                            "RuleBasedPlanner did not recognize this instruction. "
                            "Use --planner anthropic for arbitrary NL, or pass a "
                            "structured workflow via run-workflow."
                        )
                    },
                )
            ],
            notes=[
                "RuleBasedPlanner recognizes a small set of canonical patterns. "
                "See README for the supported grammar."
            ],
        )

    # ---- canonical patterns ---------------------------------------------

    def _plan_calculator(self, expression: str) -> Plan:
        steps: list[Step] = [
            Step("open_calc", "open_app", {"name": "calc.exe"}, risk=Risk.MODERATE),
            Step("wait_for_calc", "sleep", {"seconds": 1.0}),
        ]
        for ch in expression:
            if ch.isspace():
                continue
            key = {
                "+": "add",
                "-": "subtract",
                "*": "multiply",
                "/": "divide",
                "(": "openParenthesis",
                ")": "closeParenthesis",
            }.get(ch)
            if key is not None:
                steps.append(Step(f"press_{ch}", "find_and_click", target=f"title=Calculator,auto_id={key}Button"))
            elif ch.isdigit():
                steps.append(Step(f"press_{ch}", "find_and_click", target=f"title=Calculator,auto_id=num{ch}Button"))
            elif ch == ".":
                steps.append(Step("press_dot", "find_and_click", target="title=Calculator,auto_id=decimalSeparatorButton"))
            else:
                steps.append(Step(f"unknown_{ch}", "comment", {"message": f"Skipping unsupported char: {ch!r}"}))
        steps.append(Step("press_equals", "find_and_click", target="title=Calculator,auto_id=equalButton"))
        steps.append(Step("snapshot_result", "screenshot", {"caption": "Final calculator state"}))
        return Plan(
            title=f"Compute {expression} in Calculator",
            description=f"Open Windows Calculator and evaluate {expression}.",
            steps=steps,
            require_backend="pywinauto",
            notes=["Targets the modern Windows Calculator UWP automation IDs."],
        )

    def _plan_search(self, query: str, browser: str) -> Plan:
        return Plan(
            title=f"Web search: {query}",
            description=f"Open {browser} and search for {query!r}.",
            steps=[
                Step("launch", "open_url", {"url": "https://duckduckgo.com/"}, risk=Risk.MODERATE),
                Step("focus_search", "find_and_click", target="css=input[name='q']"),
                Step("enter_query", "type", {"text": query}),
                Step("submit", "press", {"key": "Enter"}),
                Step("await_results", "sleep", {"seconds": 1.5}),
                Step("snapshot", "screenshot", {"caption": "Search results"}),
            ],
            require_backend="playwright",
            notes=["Uses DuckDuckGo to avoid login walls."],
        )

    def _plan_open(self, target: str) -> Plan:
        target = target.strip()
        is_url = target.startswith(("http://", "https://"))
        action = "open_url" if is_url else "open_app"
        return Plan(
            title=f"Open {target}",
            steps=[Step(f"open_{target}", action, {"url" if is_url else "name": target}, risk=Risk.MODERATE)],
        )

    def _plan_type(self, text: str) -> Plan:
        return Plan(title=f"Type text", steps=[Step("type", "type", {"text": text})])


class AnthropicPlanner(Planner):
    """LLM-backed planner. Translates NL to the same :class:`Plan` schema.

    Requires ``anthropic`` installed and ``ANTHROPIC_API_KEY`` set. Falls back
    cleanly to a stub plan if either is missing so the framework still runs.
    """

    name = "anthropic"

    SYSTEM_PROMPT = (
        "You convert a user's instruction into a JSON plan for a desktop "
        "automation agent. Return ONLY JSON matching the schema:\n"
        '{"title": str, "description": str, "require_backend": str|null, '
        '"steps": [{"name": str, "action": str, "params": dict, '
        '"target": str|null, "verify": dict|null, "retries": int, "risk": '
        '"safe"|"moderate"|"high"}]}\n'
        "Valid actions: open_app, open_url, click, type, hotkey, press, "
        "scroll, drag, screenshot, find_and_click, sleep, verify_text, "
        "verify_pixel, comment. Use the smallest plan that works. Mark any "
        "step that modifies files, sends external requests, or changes "
        "system state as risk='moderate' or 'high'. Prefer find_and_click "
        "with a selector over raw click(x,y)."
    )

    def __init__(self, model: str = "claude-opus-4-7") -> None:
        self._model = model

    @classmethod
    def is_available(cls) -> bool:
        try:
            import anthropic  # noqa: F401
        except Exception:
            return False
        return bool(os.environ.get("ANTHROPIC_API_KEY"))

    def plan(self, instruction: str) -> Plan:
        if not self.is_available():
            return Plan(
                title="LLM planner unavailable",
                steps=[
                    Step(
                        "explain",
                        "comment",
                        {
                            "message": (
                                "AnthropicPlanner needs `pip install anthropic` and "
                                "ANTHROPIC_API_KEY set. Falling back to comment-only plan."
                            )
                        },
                    )
                ],
                notes=["Set ANTHROPIC_API_KEY to enable LLM planning."],
            )

        import json

        import anthropic

        client = anthropic.Anthropic()
        response = client.messages.create(
            model=self._model,
            max_tokens=2048,
            system=self.SYSTEM_PROMPT,
            messages=[{"role": "user", "content": instruction}],
        )
        text = "".join(getattr(block, "text", "") for block in response.content)
        try:
            payload = json.loads(text)
        except json.JSONDecodeError as exc:
            raise RuntimeError(f"LLM did not return valid JSON: {exc}\n---\n{text}") from exc
        return _plan_from_dict(payload)


# ---------------------------------------------------------------------------
# YAML workflow loader (shares the Plan schema)
# ---------------------------------------------------------------------------


class WorkflowLoader:
    """Load a Plan from a YAML file matching the schema in ``examples/``."""

    def load(self, path: str | Path) -> Plan:
        try:
            import yaml  # type: ignore
        except ImportError as exc:
            raise RuntimeError(
                "PyYAML is required to load workflows. Install with `pip install pyyaml`."
            ) from exc
        text = Path(path).read_text(encoding="utf-8")
        data = yaml.safe_load(text)
        if not isinstance(data, dict):
            raise ValueError(f"Workflow {path}: top level must be a mapping.")
        return _plan_from_dict(data)


def _plan_from_dict(data: dict[str, Any]) -> Plan:
    steps_raw = data.get("steps", [])
    if not isinstance(steps_raw, list):
        raise ValueError("'steps' must be a list.")
    steps = [
        Step(
            name=str(s.get("name") or f"step_{i}"),
            action=str(s["action"]),
            params=dict(s.get("params") or {}),
            target=s.get("target"),
            verify=s.get("verify"),
            retries=int(s.get("retries", 1)),
            risk=str(s.get("risk", Risk.SAFE)),
        )
        for i, s in enumerate(steps_raw)
    ]
    return Plan(
        title=str(data.get("title", "Untitled plan")),
        description=str(data.get("description", "")),
        steps=steps,
        require_backend=data.get("require_backend"),
        notes=list(data.get("notes", []) or []),
    )
