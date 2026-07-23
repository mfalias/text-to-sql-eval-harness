# Evidence

Run records backing the claims in `docs/`. Committed deliberately, so the
numbers can be re-derived rather than taken on trust — the same reason project
1 committed its per-slice validation data.

| file | backs |
|---|---|
| `parity-parity-full.json` | primary parity, 220/220 (`docs/parity.md`) |
| `parity-parity-mini.json` | secondary parity, 500/500 |
| `gold-runtime-sweep.json` | the 2 benchmark-ceiling tasks (`corpus-manifest/benchmark-ceiling.json`) |

These contain **metadata only** — task ids, scores, timings, reasons. No SQL
text, so nothing here redistributes the CC BY-SA corpus. `runs/` stays
gitignored: agent traces will hold full prompts and model responses.

Regenerate with `make parity` and `scripts/sweep_gold_runtime.py`.
