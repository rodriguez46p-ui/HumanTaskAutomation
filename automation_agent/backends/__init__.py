"""Automation backends.

A *backend* is a concrete implementation of the Backend ABC that knows how to
observe and act on some surface - a local OS, a browser, a remote desktop, or a
mocked harness used in tests. Backends are discovered at runtime via the
registry so the rest of the framework never needs to know which one it is using.
"""

from .base import (
    Backend,
    BackendError,
    Capability,
    Element,
    Modifier,
    MouseButton,
)
from .registry import BackendRegistry, default_registry

__all__ = [
    "Backend",
    "BackendError",
    "BackendRegistry",
    "Capability",
    "Element",
    "Modifier",
    "MouseButton",
    "default_registry",
]
