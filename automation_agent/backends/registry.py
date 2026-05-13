"""Backend registry and runtime selection.

Backends register themselves at import time. Selection prefers the first
available backend matching the requested capability set, with explicit
overrides via config or CLI flag. The registry is intentionally small and
explicit - no setuptools entry-point magic - because for automation tooling
"which backend do I have, and why?" is a question a human should be able to
answer at a glance.
"""

from __future__ import annotations

import importlib
import logging
from dataclasses import dataclass
from typing import Iterable, Type

from .base import Backend, Capability

_logger = logging.getLogger(__name__)


# Backends are listed in *preference* order. The registry probes each in turn
# and returns the first available match.
DEFAULT_BACKEND_PATHS: tuple[str, ...] = (
    "automation_agent.backends.playwright_backend:PlaywrightBackend",
    "automation_agent.backends.pywinauto_backend:PyWinAutoBackend",
    "automation_agent.backends.pyautogui_backend:PyAutoGuiBackend",
    "automation_agent.backends.powershell_backend:PowerShellBackend",
    "automation_agent.backends.mock:MockBackend",
)


@dataclass(frozen=True)
class BackendInfo:
    name: str
    cls: Type[Backend]
    available: bool
    reason: str = ""

    def describe(self) -> str:
        status = "available" if self.available else f"unavailable ({self.reason})"
        return f"{self.name:<18} {status}"


class BackendRegistry:
    """Tracks installed backend classes and reports their availability."""

    def __init__(self) -> None:
        self._classes: list[Type[Backend]] = []

    # ---- registration ---------------------------------------------------

    def register(self, backend_cls: Type[Backend]) -> None:
        if backend_cls in self._classes:
            return
        self._classes.append(backend_cls)

    def register_from_paths(self, paths: Iterable[str]) -> None:
        for path in paths:
            try:
                module_name, _, attr = path.partition(":")
                module = importlib.import_module(module_name)
                self.register(getattr(module, attr))
            except Exception as exc:  # noqa: BLE001
                _logger.debug("Could not load backend %r: %s", path, exc)

    # ---- discovery ------------------------------------------------------

    def all(self) -> list[BackendInfo]:
        result = []
        for cls in self._classes:
            try:
                available = cls.is_available()
                reason = "" if available else "is_available() returned False"
            except Exception as exc:  # noqa: BLE001
                available = False
                reason = f"{type(exc).__name__}: {exc}"
            result.append(
                BackendInfo(
                    name=cls.name,
                    cls=cls,
                    available=available,
                    reason=reason,
                )
            )
        return result

    def available(self) -> list[BackendInfo]:
        return [info for info in self.all() if info.available]

    # ---- selection ------------------------------------------------------

    def select(
        self,
        *,
        prefer: str | None = None,
        require: Iterable[Capability] = (),
    ) -> Backend:
        """Construct and return the best matching backend.

        ``prefer`` matches by ``name`` exactly. ``require`` filters by
        advertised capabilities. Raises :class:`LookupError` if nothing fits.
        """
        required = frozenset(require)
        candidates = self.available()

        if prefer:
            for info in candidates:
                if info.name == prefer:
                    backend = info.cls()
                    if required and not required.issubset(backend.capabilities):
                        raise LookupError(
                            f"Preferred backend '{prefer}' is missing capabilities: "
                            f"{sorted(c.value for c in required - backend.capabilities)}"
                        )
                    return backend
            raise LookupError(f"Preferred backend '{prefer}' is not available.")

        for info in candidates:
            backend = info.cls()
            if not required or required.issubset(backend.capabilities):
                return backend

        installed = ", ".join(i.name for i in self.all()) or "(none)"
        raise LookupError(
            f"No backend matches required capabilities "
            f"{sorted(c.value for c in required)}. Installed: {installed}."
        )


def default_registry() -> BackendRegistry:
    """Return a registry preloaded with the default backend search path."""
    registry = BackendRegistry()
    registry.register_from_paths(DEFAULT_BACKEND_PATHS)
    return registry
