"""Simple YAML config loader.

Reads ``automation-agent.yaml`` (or a path given via ``--config``) and
returns a :class:`Config` dataclass. Anything missing from the file falls
back to sensible defaults so the CLI works without any config at all.
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any


@dataclass
class Config:
    backend: str | None = None              # preferred backend name (or None = auto)
    planner: str = "rule_based"             # "rule_based" | "anthropic"
    logs_dir: Path = Path("logs")
    screenshots_dir: Path = Path("screenshots")
    reports_dir: Path = Path("reports")
    dry_run: bool = False
    allow_destructive: bool = False
    snapshot_before: bool = False
    snapshot_after: bool = True
    app_allowlist: list[str] = field(default_factory=list)
    app_blocklist: list[str] = field(default_factory=list)
    url_allowlist: list[str] = field(default_factory=list)
    url_blocklist: list[str] = field(default_factory=lambda: [
        "*.bank.*", "*login*", "*signin*", "*checkout*", "*pay*",
    ])
    extra: dict[str, Any] = field(default_factory=dict)


def load_config(path: str | Path | None = None) -> Config:
    if path is None and (Path("automation-agent.yaml")).exists():
        path = "automation-agent.yaml"
    if path is None:
        return Config()
    try:
        import yaml  # type: ignore
    except ImportError:
        raise RuntimeError("PyYAML required to load a config file. Install with `pip install pyyaml`.")
    data = yaml.safe_load(Path(path).read_text(encoding="utf-8")) or {}
    if not isinstance(data, dict):
        raise ValueError(f"Config {path}: top level must be a mapping.")

    cfg = Config()
    for key in (
        "backend", "planner", "logs_dir", "screenshots_dir", "reports_dir",
        "dry_run", "allow_destructive", "snapshot_before", "snapshot_after",
        "app_allowlist", "app_blocklist", "url_allowlist", "url_blocklist",
    ):
        if key in data:
            value = data[key]
            if key.endswith("_dir"):
                value = Path(value)
            setattr(cfg, key, value)
    cfg.extra = {k: v for k, v in data.items() if k not in cfg.__dataclass_fields__}
    return cfg


def resolve_path(p: Path) -> Path:
    """Make a config-relative path absolute against the current working dir."""
    return p if p.is_absolute() else (Path(os.getcwd()) / p)
