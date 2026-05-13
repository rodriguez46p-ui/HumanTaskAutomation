"""In-memory mock backend.

Always available, never touches the host. Records every primitive call into a
list of ``(method, args, kwargs)`` tuples so tests can assert against the
sequence of actions the executor produced - and so ``dry-run`` mode in the CLI
has somewhere safe to dispatch to.

The mock can also be loaded with scripted responses (screenshots, found
elements) to exercise verification and recovery paths without a real display.
"""

from __future__ import annotations

import io
from dataclasses import dataclass, field
from typing import Any

from .base import Backend, BackendError, Capability, Element, MouseButton

try:  # Pillow is optional; we degrade to a tiny stub PNG if it is not present.
    from PIL import Image  # type: ignore

    _HAVE_PIL = True
except Exception:  # noqa: BLE001
    _HAVE_PIL = False


# A minimal 1x1 transparent PNG used when Pillow is unavailable.
_BLANK_PNG = (
    b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01"
    b"\x08\x06\x00\x00\x00\x1f\x15\xc4\x89\x00\x00\x00\rIDAT\x78\x9cc\x00"
    b"\x01\x00\x00\x05\x00\x01\r\n-\xb4\x00\x00\x00\x00IEND\xaeB`\x82"
)


@dataclass
class MockCall:
    method: str
    args: tuple
    kwargs: dict[str, Any] = field(default_factory=dict)


class MockBackend(Backend):
    """A non-side-effecting backend used for tests and dry-runs.

    Tests can pre-populate ``scripted_elements`` (mapping selector -> Element)
    and ``scripted_screenshots`` (queue of PNG bytes) to feed deterministic
    perception into the executor.
    """

    name = "mock"
    description = "In-memory recorder for tests and dry-runs. No side effects."
    capabilities = frozenset(
        {
            Capability.MOUSE,
            Capability.KEYBOARD,
            Capability.SCREENSHOT,
            Capability.UI_TREE,
            Capability.OPEN_APP,
            Capability.OPEN_URL,
        }
    )

    def __init__(self, screen: tuple[int, int] = (1920, 1080)) -> None:
        self.calls: list[MockCall] = []
        self.scripted_elements: dict[str, Element] = {}
        self.scripted_screenshots: list[bytes] = []
        self._screen = screen
        # Per-method FIFO of pending failures so callers can pre-queue
        # multiple consecutive failures (e.g. to test retry exhaustion).
        self.fail_next: dict[str, list[Exception]] = {}

    @classmethod
    def is_available(cls) -> bool:
        return True

    # ----- helpers -------------------------------------------------------

    def _record(self, method: str, *args: Any, **kwargs: Any) -> None:
        self.calls.append(MockCall(method, args, kwargs))
        queue = self.fail_next.get(method)
        if queue:
            exc = queue.pop(0)
            if not queue:
                del self.fail_next[method]
            raise exc

    def queue_failure(self, method: str, exc: Exception) -> None:
        """Make the next call to ``method`` raise ``exc``.

        Multiple queued failures fire in FIFO order, one per call. Useful for
        testing retry exhaustion: queue N failures, set Step(retries=N), and
        the executor will exhaust the queue and report failure.
        """
        self.fail_next.setdefault(method, []).append(exc)

    def queue_screenshot(self, png_bytes: bytes) -> None:
        self.scripted_screenshots.append(png_bytes)

    # ----- perception ----------------------------------------------------

    def screenshot(self) -> bytes:
        self._record("screenshot")
        if self.scripted_screenshots:
            return self.scripted_screenshots.pop(0)
        if _HAVE_PIL:
            buf = io.BytesIO()
            img = Image.new("RGB", self._screen, color=(245, 245, 250))
            img.save(buf, format="PNG")
            return buf.getvalue()
        return _BLANK_PNG

    def screen_size(self) -> tuple[int, int]:
        return self._screen

    def find_element(self, selector: str) -> Element | None:
        self._record("find_element", selector)
        return self.scripted_elements.get(selector)

    # ----- actions -------------------------------------------------------

    def move_mouse(self, x: int, y: int) -> None:
        self._record("move_mouse", x, y)

    def click(self, x: int, y: int, button: MouseButton = MouseButton.LEFT, clicks: int = 1) -> None:
        self._record("click", x, y, button=button.value, clicks=clicks)

    def drag(self, start: tuple[int, int], end: tuple[int, int], duration_s: float = 0.3) -> None:
        self._record("drag", start, end, duration_s=duration_s)

    def scroll(self, dy: int, x: int | None = None, y: int | None = None) -> None:
        self._record("scroll", dy, x=x, y=y)

    def type_text(self, text: str) -> None:
        self._record("type_text", text)

    def press_key(self, key: str) -> None:
        self._record("press_key", key)

    def hotkey(self, *keys: str) -> None:
        self._record("hotkey", *keys)

    def open_app(self, name: str) -> None:
        self._record("open_app", name)

    def open_url(self, url: str) -> None:
        self._record("open_url", url)
