"""Backend abstract base class.

Every concrete backend implements the same primitive surface so the executor
can stay backend-agnostic. Optional capabilities (DOM access, UI tree,
remote-desktop streaming, OCR) are gated by the :class:`Capability` enum so the
executor can decline gracefully when a step needs something a backend cannot
provide instead of crashing mid-run.
"""

from __future__ import annotations

import abc
import enum
from dataclasses import dataclass, field
from typing import Any


class Capability(str, enum.Enum):
    """Optional features a backend may advertise.

    ``MOUSE``, ``KEYBOARD``, and ``SCREENSHOT`` are mandatory for all real
    backends (mock backends self-declare what they want to pretend to support).
    The rest are optional and the executor checks them before dispatching steps
    that require them.
    """

    MOUSE = "mouse"
    KEYBOARD = "keyboard"
    SCREENSHOT = "screenshot"
    UI_TREE = "ui_tree"
    BROWSER_DOM = "browser_dom"
    OCR = "ocr"
    REMOTE = "remote"
    OPEN_APP = "open_app"
    OPEN_URL = "open_url"


class MouseButton(str, enum.Enum):
    LEFT = "left"
    RIGHT = "right"
    MIDDLE = "middle"


class Modifier(str, enum.Enum):
    """Cross-platform modifier names. Backends translate to native keycodes."""

    CTRL = "ctrl"
    ALT = "alt"
    SHIFT = "shift"
    META = "meta"  # Win on Windows, Cmd on macOS, Super on Linux


@dataclass(frozen=True)
class Element:
    """A located UI element.

    Backends that resolve elements via accessibility trees or DOM selectors
    return this. Backends that only know pixels return a bounding box with
    ``role`` / ``name`` left empty.
    """

    bbox: tuple[int, int, int, int]  # x, y, w, h in screen pixels
    role: str = ""
    name: str = ""
    value: str = ""
    enabled: bool = True
    visible: bool = True
    attrs: dict[str, Any] = field(default_factory=dict)

    @property
    def center(self) -> tuple[int, int]:
        x, y, w, h = self.bbox
        return (x + w // 2, y + h // 2)


class BackendError(RuntimeError):
    """Raised when a backend cannot complete a primitive (timeout, missing
    element, permission denied, etc.). The executor catches this and runs
    recovery rather than crashing the entire workflow."""


class Backend(abc.ABC):
    """Abstract base. Subclasses override the primitives and declare which
    :class:`Capability` flags they support so the executor can dispatch safely.
    """

    name: str = "abstract"
    description: str = ""
    capabilities: frozenset[Capability] = frozenset(
        {Capability.MOUSE, Capability.KEYBOARD, Capability.SCREENSHOT}
    )

    # ----- lifecycle -----------------------------------------------------

    @classmethod
    @abc.abstractmethod
    def is_available(cls) -> bool:
        """Return True if the backend can be constructed in this environment.

        Implementations should *only* probe for the things they need (a Python
        import, an exe on PATH, a running display server). They should never
        construct themselves here.
        """

    def setup(self) -> None:
        """Optional one-time setup. Default is a no-op."""

    def teardown(self) -> None:
        """Optional teardown. Default is a no-op."""

    # ----- perception primitives ----------------------------------------

    @abc.abstractmethod
    def screenshot(self) -> bytes:
        """Return the current screen as PNG bytes."""

    @abc.abstractmethod
    def screen_size(self) -> tuple[int, int]:
        """Width, height in pixels."""

    def find_element(self, selector: str) -> Element | None:
        """Find an element by selector. Format is backend-defined.

        Backends without a UI tree should return None rather than raise so the
        executor can fall back to coordinate-based control.
        """
        return None

    # ----- action primitives --------------------------------------------

    @abc.abstractmethod
    def move_mouse(self, x: int, y: int) -> None: ...

    @abc.abstractmethod
    def click(self, x: int, y: int, button: MouseButton = MouseButton.LEFT, clicks: int = 1) -> None: ...

    @abc.abstractmethod
    def drag(self, start: tuple[int, int], end: tuple[int, int], duration_s: float = 0.3) -> None: ...

    @abc.abstractmethod
    def scroll(self, dy: int, x: int | None = None, y: int | None = None) -> None:
        """Vertical scroll by ``dy`` lines/notches at (x, y) or current cursor."""

    @abc.abstractmethod
    def type_text(self, text: str) -> None: ...

    @abc.abstractmethod
    def press_key(self, key: str) -> None: ...

    @abc.abstractmethod
    def hotkey(self, *keys: str) -> None: ...

    # ----- optional high-level actions ----------------------------------

    def open_app(self, name: str) -> None:
        """Open a native application by name. Override if supported."""
        raise BackendError(
            f"{self.name} backend does not support open_app('{name}'). "
            "Use a backend with the OPEN_APP capability."
        )

    def open_url(self, url: str) -> None:
        """Open a URL in the controlled browser. Override if supported."""
        raise BackendError(
            f"{self.name} backend does not support open_url('{url}'). "
            "Use a backend with the OPEN_URL or BROWSER_DOM capability."
        )

    # ----- meta ---------------------------------------------------------

    def supports(self, capability: Capability) -> bool:
        return capability in self.capabilities

    def __repr__(self) -> str:
        caps = ",".join(sorted(c.value for c in self.capabilities))
        return f"<{self.__class__.__name__} name={self.name!r} caps=[{caps}]>"
