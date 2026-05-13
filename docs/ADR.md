# Architecture decision record: backend selection

## Context

The project's job is to perform tasks a human would normally do through a
mouse, keyboard, and screen. The set of tasks is open-ended: clicking
through a desktop app, filling out a web form, scripting a remote-desktop
session, reading a value out of a window. Different tasks want very
different control surfaces.

A real environment scan on the target machine (Windows 11, May 2026) showed:

| Tool | Status | Notes |
|---|---|---|
| Python (real) | not on PATH | only the MS Store stub `python.exe` |
| Node.js | present | `C:\Program Files\nodejs\node.exe` |
| Playwright | not installed | `pip install playwright` then `playwright install` |
| pywinauto | not installed | `pip install pywinauto` (Windows only) |
| PyAutoGUI | not installed | `pip install pyautogui` |
| AutoHotkey | not installed | optional, narrow value-add for hotkeys |
| Tesseract OCR | not installed | needed for `verify_text` if no DOM |
| ffmpeg | present | useful for screen-recording, not strictly required |
| mstsc (RDP) | present (native) | the remote-desktop entry point |
| psexec | not installed | optional |
| PowerShell 5.1 | native | with .NET WinForms + Win32 P/Invoke |

## Decision

Build the framework in **Python 3.10+** because that is the lingua franca for
serious computer-use automation (Playwright, pyautogui, pywinauto, Anthropic's
computer-use, MONAI Label, etc. all favor Python). Define a small abstract
``Backend`` interface and ship multiple concrete backends, in *preference
order*:

1. **playwright** — best for any task inside a web page. Real DOM, real
   accessibility tree, headed-or-headless, durable selectors.
2. **pywinauto** — best for native Windows desktop apps. UI Automation tree,
   stable AutomationIds, robust against DPI / theme changes.
3. **pyautogui** — cross-platform pixel-level fallback. No DOM, no UI tree,
   but works on macOS / Linux and on any Windows app that exposes nothing
   programmatic.
4. **powershell** — zero-dependency Windows backend. Drives
   ``System.Windows.Forms.SendKeys`` + Win32 ``mouse_event`` via PowerShell.
   Useful when a target machine cannot install Python packages.
5. **mock** — always available, never touches the host. Used in tests and
   ``--dry-run``.

The registry probes each in ``is_available()`` order and returns the first
that passes; users can override with ``--backend``. The executor checks each
step's required capabilities (``UI_TREE``, ``BROWSER_DOM``, ``OCR``,
``OPEN_APP``, etc.) before dispatching and skips steps the active backend
cannot support, rather than crashing mid-run.

## Consequences

- **Single throat to choke**: the executor talks only to ``Backend`` ABC
  primitives, so adding a remote-desktop backend (VNC / RDP / browser-tab
  control) is an isolated change.
- **Tests have no install surface**: the mock backend covers the entire
  executor + planner + safety + audit code path without needing Playwright
  or pywinauto installed.
- **Selector format is per-backend, not universal**. We accept that cost.
  Trying to invent a universal selector grammar would either ape Playwright
  (and inherit all its DOM-flavored assumptions) or invent a lowest-common-
  denominator that loses durability. Each backend's selector format is
  documented in its module docstring.
- **Pixels are the fallback, not the default**. Steps prefer
  ``find_and_click(target=...)`` (UI tree / DOM lookup) over
  ``click(x, y)`` (coordinates). Coordinate steps are still supported but
  they're a smell — recorded as such in the audit log.

## Rejected alternatives

- **Single-backend (Playwright everywhere)** — would force every desktop
  task through a browser, which is brittle (Selenium IDE history says
  hi) and locks out remote-desktop workflows entirely.
- **Sikuli-style image matching** — fragile against UI theming and DPI
  changes; we accept ``verify_text`` via OCR as the only image-based
  affordance, and only for verification, never for control.
- **Custom recorder** — recorders capture coordinates and brittle CSS
  selectors. Long-term maintenance cost dwarfs the up-front saved time;
  better to write explicit YAML workflows.
