"""Append-only JSONL audit log.

Every observation, action, retry, and outcome lands here as one JSON object
per line. The log is the source of truth for the final report and for
``automation-agent replay`` - so it is intentionally rich (timestamps,
durations, screenshot pointers, exception types) and intentionally
append-only (no in-place edits, no truncation).
"""

from __future__ import annotations

import json
import threading
import time
import uuid
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Iterator


@dataclass
class AuditEntry:
    run_id: str
    seq: int
    timestamp: str
    phase: str          # "plan" | "preflight" | "act" | "verify" | "recover" | "report"
    status: str         # "ok" | "retry" | "failed" | "skipped" | "info"
    step_index: int | None
    step_name: str | None
    action: str | None
    params: dict[str, Any]
    elapsed_ms: int
    error: str | None
    screenshot_path: str | None
    extra: dict[str, Any] = field(default_factory=dict)


class AuditLog:
    """Thread-safe JSONL appender plus reader/replayer."""

    def __init__(self, path: str | Path, run_id: str | None = None) -> None:
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.run_id = run_id or uuid.uuid4().hex[:12]
        self._seq = 0
        self._lock = threading.Lock()

    # ----- write ---------------------------------------------------------

    def write(
        self,
        *,
        phase: str,
        status: str = "info",
        step_index: int | None = None,
        step_name: str | None = None,
        action: str | None = None,
        params: dict[str, Any] | None = None,
        elapsed_ms: int = 0,
        error: str | None = None,
        screenshot_path: str | None = None,
        extra: dict[str, Any] | None = None,
    ) -> AuditEntry:
        with self._lock:
            self._seq += 1
            entry = AuditEntry(
                run_id=self.run_id,
                seq=self._seq,
                timestamp=time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
                phase=phase,
                status=status,
                step_index=step_index,
                step_name=step_name,
                action=action,
                params=params or {},
                elapsed_ms=elapsed_ms,
                error=error,
                screenshot_path=screenshot_path,
                extra=extra or {},
            )
            # Text mode handles platform newline translation; writing
            # os.linesep here would double-translate on Windows ("\r\r\n").
            with self.path.open("a", encoding="utf-8") as fh:
                fh.write(json.dumps(asdict(entry), default=str) + "\n")
        return entry

    # ----- read ----------------------------------------------------------

    @staticmethod
    def iter_entries(path: str | Path) -> Iterator[AuditEntry]:
        p = Path(path)
        if not p.exists():
            return
        with p.open("r", encoding="utf-8") as fh:
            for line in fh:
                line = line.strip()
                if not line:
                    continue
                data = json.loads(line)
                yield AuditEntry(**data)

    @staticmethod
    def summarize(path: str | Path) -> dict[str, Any]:
        """Compact stats for a finished run - used by the report and the CLI."""
        entries = list(AuditLog.iter_entries(path))
        if not entries:
            return {"entries": 0}

        steps = [e for e in entries if e.phase == "act"]
        failed = [e for e in entries if e.status == "failed"]
        retried = [e for e in entries if e.status == "retry"]
        total_ms = sum(e.elapsed_ms for e in entries)

        return {
            "run_id": entries[0].run_id,
            "entries": len(entries),
            "steps": len(steps),
            "succeeded": sum(1 for e in steps if e.status == "ok"),
            "failed": len(failed),
            "retried": len(retried),
            "elapsed_ms": total_ms,
            "first_timestamp": entries[0].timestamp,
            "last_timestamp": entries[-1].timestamp,
        }
