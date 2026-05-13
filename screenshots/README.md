# Screenshots

Per-step screenshots written by the executor. Filename pattern:

```
<unix_ts>_<label>_<sha1_prefix>.png
```

The audit log entry that triggered the capture references the path so a
human reviewer can scrub through a run by reading the JSONL chronologically.

Screenshots are gitignored by default. Commit only the ones you want to ship
in a README screenshot section or PR evidence.
