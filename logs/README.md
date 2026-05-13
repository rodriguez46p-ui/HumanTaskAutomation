# Audit logs

Append-only JSONL files produced by `automation-agent`. One run per file,
named `run_<run_id>.jsonl`.

Each line is one observation, action, retry, or outcome — timestamp, phase,
status, step index, action, params, elapsed_ms, optional error, optional
screenshot path. The log is the canonical source of truth for the final
report; the report is regenerated from it.

To pretty-print a run:

```bash
automation-agent replay logs/run_<run_id>.jsonl
```

Logs are gitignored by default; commit only when you want to share a
specific run as evidence.
