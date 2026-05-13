# Remote desktop integration

The framework's `Backend` ABC is the integration surface for any remote
control protocol. The five sections below document what plugs in where.

## Surface area a remote backend must cover

A remote-desktop backend implements the same `Backend` interface as the
local ones. The mapping looks like this:

| ABC primitive | RDP | VNC | noVNC / browser | SSH-only |
|---|---|---|---|---|
| `screenshot()` | `mstsc` capture / RDPSND | RFB screen update | screen capture in headless Chrome | OCR over `xterm` stream |
| `screen_size()` | desktop resolution | server framebuffer | viewport | tty size |
| `move_mouse(x,y)` | virtual channel mouse | RFB pointer event | injected DOM event | n/a |
| `click / drag / scroll` | virtual channel | RFB pointer event | DOM mouse events | n/a |
| `type_text / press_key / hotkey` | virtual channel | RFB key event | DOM key events | stdin |
| `find_element(selector)` | UIA-over-RDP (rare) | optional accessibility bridge | DOM selectors | n/a |
| `open_app / open_url` | remote `cmd`/`powershell` | remote shell | DOM `window.open` | shell |

## Suggested wiring

The cleanest concrete pattern is to wrap an existing client library:

| Protocol | Recommended lib | Notes |
|---|---|---|
| RDP | `rdpy` (Python) or `wireguard-rdp` (Go via subprocess) | `mstsc` itself doesn't expose injection APIs; you need a client lib |
| VNC | `vncdotool` (Python) | mature, handles RFB encoding |
| noVNC | a headless Chrome driven by Playwright | turns "remote desktop" into "browser tab", reusing the existing backend |
| SSH-only | `paramiko` plus `tmux`/`screen` for state | useful for log-driven automation, not GUI |

A future `VncRemoteBackend` skeleton would live at
`automation_agent/backends/vnc_backend.py` and look like:

```python
class VncRemoteBackend(Backend):
    name = "vnc"
    capabilities = frozenset({Capability.MOUSE, Capability.KEYBOARD,
                              Capability.SCREENSHOT, Capability.REMOTE})

    def __init__(self, host: str, port: int = 5900, password: str | None = None):
        ...

    @classmethod
    def is_available(cls) -> bool:
        try:
            import vncdotool  # noqa: F401
        except Exception:
            return False
        return True
```

The executor doesn't care which side of the wire the backend lives on. As
long as it answers `screenshot()` and `click()`, the same planners,
workflows, safety policy, and audit log work unchanged.

## Practical notes

- **Latency**: remote backends should expose a `timeout_ms` knob and the
  executor's `ExecutorOptions.default_retry_delay_s` should be bumped from
  the default 0.4 s to ~1.5 s. Click → verify cycles get noticeably less
  flaky when the executor is patient over the wire.
- **Reconnects**: remote sessions drop. `Backend.setup()` is the right place
  to (re-)open the connection; `Backend.teardown()` closes it. The executor
  calls both around every `run()`, so a per-run reconnect is automatic.
- **Authentication**: never bake credentials into a backend. The framework
  takes config / env vars only. The safety policy refuses
  `*login*` / `*signin*` URLs by default for the same reason — if a workflow
  *needs* to authenticate, the operator has to opt in explicitly.
- **Recording**: pair a remote backend with `ffmpeg` capturing the local
  client window. The audit log already references screenshot paths; a
  per-step video segment is a natural next step.

## Why this isn't built out of the box

A real RDP/VNC integration depends on network access and credentials the
framework cannot assume in a portfolio environment. The point of this doc is
to show that the interface was designed with remote in mind and adding it is
a focused 200-line backend rather than a rewrite.
