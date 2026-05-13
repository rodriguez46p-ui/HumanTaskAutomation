# automation-agent

**Auditable computer-use agent framework for manual-task automation.**

`automation-agent` is a Python framework that takes a natural-language
instruction or a YAML workflow, plans a sequence of steps, dispatches them
through a pluggable backend (Playwright, pywinauto, PyAutoGUI, PowerShell, or
a mock), verifies each step, recovers from transient failures, and writes a
full audit log plus a human-readable report.

It is built as a portfolio work sample for a **Computer-Use Engineering
/ Remote Desktop Automation** role — the goal is not a clever recorder but
a small framework an engineering team could actually extend in production.

> ⚠️ **Use responsibly.** The framework refuses destructive operations,
> known credential/payment URL patterns, and apps outside the allowlist by
> default. Do not run it against systems you don't own or aren't explicitly
> authorized to operate.

---

## What it does

A typical run looks like this:

```bash
$ automation-agent run "Search for prompt caching in chrome"
Run a3b1c8f2d9e4: Web search: prompt caching
  backend: playwright
  steps  : 6  (max risk: moderate)

Status   : SUCCEEDED
Elapsed  : 4.32s
Audit    : logs/run_a3b1c8f2d9e4.jsonl
Report   : reports/report_a3b1c8f2d9e4.md
           reports/report_a3b1c8f2d9e4.json
```

Behind the scenes:

1. The **planner** turns the natural-language instruction into a `Plan` of
   typed `Step`s, each tagged with a risk level and the backend capabilities
   it needs.
2. The **safety evaluator** runs each step through allowlists / blocklists /
   confirmation prompts before dispatch.
3. The **executor** picks a backend, calls `setup()`, dispatches steps in
   order with bounded exponential-backoff retries, and runs an optional
   `verify` clause after each one.
4. The **audit log** records every observation, action, retry, and outcome as
   one JSON object per line — append-only, replayable.
5. The **reporter** writes a Markdown + JSON report bundling the plan, every
   step's status, the active safety policy, and an environment snapshot.

---

## Feature highlights

| Area | What's in the box |
|---|---|
| **Backends** | Playwright (browser DOM + a11y), pywinauto (Windows UI Automation tree), PyAutoGUI (cross-platform pixels), PowerShell (zero-dependency Windows), Mock (always-available, recorder for tests/dry-runs) |
| **Planner** | `RuleBasedPlanner` (offline, deterministic patterns) + `AnthropicPlanner` (LLM-backed, `pip install '.[llm]'`) + `WorkflowLoader` for hand-written YAML |
| **Capabilities** | `MOUSE`, `KEYBOARD`, `SCREENSHOT`, `UI_TREE`, `BROWSER_DOM`, `OCR`, `REMOTE`, `OPEN_APP`, `OPEN_URL` — each step declares what it needs, executor refuses to dispatch when the backend doesn't provide it |
| **Safety** | Risk level per step (`safe`/`moderate`/`high`), allowlist + blocklist for apps and URLs, default block on credential/payment URL patterns, dry-run, pluggable confirmation function |
| **Recovery** | Bounded exponential backoff, screen-signature stall detection (stops retrying when nothing has changed between attempts), idempotent skip on missing capability |
| **Audit** | Append-only JSONL, every transition recorded with timestamp, elapsed ms, screenshot path, error |
| **Reporting** | Markdown + JSON, per-step table, failure section, embedded environment + safety blocks |
| **Testing** | Six pytest modules covering planner, registry, safety, audit, mock backend, workflow loader, and an end-to-end executor test with the mock backend — runs in seconds with no GUI |
| **Remote-ready** | `Capability.REMOTE` and a `docs/REMOTE_DESKTOP.md` document mapping every primitive onto RDP / VNC / noVNC / SSH integration points |

---

## In action

These are real outputs from this machine, captured by running the actual
framework — not mockups.

### Backend discovery

`automation-agent inspect-backends` probes every registered backend's
`is_available()`, lists which capabilities each one advertises, and picks a
default for this host. The mock backend is always present; `powershell` is
the active fallback here because the optional Python deps weren't installed.

![automation-agent inspect-backends output](screenshots/01_inspect_backends.png)

### Test suite

The whole executor + planner + safety + audit + registry surface runs against
the in-memory mock backend, so the suite finishes in under a second on any
machine with no GUI required.

