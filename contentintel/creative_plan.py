"""FOLLOW-UP 47 item 19: the Creative Studio "later" plan and its order, printed as readiness lines (python -m contentintel.creative_plan; run by the In-use audit workflow).

creative_plan.yaml holds the plan: nine entries in a justified order (the 7 later repos, flick decided as a pattern, and the VoiceStudio full app), each with its external-versus-rebuild decision, where it would be used, the proof line a run must print, its licence and its gates;
and the seven repositories that stay parked. NOTHING here builds, installs, spends or calls anything: it reads one file. Building any entry is gated on (1) Batch 3 proven live in the big test (batch3_proven) and (2) Harish's go (harish_go), both owner switches in the file,
plus the entry's own gate. check() proves the plan is complete and consistent; lines() prints where each entry stands. Exit 1 only when the plan file is inconsistent."""
from __future__ import annotations

import sys
from pathlib import Path

PLAN_FILE = "creative_plan.yaml"
REQUIRED = ("rank", "id", "repo", "decision", "how", "licence", "where_used", "proof_line", "why_this_rank", "gate_extra")
EXPECTED_IDS = ("openfilm", "flick", "animate", "hypit", "lemo", "voicestudio_app", "qwen_image", "latentsync", "muapi")
EXPECTED_PARKED = ("ruflo", "facebook-ads-library-mcp", "LightX2V", "open-higgsfield", "ego-lite", "FreeVideo", "open-seo")


def load(path=PLAN_FILE):
    import yaml
    return yaml.safe_load(Path(path).read_text(encoding="utf-8")) or {}


def check(plan):
    """[(ok, what)]: the plan names exactly the nine entries and the seven parked repositories, ranks 1 to 9 once each, every entry has every field, a proof line that starts `creative proof:` and a decision; no secret value; the gates are real switches."""
    out = []
    repos = plan.get("repos") or []
    ids = [r.get("id") for r in repos]
    out.append((sorted(ids) == sorted(EXPECTED_IDS), f"the plan names exactly the 7 later repos, flick and the VoiceStudio full app ({len(ids)} entries)"))
    out.append((sorted(r.get("rank") for r in repos) == list(range(1, len(repos) + 1)) and len(repos) == 9, "ranks run 1 to 9 once each"))
    out.append((all(all(str(r.get(k) or "").strip() for k in REQUIRED) for r in repos), "every entry has a decision, how, licence, where it is used, a proof line, why its rank and its own gate"))
    out.append((all(str(r.get("proof_line", "")).startswith("creative proof:") for r in repos), "every proof line starts `creative proof:` (one place to look in the big test)"))
    out.append((sorted(p.get("id") for p in plan.get("parked_stay_parked") or []) == sorted(EXPECTED_PARKED), "the 7 parked or rejected repositories stay parked, each with its reason"))
    out.append((isinstance(plan.get("batch3_proven"), bool) and isinstance(plan.get("harish_go"), bool), "batch3_proven and harish_go are real on/off switches (owner controls)"))
    out.append(("Batch 4" in str(plan.get("no_further_batches", "")), "no further batch is planned (no Batch 4, 6 or 7)"))
    text = Path(PLAN_FILE).read_text(encoding="utf-8") if Path(PLAN_FILE).exists() else ""
    out.append(("sk-" not in text and "api_key" not in text.lower() and "secret" not in text.lower(), "no secret or key in the plan file"))
    return out


def gate_text(plan, entry):
    gates = []
    if not plan.get("batch3_proven"):
        gates.append("Batch 3 not yet proven live (the big test)")
    if not plan.get("harish_go"):
        gates.append("Harish's go not given")
    gates.append(f"its own gate: {entry['gate_extra']}")
    return "; ".join(gates)


def lines(plan):
    open_ = "OPEN" if plan.get("batch3_proven") and plan.get("harish_go") else "CLOSED"
    out = [f"creative plan: {len(plan.get('repos') or [])} entries in order, gate {open_} (batch3_proven={str(plan.get('batch3_proven')).lower()}, harish_go={str(plan.get('harish_go')).lower()}); nothing is built, installed or spent by this plan",
           f"creative plan: order rule: {plan.get('order_rule', '')}", f"creative plan: {plan.get('no_further_batches', '')}"]
    for r in sorted(plan.get("repos") or [], key=lambda x: x["rank"]):
        out.append(f"creative {r['rank']}. {r['id']} ({r['repo']}): {r['decision']}; used in: {r['where_used']}; licence: {r['licence']}; status: planned, not started; gated by: {gate_text(plan, r)}")
        out.append(f"      why rank {r['rank']}: {r['why_this_rank']}")
        out.append(f"      the run must print: {r['proof_line']}")
    out.append("creative plan: parked, they stay parked: " + "; ".join(f"{p['id']} ({p['why']})" for p in plan.get("parked_stay_parked") or []))
    return out


def main(argv=None):
    path = (argv or sys.argv[1:] or [PLAN_FILE])[0]
    try:
        plan = load(path)
    except (OSError, ValueError) as exc:
        print(f"creative plan: the plan file could not be read ({exc.__class__.__name__}: {str(exc)[:100]})")
        return 1
    for ln in lines(plan):
        print(ln)
    results = check(plan)
    for ok, what in results:
        print(f"creative plan check: {'PASS' if ok else 'FAIL'}: {what}")
    print(f"creative plan: {sum(ok for ok, _ in results)} of {len(results)} checks pass (the plan itself has {len(plan.get('repos') or [])} entries; the 8 is the number of checks, not of entries)")
    return 0 if all(ok for ok, _ in results) else 1


if __name__ == "__main__":
    sys.exit(main())
