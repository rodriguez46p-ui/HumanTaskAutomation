"""Windows desktop accessibility backend via pywinauto.

When a task touches a native Win32 / UWP app, this is the right tool. It uses
the UI Automation accessibility tree (UIA, the same one that screen readers
use) which means selectors are based on real control names and roles - much
more durable than pixel coordinates.

Selector format:

    title=Calculator                # window title (substring ok)
    auto_id=num5Button              # AutomationId
    name=Five                       # element Name
    role=Button                     # control type
    class=CalcFrame                 # window class

You can combine with commas: ``title=Calculator,auto_id=num5Button``.
"""

from __future__ import annotations

import subprocess
import time
from typing import Any

from .base import Backend, BackendError, Capability, Element, MouseButton


def _parse_selector(selector: str) -> dict[str, str]:
    out: dict[str, str] = {}
    for part in selector.split(","):
        part = part.strip()
        if not part:
            continue
        if "=" not in part:
            raise BackendError(f"Bad selector token (expected key=value): {part!r}")
        k, v = part.split("=", 1)
        out[k.strip()] = v.strip()
    return out


class PyWinAutoBackend(Backend):
    name = "pywinauto"
    description = "Windows UI Automation backend (native desktop apps, full a11y tree)."
    capabilities = frozenset(
        {
            Capability.MOUSE,
            Capability.KEYBOARD,
            Capability.SCREENSHOT,
            Capability.UI_TREE,
            Capability.OPEN_APP,
        }
    )

    def __init__(self) -> None:
        from pywinauto import Desktop, mouse, keyboard  # noqa: F401
        from pywinauto.application import Application  # noqa: F401

        self._Desktop = Desktop
        self._Application = Application
        self._mouse = mouse
        self._keyboard = keyboard
        self._desktop = Desktop(backend="uia")

    @classmethod
    def is_available(cls) -> bool:
        try:
            import pywinauto  # noqa: F401
            import sys

            return sys.platform == "win32"
        except Exception:
            return False

    # ----- perception ----------------------------------------------------

    def screenshot(self) -> bytes:
        import io

        from PIL import ImageGrab

        img = ImageGrab.grab(all_screens=False)
        buf = io.BytesIO()
        img.save(buf, format="PNG")
        return buf.getvalue()

    def screen_size(self) -> tuple[int, int]:
        from ctypes import windll

        user32 = windll.user32
        return (user32.GetSystemMetrics(0), user32.GetSystemMetrics(1))

    def find_element(self, selector: str) -> Element | None:
        spec = _parse_selector(selector)
        try:
            # First narrow to a window, then look for a descendant.
            win_kwargs: dict[str, Any] = {}
            for k in ("title", "class", "process"):
                if k in spec:
                    win_kwargs[{"title": "title", "class": "class_name", "process": "process"}[k]] = spec[k]
            if not win_kwargs:
                raise BackendError("pywinauto selector must include title=, class=, or process=")
            window = self._desktop.window(**win_kwargs).wait("visible", timeout=5)

            descendant_kwargs: dict[str, Any] = {}
            if "auto_id" in spec:
                descendant_kwargs["auto_id"] = spec["auto_id"]
            if "name" in spec:
                descendant_kwargs["title"] = spec["name"]
            if "role" in spec:
                descendant_kwargs["control_type"] = spec["role"]

            target = window.child_window(**descendant_kwargs).wait("visible", timeout=5) if descendant_kwargs else window
            rect = target.rectangle()
            return Element(
                bbox=(rect.left, rect.top, rect.width(), rect.height()),
                role=str(getattr(target.element_info, "control_type", "")) or "",
                name=str(getattr(target.element_info, "name", "")) or "",
                attrs={"automation_id": str(getattr(target.element_info, "automation_id", "") or "")},
            )
        except Exception:
            return None

    # ----- actions -------------------------------------------------------

    def move_mouse(self, x: int, y: int) -> None:
        self._mouse.move(coords=(x, y))

    def click(self, x: int, y: int, button: MouseButton = MouseButton.LEFT, clicks: int = 1) -> None:
        for _ in range(max(1, clicks)):
            if button is MouseButton.RIGHT:
                self._mouse.right_click(coords=(x, y))
            elif button is MouseButton.MIDDLE:
                self._mouse.middle_click(coords=(x, y))
            else:
                self._mouse.click(coords=(x, y))

    def drag(self, start: tuple[int, int], end: tuple[int, int], duration_s: float = 0.3) -> None:
        self._mouse.press(coords=start)
        time.sleep(min(0.5, duration_s))
        self._mouse.move(coords=end)
        time.sleep(0.05)
        self._mouse.release(coords=end)

    def scroll(self, dy: int, x: int | None = None, y: int | None = None) -> None:
        if x is not None and y is not None:
            self._mouse.move(coords=(x, y))
        # pywinauto's scroll uses positive=up, integer wheel notches.
        self._mouse.scroll(coords=(x or 0, y or 0), wheel_dist=dy)

    def type_text(self, text: str) -> None:
        # with_spaces=True keeps literal whitespace; with_tabs/with_newlines
        # let \t and \n through to the target app.
        self._keyboard.send_keys(text, with_spaces=True, with_tabs=True, with_newlines=True)

    def press_key(self, key: str) -> None:
        self._keyboard.send_keys("{%s}" % key.upper())

    def hotkey(self, *keys: str) -> None:
        if not keys:
            raise BackendError("hotkey() requires at least one key")
        mapping = {"ctrl": "^", "control": "^", "alt": "%", "shift": "+", "win": "{VK_LWIN}", "meta": "{VK_LWIN}"}
        prefix = ""
        last: str | None = None
        for k in keys:
            lower = k.lower()
            if lower in mapping:
                prefix += mapping[lower]
            else:
                last = k
        if last is None:
            raise BackendError(f"hotkey() needs a non-modifier final key in {keys}")
        self._keyboard.send_keys(f"{prefix}{last}")

    # ----- high-level ----------------------------------------------------

    def open_app(self, name: str) -> None:
        # Use the shell so PATH and AppX aliases (calc.exe, notepad.exe, etc.) work.
        subprocess.Popen(["cmd", "/c", "start", "", name], shell=False)
        time.sleep(0.5)
