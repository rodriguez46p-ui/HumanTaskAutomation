"""Safety gates: allowlists, blocklists, dry-run, and confirmation prompts.

Every step is evaluated before dispatch. A blocked step ends the run; a step
requiring confirmation goes through ``confirm_fn`` (defaulting to an
interactive ``input()`` prompt) so non-interactive callers can plug in their
own decision policy.
"""

from __future__ import annotations

import dataclasses
import fnmatch
import logging
from dataclasses import dataclass, field
from typing import Callable, Iterable
from urllib.parse import urlparse

from .planner import Risk, Step

_logger = logging.getLogger(__name__)


ConfirmFn = Callable[[str, Step], bool]


def _interactive_confirm(reason: str, step: Step) -> bool:
    print(f"\n[CONFIRM] {reason}")
    print(f"  step  : {step.name}  ({step.action})")
    print(f"  params: {step.params}")
    print(f"  risk  : {step.risk}")
    answer = input("Proceed? [y/N]: ").strip().lower()
    return answer in {"y", "yes"}


@dataclass
class SafetyPolicy:
    """Per-run safety configuration.

    Defaults are conservative: dry-run is off, but anything past ``Risk.SAFE``
    needs operator confirmation, the destructive-actions allowlist is empty,
    and URLs default to a permissive allowlist with a small blocklist of
    obvious credential/payment-flow patterns. Tune by passing a different
    instance into :class:`Executor`.
    """

    dry_run: bool = False
    allow_destructive: bool = False
    require_confirmation_above: str = Risk.SAFE  # Risk threshold
    app_allowlist: list[str] = field(default_factory=list)   # fnmatch globs
    app_blocklist: list[str] = field(default_factory=list)
    url_allowlist: list[str] = field(default_factory=list)   # host fnmatch
    url_blocklist: list[str] = field(default_factory=lambda: [
        "*.bank.*", "*login*", "*signin*", "*checkout*", "*pay*",
    ])
    blocked_actions: list[str] = field(default_factory=list)  # action names to refuse

    # Caller plugs in a different decision function in non-interactive contexts.
    confirm_fn: ConfirmFn = field(default=_interactive_confirm, repr=False)

    def as_dict(self) -> dict:
        d = dataclasses.asdict(self)
        d.pop("confirm_fn", None)
        return d


class SafetyError(RuntimeError):
    """A step is forbidden by policy."""


class SafetyEvaluator:
    """Decides whether a step may run under the active :class:`SafetyPolicy`."""

    _RISK_ORDER = {Risk.SAFE: 0, Risk.MODERATE: 1, Risk.HIGH: 2}

    def __init__(self, policy: SafetyPolicy) -> None:
        self.policy = policy

    def evaluate(self, step: Step) -> tuple[bool, str]:
        """Return ``(allowed, reason)``. ``reason`` is informational when allowed."""
        p = self.policy

        if step.action in p.blocked_actions:
            return False, f"Action '{step.action}' is in blocked_actions."

        if step.action == "open_app":
            app = str(step.params.get("name", ""))
            if not _matches_any(app, p.app_allowlist, default=True):
                return False, f"App {app!r} is not in app_allowlist."
            if _matches_any(app, p.app_blocklist, default=False):
                return False, f"App {app!r} is in app_blocklist."

        if step.action == "open_url":
            url = str(step.params.get("url", ""))
            host = urlparse(url).hostname or url
            if not _matches_any(host, p.url_allowlist, default=True):
                return False, f"URL host {host!r} is not in url_allowlist."
            if _matches_any(host, p.url_blocklist, default=False):
                return False, f"URL host {host!r} matches url_blocklist."

        if step.risk == Risk.HIGH and not p.allow_destructive:
            return False, "Step is risk=high and allow_destructive is False."

        # Anything above the configured threshold needs explicit confirmation.
        if self._RISK_ORDER.get(step.risk, 0) > self._RISK_ORDER.get(p.require_confirmation_above, 0):
            ok = p.confirm_fn(
                f"Step exceeds risk threshold ({step.risk} > {p.require_confirmation_above}).",
                step,
            )
            if not ok:
                return False, "Operator declined confirmation."

        return True, ""


def _matches_any(value: str, patterns: Iterable[str], *, default: bool) -> bool:
    patterns = list(patterns)
    if not patterns:
        return default
    return any(fnmatch.fnmatchcase(value, pat) for pat in patterns)
