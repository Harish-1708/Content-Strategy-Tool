#!/usr/bin/env python3
"""FOLLOW-UP 72 item 15: a job that is SKIPPED because the job it needs failed never runs a step, so it can never print its own RESULT line (its own 'Result guard' never starts). This script runs in a closing job that
waits for every job of the workflow (if: always()) and reads the `needs` context (NEEDS_JSON). It names every job that failed or was cancelled, and every job that was skipped WHILE another job failed or was cancelled
(a skip by design, with no failure anywhere, is not reported). Exit 1 when anything is named, so the run cannot end green over it."""
import json
import os
import sys

try:
    needs = json.loads(os.environ.get("NEEDS_JSON") or "{}")
except ValueError:
    print("RESULT: PARTLY: the closing job could not read the results of the other jobs (NEEDS_JSON is not valid): nothing here is a pass")
    sys.exit(1)

results = {name: (v.get("result") if isinstance(v, dict) else None) for name, v in needs.items()}
failed = sorted(n for n, r in results.items() if r in ("failure", "cancelled"))
skipped = sorted(n for n, r in results.items() if r == "skipped")
lines = []
for n in failed:
    lines.append(f"RESULT: job {n} ended {results[n]}, NOT the expected result (its own log above names the step)")
if failed:
    for n in skipped:
        lines.append(f"RESULT: job {n} was SKIPPED because job {', '.join(failed)} ended {', '.join(sorted({results[f] for f in failed}))}: it never ran, so nothing it should have done was done and nothing here is a pass")
print("closing check: " + ", ".join(f"{n}={r}" for n, r in sorted(results.items())))
for line in lines:
    print(line)
if not lines:
    print("closing check: every job ended success or was skipped by design (no job failed)")
sys.exit(1 if lines else 0)
