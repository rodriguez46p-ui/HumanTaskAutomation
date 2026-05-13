"""Command-line entrypoint.

Stdlib argparse so the only runtime dep is PyYAML for workflow/config files.
Subcommands:

  run "natural language instruction"
  run-workflow path/to/workflow.yaml
  inspect-backends
  screenshot
  dry-run "instruction"     (alias for run --dry-run)
  replay logs/run_xxx.jsonl

Each subcommand has its own ``--help``.
"""

from __future__ import annotations

import argparse
import json
import logging
import sys
import time
import uuid
from pathlib import Path

from .audit import AuditLog
from .backends import default_registry
from .backends.base import Capability
from .config import Config, load_config, resolve_path
from .executor import Executor, ExecutorOptions
from .perception import save_screenshot
from .planner import AnthropicPlanner, Plan, RuleBasedPlanner, WorkflowLoader
from .report import write_reports
from .safety import SafetyPolicy
from .version import __version__


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="automation-agent",
        description="Auditable computer-use agent for manual-task automation.",
    )
    parser.add_argument("--version", action="version", version=f"automation-agent {__version__}")
    parser.add_argument("--config", help="Path to YAML config (default: ./automation-agent.yaml if present)")
    parser.add_argument("--backend", help="Force a backend by name (overrides config and auto-detect)")
    parser.add_argument("--dry-run", action="store_true", help="Plan and log, but do not dispatch actions")
    parser.add_argument("--verbose", "-v", action="count", default=0, help="Increase logging verbosity")
    sub = parser.add_subparsers(dest="command", required=True)

    p_run = sub.add_parser("run", help="Plan and execute a natural-language instruction")
    p_run.add_argument("instruction", help="The natural-language task to perform")
    p_run.add_argument("--planner", choices=["rule_based", "anthropic"], default=None)
    p_run.add_argument("--allow-destructive", action="store_true")

    p_wf = sub.add_parser("run-workflow", help="Execute a workflow YAML")
    p_wf.add_argument("path", help="Path to a workflow YAML file")
    p_wf.add_argument("--allow-destructive", action="store_true")

    p_drun = sub.add_parser("dry-run", help="Build a plan without executing it")
    p_drun.add_argument("instruction", help="The natural-language task to plan")
    p_drun.add_argument("--planner", choices=["rule_based", "anthropic"], default=None)

    sub.add_parser("inspect-backends", help="List installed backends and their availability")

    p_shot = sub.add_parser("screenshot", help="Capture a single screenshot via the active backend")
    p_shot.add_argument("--out", default="screenshots", help="Output directory")

    p_replay = sub.add_parser("replay", help="Pretty-print a JSONL audit log")
    p_replay.add_argument("path", help="Path to a JSONL audit log")

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = _build_parser()
    args = parser.parse_args(argv)
    logging.basicConfig(
        level=logging.WARNING - (args.verbose * 10),
        format="%(asctime)s %(levelname)-7s %(name)s | %(message)s",
    )

    cfg = load_config(args.config)
    if args.dry_run:
        cfg.dry_run = True
    if args.backend:
        cfg.backend = args.backend

    if args.command == "inspect-backends":
        return _cmd_inspect()
    if args.command == "screenshot":
        return _cmd_screenshot(cfg, args.out)
    if args.command == "dry-run":
        return _cmd_dry_run(cfg, args.instruction, args.planner)
    if args.command == "run":
        return _cmd_run(cfg, args.instruction, args.planner, allow_destructive=args.allow_destructive)
    if args.command == "run-workflow":
        return _cmd_run_workflow(cfg, args.path, allow_destructive=args.allow_destructive)
    if args.command == "replay":
        return _cmd_replay(args.path)

    parser.error(f"Unknown command: {args.command}")
    return 2


# ---------------------------------------------------------------------------
# Subcommand handlers
# ---------------------------------------------------------------------------


def _cmd_inspect() -> int:
    registry = default_registry()
    print(f"Backends discovered ({len(registry.all())} total):\n")
    for info in registry.all():
        print(f"  - {info.describe()}")
        for cap in sorted(info.cls.capabilities, key=lambda c: c.value):
            print(f"      · {cap.value}")
    available = registry.available()
    print()
    print(f"Default selection: {available[0].name if available else '(none)'}")
    return 0


