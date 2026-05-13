"""Plan executor.

Owns the orchestration loop:

  1. Preflight: backend capability check, risk gate, optional confirmation.
  2. Snapshot before (if enabled).
  3. Dispatch the action via the backend.
  4. Run the verify clause, if any.
  5. On failure, run recovery (bounded retries with exponential backoff and a
     screen-signature check to detect "the screen hasn't changed at all"
     loops); then re-dispatch.
  6. Snapshot after.
  7. Log everything as audit entries.

The executor never touches a backend primitive directly outside this module -
that gives a single throat to choke for logging, retries, and safety.
"""

from __future__ import annotations

import logging
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from .audit import AuditLog
from .backends.base import Backend, BackendError, Capability, MouseButton
from .perception import (
    collect_environment_metadata,
    get_screen_signature,
    save_screenshot,
    verify_text_visible,
)
from .planner import Plan, Risk, Step
from .safety import SafetyEvaluator, SafetyPolicy

_logger = logging.getLogger(__name__)


@dataclass
class ExecutorOptions:
    snapshot_before: bool = False
    snapshot_after: bool = True
    snapshot_dir: Path = Path("screenshots")
    audit_dir: Path = Path("logs")
    audit_basename: str = "run"
    default_retry_delay_s: float = 0.4
    max_retry_delay_s: float = 4.0
    stall_detection: bool = True

    def audit_path(self, run_id: str) -> Path:
        return self.audit_dir / f"{self.audit_basename}_{run_id}.jsonl"


@dataclass
class StepResult:
    step: Step
    status: str            # "ok" | "failed" | "skipped"
    attempts: int
    elapsed_ms: int
    screenshot_before: str | None = None
    screenshot_after: str | None = None
    error: str | None = None
    output: Any = None


@dataclass
class RunResult:
    plan: Plan
    backend_name: str
    safety: dict[str, Any]
    environment: dict[str, Any]
    audit_path: str
    steps: list[StepResult] = field(default_factory=list)
    succeeded: bool = False
    started_at: str = ""
    finished_at: str = ""

    def summary(self) -> dict[str, Any]:
        return {
            "title": self.plan.title,
            "backend": self.backend_name,
            "succeeded": self.succeeded,
            "step_count": len(self.steps),
            "ok": sum(1 for s in self.steps if s.status == "ok"),
            "failed": sum(1 for s in self.steps if s.status == "failed"),
            "skipped": sum(1 for s in self.steps if s.status == "skipped"),
            "started_at": self.started_at,
            "finished_at": self.finished_at,
            "audit_path": self.audit_path,
        }


