# Architecture

The framework is six layers, each one replaceable in isolation.

```
            +----------------------+
            |  CLI / SDK entry     |    cli.py / __main__.py
            +-----------+----------+
                        |
                        v
            +----------------------+
            |  Planner             |    planner.py
            |  (NL or YAML -> Plan)|    RuleBasedPlanner, AnthropicPlanner, WorkflowLoader
            +-----------+----------+
                        |
                        v
            +----------------------+
            |  Safety evaluator    |    safety.py
            |  (allowlist/dry-run) |    SafetyPolicy + SafetyEvaluator
            +-----------+----------+
                        |
                        v
            +----------------------+
            |  Executor            |    executor.py
            |  (orchestration loop)|    capability check -> dispatch -> verify -> recover
            +---+--------------+---+
                |              |
                v              v
       +---------------+  +-----------------+
       |  Backend ABC  |  |  Perception     |    perception.py
       |  + registry   |  |  screenshot/OCR |
       +-------+-------+  +-----------------+
               |
        +------+------+-------+-------+--------+
        v             v       v       v        v
    playwright   pywinauto  pyautogui  powershell  mock
                                  (backends/*.py)
                |
                v
        +-----------------+
        |  Audit log      |    audit.py
        |  (JSONL)        |    AuditLog.write / iter_entries / summarize
        +-----------------+
                |
                v
        +-----------------+
        |  Reporter       |    report.py
        |  (JSON + MD)    |
        +-----------------+
```

## Data model

Three small dataclasses define the contract from planner through report:

- **`Plan`** — title, description, ordered list of `Step`s, optional
  `require_backend`, planner notes.
- **`Step`** — name, action, params, optional selector target, optional verify
  clause, retries, risk level (`safe` / `moderate` / `high`).
- **`AuditEntry`** — append-only JSONL record per observation/action/result.

## Control flow per step

1. **Preflight (capability)**. Executor compares
   `Step.required_capabilities()` to `Backend.capabilities`. If the backend
   is missing what the step needs, the step is *skipped* (not failed) and an
   audit entry explains why.
2. **Preflight (safety)**. `SafetyEvaluator.evaluate(step)` checks app /
   URL allow-and-blocklists, the destructive-actions flag, and (above
   threshold) calls the operator-confirmation function. Dry-run mode short-
   circuits to skip + record.
3. **Snapshot before** (optional, off by default to keep logs cheap).
4. **Dispatch**. The executor maps the action name to a backend primitive
   and runs it.
5. **Verify**. If the step carries a `verify` clause, run it (currently
   OCR-based `text` checks; pixel/element-exists are obvious additions).
6. **Recover on failure**. Bounded exponential backoff plus a screen-
   signature check — if the screen hasn't changed between attempts, the
   executor stops retrying and records the stall in the audit log instead
   of spinning until exhaustion.
7. **Snapshot after** (on by default).
8. **Audit**. Every transition (preflight, act, retry, recover, report)
   writes a JSONL entry. The log is the canonical source of truth.

## Extending the framework

- **New backend** — implement `Backend`, register in `DEFAULT_BACKEND_PATHS`.
- **New action** — add a branch in `Executor._dispatch` and update the
  capability map in `Step.required_capabilities`.
- **New planner** — subclass `Planner.plan(instruction) -> Plan`. The CLI's
  `--planner` flag is a place to wire it in.
- **New verifier** — extend `Executor._verify` to handle additional clauses
  inside the step's `verify` dict.
