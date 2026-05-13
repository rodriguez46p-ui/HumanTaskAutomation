"""Zero-dependency Windows backend via PowerShell + .NET.

Useful when a target machine cannot install Python automation packages but
*does* have Windows PowerShell (every Windows install since 7). Drives the
keyboard via ``System.Windows.Forms.SendKeys`` and the mouse via Win32
``SetCursorPos`` / ``mouse_event``. Screenshots via ``System.Drawing``.

This backend is intentionally narrow - it does *not* expose a UI tree or DOM,
because PowerShell's UI Automation surface is awkward enough that the right
answer is "use pywinauto for that." Treat this as a Plan B for locked-down
hosts.
"""

from __future__ import annotations

import base64
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from .base import Backend, BackendError, Capability, MouseButton


_SCREENSHOT_SCRIPT = r"""
Add-Type -AssemblyName System.Drawing
$bounds = [System.Windows.Forms.SystemInformation]::VirtualScreen
$bmp = New-Object System.Drawing.Bitmap $bounds.Width, $bounds.Height
$g = [System.Drawing.Graphics]::FromImage($bmp)
$g.CopyFromScreen($bounds.Location, [System.Drawing.Point]::Empty, $bounds.Size)
$ms = New-Object System.IO.MemoryStream
$bmp.Save($ms, [System.Drawing.Imaging.ImageFormat]::Png)
[Convert]::ToBase64String($ms.ToArray()) | Write-Output
"""


_INPUT_SCRIPT = r"""
Add-Type -AssemblyName System.Windows.Forms
Add-Type @'
using System;
using System.Runtime.InteropServices;
public class WinInput {
  [DllImport("user32.dll")] public static extern bool SetCursorPos(int x, int y);
  [DllImport("user32.dll")] public static extern void mouse_event(uint dwFlags, uint dx, uint dy, uint dwData, UIntPtr dwExtraInfo);
}
'@
$action = $args[0]
switch ($action) {
  "move"   { [WinInput]::SetCursorPos([int]$args[1], [int]$args[2]) | Out-Null }
  "click"  {
    [WinInput]::SetCursorPos([int]$args[1], [int]$args[2]) | Out-Null
    $btn = $args[3]
    switch ($btn) {
      "left"   { [WinInput]::mouse_event(0x02, 0, 0, 0, [UIntPtr]::Zero); [WinInput]::mouse_event(0x04, 0, 0, 0, [UIntPtr]::Zero) }
      "right"  { [WinInput]::mouse_event(0x08, 0, 0, 0, [UIntPtr]::Zero); [WinInput]::mouse_event(0x10, 0, 0, 0, [UIntPtr]::Zero) }
      "middle" { [WinInput]::mouse_event(0x20, 0, 0, 0, [UIntPtr]::Zero); [WinInput]::mouse_event(0x40, 0, 0, 0, [UIntPtr]::Zero) }
    }
  }
  "scroll" { [WinInput]::mouse_event(0x0800, 0, 0, [int]$args[1], [UIntPtr]::Zero) }
  "send"   { [System.Windows.Forms.SendKeys]::SendWait($args[1]) }
}
"""


