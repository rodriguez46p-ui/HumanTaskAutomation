"""Browser-DOM backend via Playwright.

Best-in-class for any task that lives inside a web page. Uses a real DOM and a
real accessibility tree, so selectors are robust against pixel-level changes.
The backend creates one persistent browser context per ``setup()`` and tears it
down on ``teardown()`` so multiple steps within one workflow share state.

Selector format (passed to ``find_element``):

    css=button.submit
    text=Sign in
    role=button[name="Sign in"]
    xpath=//button[@id='go']

If no prefix is supplied, Playwright auto-detects.
"""

from __future__ import annotations

import io
from typing import Any

from .base import Backend, BackendError, Capability, Element, MouseButton


class PlaywrightBackend(Backend):
    name = "playwright"
    description = "Headed browser backend via Playwright. DOM + a11y tree + screenshots."
    capabilities = frozenset(
        {
            Capability.MOUSE,
            Capability.KEYBOARD,
            Capability.SCREENSHOT,
            Capability.BROWSER_DOM,
            Capability.UI_TREE,
            Capability.OPEN_URL,
        }
    )

    def __init__(self, browser: str = "chromium", headless: bool = False) -> None:
        self._browser_name = browser
        self._headless = headless
        self._playwright: Any | None = None
        self._browser: Any | None = None
        self._context: Any | None = None
        self._page: Any | None = None

    @classmethod
    def is_available(cls) -> bool:
        try:
            from playwright.sync_api import sync_playwright  # noqa: F401
        except Exception:
            return False
        return True

    # ----- lifecycle -----------------------------------------------------

    def setup(self) -> None:
        from playwright.sync_api import sync_playwright

        self._playwright = sync_playwright().start()
        browser_factory = getattr(self._playwright, self._browser_name)
        self._browser = browser_factory.launch(headless=self._headless)
        self._context = self._browser.new_context(viewport={"width": 1280, "height": 800})
        self._page = self._context.new_page()

    def teardown(self) -> None:
        try:
            if self._context is not None:
                self._context.close()
            if self._browser is not None:
                self._browser.close()
        finally:
            if self._playwright is not None:
                self._playwright.stop()
            self._playwright = self._browser = self._context = self._page = None

    def _ensure_page(self) -> Any:
        if self._page is None:
            self.setup()
        assert self._page is not None
        return self._page

    # ----- perception ----------------------------------------------------

    def screenshot(self) -> bytes:
        page = self._ensure_page()
        return page.screenshot(full_page=False)

    def screen_size(self) -> tuple[int, int]:
        vp = self._ensure_page().viewport_size or {"width": 1280, "height": 800}
        return (int(vp["width"]), int(vp["height"]))

    def find_element(self, selector: str) -> Element | None:
        page = self._ensure_page()
        try:
            handle = page.locator(selector).first
            handle.wait_for(state="visible", timeout=5000)
            box = handle.bounding_box()
            if box is None:
                return None
            attrs = {
                "tag": handle.evaluate("el => el.tagName.toLowerCase()") or "",
                "id": handle.evaluate("el => el.id || ''") or "",
            }
            name = handle.get_attribute("aria-label") or handle.inner_text() or ""
            return Element(
                bbox=(int(box["x"]), int(box["y"]), int(box["width"]), int(box["height"])),
                role=attrs["tag"],
                name=name.strip(),
                attrs=attrs,
            )
        except Exception:
            return None

    # ----- actions -------------------------------------------------------

    def move_mouse(self, x: int, y: int) -> None:
        self._ensure_page().mouse.move(x, y)

    def click(self, x: int, y: int, button: MouseButton = MouseButton.LEFT, clicks: int = 1) -> None:
        page = self._ensure_page()
        page.mouse.click(x, y, button=button.value, click_count=clicks)

    def drag(self, start: tuple[int, int], end: tuple[int, int], duration_s: float = 0.3) -> None:
        page = self._ensure_page()
        page.mouse.move(*start)
        page.mouse.down()
        # Playwright's mouse.move supports steps for smoother synthetic moves.
        steps = max(2, int(duration_s * 60))
        page.mouse.move(*end, steps=steps)
        page.mouse.up()

    def scroll(self, dy: int, x: int | None = None, y: int | None = None) -> None:
        page = self._ensure_page()
        if x is not None and y is not None:
            page.mouse.move(x, y)
        page.mouse.wheel(0, dy * 100)

    def type_text(self, text: str) -> None:
        self._ensure_page().keyboard.type(text)

    def press_key(self, key: str) -> None:
        self._ensure_page().keyboard.press(key)

    def hotkey(self, *keys: str) -> None:
        if not keys:
            raise BackendError("hotkey() requires at least one key")
        # Playwright accepts "Control+Shift+T"-style chords directly.
        chord = "+".join(self._translate(k) for k in keys)
        self._ensure_page().keyboard.press(chord)

    @staticmethod
    def _translate(key: str) -> str:
        mapping = {
            "ctrl": "Control",
            "control": "Control",
            "alt": "Alt",
            "shift": "Shift",
            "meta": "Meta",
            "win": "Meta",
            "cmd": "Meta",
            "enter": "Enter",
            "return": "Enter",
            "tab": "Tab",
            "escape": "Escape",
            "esc": "Escape",
        }
        return mapping.get(key.lower(), key)

    # ----- high-level ----------------------------------------------------

    def open_url(self, url: str) -> None:
        self._ensure_page().goto(url, wait_until="domcontentloaded")
