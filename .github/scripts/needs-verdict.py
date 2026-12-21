#!/usr/bin/env python3
"""FOLLOW-UP 72 item 15 / 73 item 15: a job that is SKIPPED because the job it needs failed never runs a step, so it can never print its own RESULT line (its own 'Result guard' never starts). This script runs in a closing job that
waits for every job of the workflow (if: always()) and reads the `needs` context (NEEDS_JSON). It names every job that failed or was cancelled, and every job that was skipped BECAUSE a job it depends on failed or was cancelled
(a skip by design, or one that does not depend on a failed job, is not blamed on it). The dependencies are read from the workflow file itself (WORKFLOW_FILE, or the file named by GITHUB_WORKFLOW_REF), transitively; when the file cannot be read
the blame is NOT narrowed and the line says so. An EMPTY or missing NEEDS_JSON is a failure: a closing check that read nothing proves nothing. Exit 1 when anything is named, so the run cannot end green over it."""
import json
import os
import sys


def _needs_map():
    """{job: [jobs it needs]} from the workflow file, or None when it cannot be read."""
    path = os.environ.get("WORKFLOW_FILE") or ""
    if not path:
        ref = os.environ.get("GITHUB_WORKFLOW_REF") or ""
        if "/.github/" in ref:
            path = ".github/" + ref.split("/.github/", 1)[1].split("@", 1)[0]
    try:
        import yaml
        doc = yaml.safe_load(open(path, encoding="utf-8"))
        jobs = doc["jobs"]
    except Exception:                                                                    # noqa: BLE001 - no file, no yaml, no jobs: the blame is not narrowed
        return None
    out = {}
    for name, job in jobs.items():
        need = (job or {}).get("needs") or []
        out[str(name)] = [need] if isinstance(need, str) else [str(n) for n in need]
    return out


def _upstream(job, deps):
    seen, todo = set(), list(deps.get(job, []))
    while todo:
        j = todo.pop()
        if j not in seen:
            seen.add(j)
            todo.extend(deps.get(j, []))
    return seen


raw = os.environ.get("NEEDS_JSON")
try:
    needs = json.loads(raw) if raw and raw.strip() else None
except ValueError:
    needs = None
if not isinstance(needs, dict) or not needs:
    print("RESULT: PARTLY: the closing job read NO job results (NEEDS_JSON is empty, missing or not valid): it proves nothing, so this run is not a pass")
    sys.exit(1)

results = {name: (v.get("result") if isinstance(v, dict) else None) for name, v in needs.items()}
failed = sorted(n for n, r in results.items() if r in ("failure", "cancelled"))
skipped = sorted(n for n, r in results.items() if r == "skipped")
deps = _needs_map()
lines = []
for n in failed:
    lines.append(f"RESULT: job {n} ended {results[n]}, NOT the expected result (its own log above names the step)")
for n in skipped:
    if not failed:
        continue
    if deps is None or n not in deps:                                                    # FOLLOW-UP 76: a job this workflow file does not name (or no file) cannot be narrowed: blame every failed job rather than say nothing
        blamed = failed
        note = " (the blame is NOT narrowed: the workflow file could not be read here, or does not name this job)"
    else:
        up = _upstream(n, deps)
        blamed = [f for f in failed if f in up]
        note = ""
        if not blamed:
            continue                                                                     # skipped, and not downstream of any failed job: a skip by its own condition, not blamed on a failure
    lines.append(f"RESULT: job {n} was SKIPPED because job {', '.join(blamed)} ended {', '.join(sorted({results[f] for f in blamed}))}: it never ran, so nothing it should have done was done and nothing here is a pass{note}")
print("closing check: " + ", ".join(f"{n}={r}" for n, r in sorted(results.items())))
for line in lines:
    print(line)
if not lines:
    print("closing check: every job ended success or was skipped by design (no job failed)")
sys.exit(1 if lines else 0)
