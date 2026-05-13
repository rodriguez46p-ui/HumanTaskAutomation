# Reports

Per-run reports written by the reporter. Two formats:

- `report_<run_id>.md` — human-readable Markdown with summary, step table,
  failures section, embedded safety policy, and environment block.
- `report_<run_id>.json` — same data as a structured JSON object, suitable
  for ingestion into a downstream pipeline.

Both are regenerated from the JSONL audit log; the log is the canonical
source of truth. Reports are gitignored by default.
