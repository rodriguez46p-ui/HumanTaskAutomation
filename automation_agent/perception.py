"""Perception helpers: screenshot persistence + OCR + UI-tree adapters.

The executor calls these between/around actions to (a) save before/after
screenshots and (b) extract text/structure from the screen for verification.
OCR is wrapped behind a soft import - if Tesseract or pytesseract is missing,
the helpers degrade to ``None`` and verification steps that need OCR fail
fast rather than silently using nothing.
"""

from __future__ import annotations

import hashlib
import io
import logging
import time
from pathlib import Path
from typing import Any

from .backends.base import Backend, Capability

_logger = logging.getLogger(__name__)


def save_screenshot(
    backend: Backend,
    out_dir: str | Path,
    label: str = "snapshot",
) -> str | None:
    """Take a screenshot, save it as PNG, return the path or ``None``."""
    if not backend.supports(Capability.SCREENSHOT):
        return None
    try:
        png = backend.screenshot()
    except Exception as exc:  # noqa: BLE001
        _logger.warning("Screenshot failed: %s", exc)
        return None
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    digest = hashlib.sha1(png).hexdigest()[:10]
    name = f"{int(time.time())}_{label}_{digest}.png"
    path = out / name
    path.write_bytes(png)
    return str(path)


def extract_text(png_bytes: bytes) -> str | None:
    """OCR a PNG into text. Returns None if OCR is not available."""
    try:
        import pytesseract  # type: ignore
        from PIL import Image  # type: ignore
    except Exception:
        return None
    try:
        img = Image.open(io.BytesIO(png_bytes))
        return pytesseract.image_to_string(img)
    except Exception as exc:  # noqa: BLE001
        _logger.warning("OCR failed: %s", exc)
        return None


def verify_text_visible(
    backend: Backend,
    expected: str,
    *,
    case_sensitive: bool = False,
) -> tuple[bool, str]:
    """Take a screenshot, OCR it, and check ``expected`` appears.

    Returns ``(ok, observed_text)``. ``observed_text`` is included on failure
    so the audit log shows what we actually saw.
    """
    if not backend.supports(Capability.SCREENSHOT):
        return False, "backend has no screenshot capability"
    png = backend.screenshot()
    text = extract_text(png)
    if text is None:
        return False, "OCR unavailable (install pytesseract + Tesseract)"
    haystack = text if case_sensitive else text.lower()
    needle = expected if case_sensitive else expected.lower()
    return needle in haystack, text


def get_screen_signature(backend: Backend) -> str | None:
    """Cheap hash of the current screen. Useful to detect "nothing changed"
    loops in recovery."""
    if not backend.supports(Capability.SCREENSHOT):
        return None
    try:
        return hashlib.sha1(backend.screenshot()).hexdigest()
    except Exception:  # noqa: BLE001
        return None


def collect_environment_metadata() -> dict[str, Any]:
    """Snapshot of OS, Python, time. Embedded in every final report."""
    import os
    import platform
    import sys

    return {
        "os": platform.platform(),
        "python_version": sys.version.split()[0],
        "cwd": os.getcwd(),
        "timestamp": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
    }