class Executor:
    """Run a :class:`Plan` against a :class:`Backend` with audit + safety + retry."""

    def __init__(
        self,
        backend: Backend,
        *,
        safety: SafetyPolicy | None = None,
        options: ExecutorOptions | None = None,
        audit_log: AuditLog | None = None,
    ) -> None:
        self.backend = backend
        self.options = options or ExecutorOptions()
        self.safety = SafetyEvaluator(safety or SafetyPolicy())
        self.audit = audit_log or AuditLog(self.options.audit_path("inline"))

    # --- entry point ----------------------------------------------------

    def run(self, plan: Plan) -> RunResult:
        env = collect_environment_metadata()
        started_at = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
        self.audit.write(
            phase="plan",
            status="info",
            extra={"plan": _plan_to_dict(plan), "environment": env},
        )

        result = RunResult(
            plan=plan,
            backend_name=self.backend.name,
            safety=self.safety.policy.as_dict(),
            environment=env,
            audit_path=str(self.audit.path),
            started_at=started_at,
        )

        self.backend.setup()
        try:
            for i, step in enumerate(plan.steps):
                step_result = self._run_step(i, step)
                result.steps.append(step_result)
                if step_result.status == "failed":
                    self.audit.write(
                        phase="report",
                        status="failed",
                        step_index=i,
                        step_name=step.name,
                        action=step.action,
                        error=step_result.error,
                    )
                    break
            else:
                result.succeeded = True
        finally:
            try:
                self.backend.teardown()
            except Exception as exc:  # noqa: BLE001
                _logger.warning("Backend teardown raised: %s", exc)
            result.finished_at = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
            self.audit.write(
                phase="report",
                status="ok" if result.succeeded else "failed",
                extra=result.summary(),
            )
        return result

    # --- per-step orchestration -----------------------------------------

    def _run_step(self, index: int, step: Step) -> StepResult:
        # ---- preflight: capabilities --------------------------------
        missing = step.required_capabilities() - self.backend.capabilities
        if missing:
            msg = f"Backend '{self.backend.name}' missing capabilities: {sorted(c.value for c in missing)}"
            self.audit.write(
                phase="preflight", status="skipped",
                step_index=index, step_name=step.name, action=step.action, error=msg,
            )
            return StepResult(step=step, status="skipped", attempts=0, elapsed_ms=0, error=msg)

        # ---- preflight: safety --------------------------------------
        allowed, reason = self.safety.evaluate(step)
        if not allowed:
            self.audit.write(
                phase="preflight", status="failed",
                step_index=index, step_name=step.name, action=step.action, error=reason,
            )
            return StepResult(step=step, status="failed", attempts=0, elapsed_ms=0, error=reason)

        if self.safety.policy.dry_run:
            self.audit.write(
                phase="preflight", status="skipped",
                step_index=index, step_name=step.name, action=step.action,
                params=step.params, extra={"reason": "dry_run"},
            )
            return StepResult(step=step, status="skipped", attempts=0, elapsed_ms=0)

        # ---- snapshot before ----------------------------------------
        before = (
            save_screenshot(self.backend, self.options.snapshot_dir, f"step{index:02d}_before")
            if self.options.snapshot_before else None
        )

        # ---- dispatch with bounded retries --------------------------
        attempts = 0
        succeeded = False
        last_error: str | None = None
        last_signature = get_screen_signature(self.backend) if self.options.stall_detection else None
        output: Any = None
        start = time.perf_counter()

        while attempts < max(1, step.retries):
            attempts += 1
            try:
                output = self._dispatch(step)
                if step.verify:
                    self._verify(step)
                self.audit.write(
                    phase="act", status="ok",
                    step_index=index, step_name=step.name, action=step.action,
                    params=step.params, elapsed_ms=int((time.perf_counter() - start) * 1000),
                )
                succeeded = True
                last_error = None  # clear any prior-attempt error on success
                break
            except Exception as exc:  # noqa: BLE001
                last_error = f"{type(exc).__name__}: {exc}"
                self.audit.write(
                    phase="act", status="retry" if attempts < step.retries else "failed",
                    step_index=index, step_name=step.name, action=step.action,
                    params=step.params, error=last_error,
                    elapsed_ms=int((time.perf_counter() - start) * 1000),
                )
                if attempts >= step.retries:
                    break
                # Recovery: small backoff, plus a screen-signature check.
                self._recover(index, step, attempts, last_signature)
                last_signature = get_screen_signature(self.backend) if self.options.stall_detection else None

        elapsed_ms = int((time.perf_counter() - start) * 1000)
        after = (
            save_screenshot(self.backend, self.options.snapshot_dir, f"step{index:02d}_after")
            if self.options.snapshot_after else None
        )

        status = "ok" if succeeded else "failed"
        return StepResult(
            step=step,
            status=status,
            attempts=attempts,
            elapsed_ms=elapsed_ms,
            screenshot_before=before,
            screenshot_after=after,
            error=last_error if status == "failed" else None,
            output=output,
        )

    # --- recovery -------------------------------------------------------

    def _recover(self, index: int, step: Step, attempt: int, prior_signature: str | None) -> None:
        delay = min(self.options.max_retry_delay_s, self.options.default_retry_delay_s * (2 ** (attempt - 1)))
        time.sleep(delay)
        # Stall check: if the screen hasn't changed at all between attempts,
        # there's no point retrying the same action. We surface that as a
        # distinct audit entry so the operator can see why we bailed out.
        if self.options.stall_detection and prior_signature is not None:
            now_signature = get_screen_signature(self.backend)
            if now_signature == prior_signature:
                self.audit.write(
                    phase="recover", status="info",
                    step_index=index, step_name=step.name, action=step.action,
                    extra={"reason": "screen unchanged between attempts", "delay_s": delay},
                )
                return
        self.audit.write(
            phase="recover", status="info",
            step_index=index, step_name=step.name, action=step.action,
            extra={"delay_s": delay, "attempt": attempt + 1},
        )

    # --- dispatcher -----------------------------------------------------

    def _dispatch(self, step: Step) -> Any:
        action = step.action
        params = step.params

        if action == "comment":
            return params.get("message")

        if action == "sleep":
            time.sleep(float(params.get("seconds", 1.0)))
            return None

        if action == "screenshot":
            path = save_screenshot(self.backend, self.options.snapshot_dir, params.get("caption", "manual"))
            return {"screenshot_path": path}

        if action == "open_app":
            self.backend.open_app(str(params["name"]))
            return None

        if action == "open_url":
            self.backend.open_url(str(params["url"]))
            return None

        if action == "type":
            self.backend.type_text(str(params["text"]))
            return None

        if action == "press":
            self.backend.press_key(str(params["key"]))
            return None

        if action == "hotkey":
            keys = params.get("keys") or params.get("chord")
            if isinstance(keys, str):
                keys = [k.strip() for k in keys.split("+")]
            if not keys:
                raise BackendError("hotkey requires 'keys' (list) or 'chord' (str).")
            self.backend.hotkey(*keys)
            return None

        if action == "scroll":
            self.backend.scroll(int(params.get("dy", 1)), params.get("x"), params.get("y"))
            return None

        if action == "drag":
            self.backend.drag(
                tuple(params["start"]),
                tuple(params["end"]),
                duration_s=float(params.get("duration_s", 0.3)),
            )
            return None

        if action == "click":
            x, y = int(params["x"]), int(params["y"])
            button = MouseButton(str(params.get("button", "left")))
            self.backend.click(x, y, button=button, clicks=int(params.get("clicks", 1)))
            return None

        if action == "find_and_click":
            if step.target is None:
                raise BackendError("find_and_click requires a 'target' selector.")
            element = self.backend.find_element(step.target)
            if element is None:
                raise BackendError(f"Element not found: {step.target!r}")
            cx, cy = element.center
            self.backend.click(cx, cy)
            return {"element": str(element)}

        if action == "verify_text":
            expected = str(params["expected"])
            ok, observed = verify_text_visible(self.backend, expected, case_sensitive=bool(params.get("case_sensitive", False)))
            if not ok:
                raise BackendError(f"Expected text {expected!r} not found on screen. OCR observed: {observed[:200]!r}")
            return {"observed_excerpt": observed[:200]}

        raise BackendError(f"Unknown action: {action!r}")

    def _verify(self, step: Step) -> None:
        verify = step.verify or {}
        if "text" in verify:
            ok, observed = verify_text_visible(
                self.backend, str(verify["text"]),
                case_sensitive=bool(verify.get("case_sensitive", False)),
            )
            if not ok:
                raise BackendError(f"Verify failed: expected text {verify['text']!r}. Got: {observed[:200]!r}")
        # Future: pixel hash, element-exists, file-exists, etc.


def _plan_to_dict(plan: Plan) -> dict[str, Any]:
    return {
        "title": plan.title,
        "description": plan.description,
        "require_backend": plan.require_backend,
        "notes": plan.notes,
        "steps": [
            {
                "name": s.name,
                "action": s.action,
                "params": s.params,
                "target": s.target,
                "verify": s.verify,
                "retries": s.retries,
                "risk": s.risk,
            }
            for s in plan.steps
        ],
    }