class PowerShellBackend(Backend):
    name = "powershell"
    description = "Zero-dependency Windows backend (PowerShell + .NET + Win32). Pixels only."
    capabilities = frozenset(
        {Capability.MOUSE, Capability.KEYBOARD, Capability.SCREENSHOT, Capability.OPEN_APP, Capability.OPEN_URL}
    )

    def __init__(self) -> None:
        self._powershell = shutil.which("powershell.exe") or shutil.which("pwsh")
        if self._powershell is None:
            raise BackendError("powershell.exe not found on PATH.")
        self._input_script = self._materialize(_INPUT_SCRIPT)
        self._screenshot_script = self._materialize(_SCREENSHOT_SCRIPT)

    @classmethod
    def is_available(cls) -> bool:
        return sys.platform == "win32" and shutil.which("powershell.exe") is not None

    @staticmethod
    def _materialize(body: str) -> Path:
        path = Path(tempfile.gettempdir()) / f"automation_agent_{abs(hash(body))}.ps1"
        if not path.exists():
            path.write_text(body, encoding="utf-8")
        return path

    def _run_input(self, *args: str) -> None:
        cmd = [
            self._powershell,
            "-NoProfile",
            "-NonInteractive",
            "-ExecutionPolicy",
            "Bypass",
            "-File",
            str(self._input_script),
            *args,
        ]
        try:
            subprocess.run(cmd, check=True, capture_output=True, text=True)
        except subprocess.CalledProcessError as exc:
            raise BackendError(f"PowerShell input failed: {exc.stderr.strip() or exc}") from exc

    # ----- perception ----------------------------------------------------

    def screenshot(self) -> bytes:
        cmd = [
            self._powershell,
            "-NoProfile",
            "-NonInteractive",
            "-ExecutionPolicy",
            "Bypass",
            "-File",
            str(self._screenshot_script),
        ]
        out = subprocess.run(cmd, check=True, capture_output=True, text=True)
        return base64.b64decode(out.stdout.strip())

    def screen_size(self) -> tuple[int, int]:
        from ctypes import windll

        user32 = windll.user32
        return (user32.GetSystemMetrics(0), user32.GetSystemMetrics(1))

    # ----- actions -------------------------------------------------------

    def move_mouse(self, x: int, y: int) -> None:
        self._run_input("move", str(int(x)), str(int(y)))

    def click(self, x: int, y: int, button: MouseButton = MouseButton.LEFT, clicks: int = 1) -> None:
        for _ in range(max(1, clicks)):
            self._run_input("click", str(int(x)), str(int(y)), button.value)

    def drag(self, start: tuple[int, int], end: tuple[int, int], duration_s: float = 0.3) -> None:
        # SendInput-style drag is fiddly via PS one-shots; degrade to a fast
        # two-step click rather than pretending it works smoothly.
        raise BackendError(
            "Drag is not supported by the PowerShell backend. Use the "
            "pyautogui or pywinauto backend for drag operations."
        )

    def scroll(self, dy: int, x: int | None = None, y: int | None = None) -> None:
        # Win32 mouse wheel delta is in multiples of WHEEL_DELTA (120).
        self._run_input("scroll", str(int(dy) * 120))

    def type_text(self, text: str) -> None:
        # SendKeys treats {} + ^ % ~ () specially; escape them.
        escaped = (
            text.replace("{", "{{}")
            .replace("}", "{}}")
            .replace("+", "{+}")
            .replace("^", "{^}")
            .replace("%", "{%}")
            .replace("~", "{~}")
            .replace("(", "{(}")
            .replace(")", "{)}")
        )
        self._run_input("send", escaped)

    def press_key(self, key: str) -> None:
        self._run_input("send", "{%s}" % key.upper())

    def hotkey(self, *keys: str) -> None:
        if not keys:
            raise BackendError("hotkey() requires at least one key")
        mapping = {"ctrl": "^", "control": "^", "alt": "%", "shift": "+"}
        prefix = ""
        last: str | None = None
        for k in keys:
            lower = k.lower()
            if lower in mapping:
                prefix += mapping[lower]
            else:
                last = k
        if last is None:
            raise BackendError(f"hotkey() needs a non-modifier key in {keys}")
        self._run_input("send", f"{prefix}{last}")

    # ----- high-level ----------------------------------------------------

    def open_app(self, name: str) -> None:
        subprocess.Popen(
            [self._powershell, "-NoProfile", "-Command", f"Start-Process '{name}'"],
            shell=False,
        )

    def open_url(self, url: str) -> None:
        subprocess.Popen(
            [self._powershell, "-NoProfile", "-Command", f"Start-Process '{url}'"],
            shell=False,
        )