def _cmd_screenshot(cfg: Config, out: str) -> int:
    backend = _build_backend(cfg)
    backend.setup()
    try:
        path = save_screenshot(backend, out, "manual")
    finally:
        backend.teardown()
    if path is None:
        print("Backend does not support screenshots.", file=sys.stderr)
        return 1
    print(path)
    return 0


def _cmd_dry_run(cfg: Config, instruction: str, planner_name: str | None) -> int:
    plan = _plan(instruction, planner_name or cfg.planner)
    print(json.dumps(_plan_as_dict(plan), indent=2))
    return 0


def _cmd_run(cfg: Config, instruction: str, planner_name: str | None, *, allow_destructive: bool) -> int:
    plan = _plan(instruction, planner_name or cfg.planner)
    return _execute(plan, cfg, allow_destructive=allow_destructive)


def _cmd_run_workflow(cfg: Config, path: str, *, allow_destructive: bool) -> int:
    plan = WorkflowLoader().load(path)
    return _execute(plan, cfg, allow_destructive=allow_destructive)


def _cmd_replay(path: str) -> int:
    summary = AuditLog.summarize(path)
    print(json.dumps(summary, indent=2))
    print()
    print("Detail:")
    for entry in AuditLog.iter_entries(path):
        status_marker = {"ok": "+", "failed": "x", "retry": "~", "info": "·", "skipped": "-"}.get(entry.status, "?")
        action = entry.action or entry.phase
        print(
            f"  [{entry.seq:>3}] {status_marker} {entry.timestamp} {entry.phase:>9}/{entry.status:<7} "
            f"step={entry.step_index} {action} {entry.params or ''}"
        )
        if entry.error:
            print(f"       error: {entry.error}")
    return 0


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _build_backend(cfg: Config):
    registry = default_registry()
    return registry.select(prefer=cfg.backend)


def _plan(instruction: str, planner_name: str) -> Plan:
    if planner_name == "anthropic":
        return AnthropicPlanner().plan(instruction)
    return RuleBasedPlanner().plan(instruction)


def _execute(plan: Plan, cfg: Config, *, allow_destructive: bool) -> int:
    registry = default_registry()
    backend = registry.select(prefer=plan.require_backend or cfg.backend)

    run_id = uuid.uuid4().hex[:12]
    options = ExecutorOptions(
        snapshot_before=cfg.snapshot_before,
        snapshot_after=cfg.snapshot_after,
        snapshot_dir=resolve_path(cfg.screenshots_dir),
        audit_dir=resolve_path(cfg.logs_dir),
        audit_basename="run",
    )
    audit = AuditLog(options.audit_path(run_id), run_id=run_id)

    safety = SafetyPolicy(
        dry_run=cfg.dry_run,
        allow_destructive=cfg.allow_destructive or allow_destructive,
        app_allowlist=cfg.app_allowlist,
        app_blocklist=cfg.app_blocklist,
        url_allowlist=cfg.url_allowlist,
        url_blocklist=cfg.url_blocklist,
    )

    executor = Executor(backend, safety=safety, options=options, audit_log=audit)

    print(f"Run {run_id}: {plan.title}")
    print(f"  backend: {backend.name}")
    print(f"  steps  : {len(plan.steps)}  (max risk: {plan.max_risk()})")
    if cfg.dry_run:
        print("  mode   : DRY-RUN (no actions will be dispatched)")
    print()
    started = time.time()
    result = executor.run(plan)
    elapsed_s = time.time() - started

    paths = write_reports(result, resolve_path(cfg.reports_dir), base_name=f"report_{run_id}")
    print()
    print(f"Status   : {'SUCCEEDED' if result.succeeded else 'FAILED'}")
    print(f"Elapsed  : {elapsed_s:.2f}s")
    print(f"Audit    : {result.audit_path}")
    print(f"Report   : {paths['markdown']}")
    print(f"          {paths['json']}")
    return 0 if result.succeeded else 1


def _plan_as_dict(plan: Plan) -> dict:
    return {
        "title": plan.title,
        "description": plan.description,
        "notes": plan.notes,
        "require_backend": plan.require_backend,
        "max_risk": plan.max_risk(),
        "steps": [
            {
                "name": s.name,
                "action": s.action,
                "params": s.params,
                "target": s.target,
                "verify": s.verify,
                "retries": s.retries,
                "risk": s.risk,
                "required_capabilities": sorted(c.value for c in s.required_capabilities()),
            }
            for s in plan.steps
        ],
    }


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