![pytest output, 32 passed](screenshots/02_pytest_passes.png)

### Dry-run plan

`automation-agent dry-run` exits before dispatching anything but emits the
fully resolved `Plan` — every step's risk level, required capabilities,
selector, and retries — so a reviewer can validate what the agent intended
*before* trusting it on a live machine.

![dry-run plan JSON output](screenshots/03_dry_run_plan.png)

---

## Install

The core framework is small and depends on PyYAML only. Backends are opt-in:

```bash
# Core only - includes mock backend, planner, executor, audit, CLI.
pip install -e .

# Add backends as you need them:
pip install -e ".[playwright]" && playwright install chromium
pip install -e ".[pywinauto]"   # Windows desktop apps
pip install -e ".[pyautogui]"   # cross-platform fallback
pip install -e ".[ocr]"         # verify_text via Tesseract
pip install -e ".[llm]"         # AnthropicPlanner

# Everything (Windows-only deps still gated by marker):
pip install -e ".[all]"
```

Tested on Python 3.10, 3.11, and 3.12.

---

## CLI

```bash
automation-agent inspect-backends                       # which backends are available + why
automation-agent screenshot                             # one-shot capture via active backend
automation-agent dry-run "Open calculator and add 1+1"  # plan only, no dispatch
automation-agent run "Open calculator and add 1+1"      # full pipeline
automation-agent run-workflow examples/workflows/calculator.yaml
automation-agent replay logs/run_a3b1c8f2d9e4.jsonl     # pretty-print an audit log
```

Global flags: `--config <path>`, `--backend <name>` (force selection),
`--dry-run`, `-v` / `-vv` (verbosity).

---

## Workflow YAML

Workflows are the same `Plan` schema the planner produces. Use them when you
want deterministic, reviewable automation:

```yaml
title: "Calculator demo: 12 * 34 + 5"
description: "Evaluate 12 * 34 + 5 via UI Automation."
require_backend: pywinauto
steps:
  - name: open_calc
    action: open_app
    risk: moderate
    params: { name: calc.exe }

  - name: press_1
    action: find_and_click
    target: "title=Calculator,auto_id=num1Button"
    retries: 3

  # ... more digits + operators ...

  - name: verify_result
    action: verify_text
    params: { expected: "413" }
    retries: 2
```

Three reference workflows ship in `examples/workflows/`:

| File | Backend | Demonstrates |
|---|---|---|
| `calculator.yaml` | pywinauto | UI Automation IDs, OCR-based verification |
| `browser_search.yaml` | playwright | DOM selectors, network-side-effect risk gating |
| `notepad_file.yaml` | pywinauto | Hotkeys, save-as dialog, file output verification |

---

## Architecture

Six layers, each replaceable in isolation:

```
CLI / SDK
  -> Planner (NL or YAML -> Plan)
    -> Safety evaluator (allowlist, dry-run, confirmation)
      -> Executor (capability check, dispatch, verify, recover)
        -> Backend ABC (playwright | pywinauto | pyautogui | powershell | mock)
        -> Perception (screenshot, OCR, screen-signature)
      -> Audit log (JSONL, append-only)
    -> Reporter (Markdown + JSON)
```

