"""Cross-platform mouse + keyboard + screenshot backend via PyAutoGUI.

PyAutoGUI is the broadest-compatibility option (Windows / macOS / Linux with X)
but only sees pixels - no DOM, no UI tree. Best as a fallback or for tasks
where richer backends do not apply. Coordinates are real screen pixels.
"""

from __future__ import annotations

import io
from typing import TYPE_CHECKING

from .base import Backend, BackendError, Capability, MouseButton

if TYPE_CHECKING:
    pass


class PyAutoGuiBackend(Backend):
    name = "pyautogui"
    description = "Cross-platform pixel-level backend (PyAutoGUI). Mouse + keyboard + screenshot only."
    capabilities = frozenset(
        {Capability.MOUSE, Capability.KEYBOARD, Capability.SCREENSHOT, Capability.OPEN_URL}
    )

    def __init__(self) -> None:
        import pyautogui  # imported lazily so the package is optional

        pyautogui.FAILSAFE = True  # Move mouse to (0,0) to abort - matches user expectations.
        pyautogui.PAUSE = 0.05
        self._pg = pyautogui

    @classmethod
    def is_available(cls) -> bool:
        try:
            import pyautogui  # noqa: F401
        except Exception:
            return False
        return True

    # ----- perception ----------------------------------------------------

    def screenshot(self) -> bytes:
        img = self._pg.screenshot()
        buf = io.BytesIO()
        img.save(buf, format="PNG")
        return buf.getvalue()

    def screen_size(self) -> tuple[int, int]:
        size = self._pg.size()
        return (int(size[0]), int(size[1]))

    # ----- actions -------------------------------------------------------

    def move_mouse(self, x: int, y: int) -> None:
        self._pg.moveTo(x, y, duration=0.15)

    def click(self, x: int, y: int, button: MouseButton = MouseButton.LEFT, clicks: int = 1) -> None:
        self._pg.click(x=x, y=y, clicks=clicks, button=button.value)

    def drag(self, start: tuple[int, int], end: tuple[int, int], duration_s: float = 0.3) -> None:
        self._pg.moveTo(*start)
        self._pg.dragTo(*end, duration=duration_s, button="left")

    def scroll(self, dy: int, x: int | None = None, y: int | None = None) -> None:
        if x is not None and y is not None:
            self._pg.moveTo(x, y, duration=0.05)
        self._pg.scroll(dy)

    def type_text(self, text: str) -> None:
        # interval > 0 avoids dropped chars on slow apps without being human-perceptible.
        self._pg.typewrite(text, interval=0.01)

    def press_key(self, key: str) -> None:
        self._pg.press(key)

    def hotkey(self, *keys: str) -> None:
        if not keys:
            raise BackendError("hotkey() requires at least one key")
        self._pg.hotkey(*keys)

    # ----- high-level ----------------------------------------------------

    def open_url(self, url: str) -> None:
        import webbrowser

        if not webbrowser.open(url):
            raise BackendError(f"Failed to open URL '{url}' via the system browser.")