The full diagram and per-step control flow live in
[`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md). The reasoning behind backend
selection lives in [`docs/ADR.md`](docs/ADR.md). The plug-in surface for
remote desktops lives in [`docs/REMOTE_DESKTOP.md`](docs/REMOTE_DESKTOP.md).

---

## Safety model

Every step carries a `risk` level (`safe`/`moderate`/`high`) which is
evaluated against a `SafetyPolicy` before dispatch:

- `safe` — observation, harmless typing into already-focused fields.
- `moderate` — opens a window or sends a network request.
- `high` — destructive or out-of-allowlist; blocked unless `--allow-destructive`.

The policy also enforces:

- An **app allowlist + blocklist** (fnmatch globs).
- A **URL allowlist + blocklist** (host fnmatch globs), with a default
  blocklist that refuses anything matching `*login*`, `*signin*`,
  `*checkout*`, `*pay*`, or `*.bank.*`.
- An **action blocklist** for blanket refusal of, say, `drag` on a given
  host.
- A **dry-run** flag that turns every dispatch into a skip+log.
- A **confirmation function** (defaults to interactive `input()`, override
  for non-interactive callers) that gates anything above the risk threshold.

No backend or workflow should ever be able to silently exfiltrate credentials
or perform destructive operations. If you find a path that does, that's a
bug — please file an issue.

---

## Testing

```bash
pip install -e ".[dev]"
pytest
```

Tests run with **no** real backend installed — they use the in-memory
`MockBackend` which records every primitive call. End-to-end executor tests
cover:

- planner pattern matching,
- registry availability + capability filtering,
- audit log append + summarization,
- safety evaluator across risk levels, allowlists, blocklists, confirmation,
- mock backend recording + scripted failures,
- workflow YAML loading,
- executor success path, dry-run path, retry-then-succeed, retry-then-fail.

The tests are designed to be runnable in CI without a display server.

---

## How to add a new backend

1. Create `automation_agent/backends/my_backend.py`.
2. Subclass `Backend`. Set `name`, `description`, `capabilities`.
3. Implement `is_available() -> bool`, `screenshot()`, `screen_size()`,
   `move_mouse`, `click`, `drag`, `scroll`, `type_text`, `press_key`,
   `hotkey`. Override `find_element`, `open_app`, `open_url` if your surface
   supports them.
4. Add `"automation_agent.backends.my_backend:MyBackend"` to
   `DEFAULT_BACKEND_PATHS` in `backends/registry.py`.
5. Add a smoke test in `tests/`.

The mock backend in `automation_agent/backends/mock.py` is the canonical
reference implementation — every method does exactly the minimum to satisfy
the contract.

---

## How to connect a remote desktop

See [`docs/REMOTE_DESKTOP.md`](docs/REMOTE_DESKTOP.md) for the full mapping
table from `Backend` primitives to RDP / VNC / noVNC / SSH. The short
version: implement a `Backend` subclass that opens the remote session in
`setup()`, dispatches primitives over the wire, and closes in `teardown()`.
The executor doesn't care which side of the network the screen lives on.

---

## Limitations and future work

Honest, documented:

1. **OCR is the only fallback for verification on backends without a UI
   tree.** A pixel-hash or template-match verifier is a natural next step
   for visual regressions.
2. **The `RuleBasedPlanner` recognizes a small canonical grammar.** Anything
   it doesn't recognize falls through to the `AnthropicPlanner` (if enabled)
   or a comment-only plan. Production deployment would either expand the
   grammar significantly or commit to LLM planning.
3. **No replay-with-mutation.** `replay` currently pretty-prints the audit
   log; running the same plan from a log is a one-liner away, but is not
   wired up yet because portfolio runs should not silently re-execute.
4. **Single-process executor.** A workflow that wants to coordinate two
   apps simultaneously would need a fan-out coordinator above the executor.
5. **Drag is not supported by the PowerShell backend** — the SendInput
   sequence is fiddly via one-shot `powershell.exe` calls and the right
   answer there is "use pywinauto for that step." This is documented and
   raises `BackendError` clearly.

---

## Why this work sample fits the role

If you're reading this as a hiring manager, here is what I'd ask you to
look for in the code:

- **Real abstractions, not glue.** The `Backend` ABC, the `Plan/Step`
  dataclasses, the `Capability` enum, and the audit-log schema are all
  small enough to fit on one screen and rich enough to support every
  workflow the framework ships with.
- **The executor is one file, ~250 lines, and is the entire control
  loop.** Capability check → safety gate → snapshot → dispatch → verify →
  recover → audit. That's the discipline real RPA needs.
- **Safety is a first-class layer.** Allowlists, blocklists, risk levels,
  dry-run, pluggable confirmation. Not a footnote.
- **Tests run with zero install.** The mock backend covers the executor
  end-to-end. That's how you make automation testable in CI.
- **Observability isn't an afterthought.** JSONL audit, screenshots
  cross-referenced by path, a Markdown + JSON report with a failures
  section. You can hand a report to a non-engineer and they'll know what
  happened.
- **Remote-desktop integration is designed in, not retro-fitted.** The
  `Capability.REMOTE` flag and `REMOTE_DESKTOP.md` document the
  interface surface for VNC / RDP / noVNC / SSH backends.

That combination — explicit abstractions, an honest safety model, an
auditable execution loop, real tests — is what a senior computer-use
engineering role actually needs.

---

## License

MIT. See [`LICENSE`](LICENSE).
