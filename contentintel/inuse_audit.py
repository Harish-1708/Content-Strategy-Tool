"""FOLLOW-UP 41 items 9 and 10 (and the checklist of item 8): STATIC wiring evidence, per feature, read from the repository itself.
For each feature that came from an outside repository (ArcReel's billing ledger and storyboard stage, OpenMontage's scored choice, manifest and quality gates, the Stage A tools ...), the audit says whether
(1) the code that implements it exists, (2) a PRODUCTION module (not a test, not the defining file) calls it, (3) a workflow names it, (4) a test covers it. A feature with code but no production caller is said to be DEFINED ONLY (not in use);
one that is not found is NOT FOUND. It proves wiring, never that a live run used it: that is what the one big test is for, and every line says so. Nothing is changed and nothing is called."""
import re
import sys
from pathlib import Path

# (label, source repo, file that defines it, regex that finds the definition, regex a caller uses, workflow words)
ENTRIES = [
    ("billing ledger: price catalogue of every model", "ArcReel", "contentintel/ai/pricing.py", r"def catalogue\(", r"pricing_mod\.|import pricing", r"contentintel ai\b|contentintel\" \"\$\{args"),
    ("billing ledger: cost reconciled against the price list (5% rule)", "ArcReel", "contentintel/ai/usage.py", r"def reconcile\(", r"usage_mod\.reconcile\(", r"contentintel ai\b|contentintel\" \"\$\{args"),
    ("billing ledger: billing lines printed", "ArcReel", "contentintel/ai/usage.py", r"def billing_lines\(", r"usage_mod\.billing_lines", r"contentintel ai\b|contentintel\" \"\$\{args"),
    ("storyboard stage: board built from a concept", "ArcReel", "contentintel/storyboard.py", r"def build\(", r"SB\.build\(", r"intel --action storyboard"),
    ("storyboard stage: styleframes and contact sheet", "ArcReel", "contentintel/storyboard.py", r"def render_html\(", r"SB\.render_html\(", r"intel --action storyboard"),
    ("scored provider choice (seven weighted dimensions)", "OpenMontage", "contentintel/openmontage.py", r"def choose\(", r"OM\.choose\(", r"contentintel batch3 --action|contentintel ai health"),
    ("scored provider choice: per-candidate score kept for audit", "OpenMontage", "contentintel/openmontage.py", r"def score\(", r"OM\.score\(", r"contentintel ai health"),
    ("pipeline manifest: every step, hash in, hash out", "OpenMontage", "contentintel/openmontage.py", r"class Manifest", r"OM\.Manifest\(", r"contentintel batch3 --action"),
    ("quality gates between steps", "OpenMontage", "contentintel/openmontage.py", r"def quality_gate\(", r"OM\.quality_gate|[^.\w]quality_gate\(", r"contentintel batch3 --action|concat"),
    ("video probe for the gates", "OpenMontage", "contentintel/openmontage.py", r"def probe_video\(", r"OM\.probe_video|[^.\w]probe_video\(", r"contentintel batch3 --action|concat"),
    ("stock footage corpus and search", "OpenMontage", "contentintel/openmontage.py", r"class StockCorpus", r"OM\.StockCorpus|[^.\w]StockCorpus\(", r"contentintel batch3 --action"),
    ("Agent-Reach channels", "Agent-Reach", "contentintel/agent_reach_catalog.py", r"^def |^class ", r"agent_reach_(catalog|public|remote|external)", r"AGENT_REACH|agent.reach"),
    ("Agent-Reach Instagram", "Instagram skill / Agent-Reach", "contentintel/agent_reach_instagram.py", r"^def |^class ", r"agent_reach_instagram", r"AGENT_REACH|agent.reach"),
    ("footage fetch (own channel posts)", "YouTube / Instagram skills", "contentintel/footage_fetch.py", r"^def |^class ", r"footage_fetch", r"contentintel footage|footage_cli"),
    ("free-model gateway", "FreeLLMAPI", "contentintel/ai/gateway.py", r"^def |^class ", r"ai\.gateway|from \.gateway|import gateway|gateway as", r"FreeLLMAPI|freeapi|ai-gateway|ai gateway"),
    ("Scrapling reader", "Scrapling", "contentintel/observatory/scrapling_worker.py", r"^def |^class ", r"scrapling_worker|worker_client", r"scrapling"),
    ("audience voice (what people say, with real engagement)", "last30days (Batch 1)", "contentintel/voice.py", r"def build_plan\(", r"from \. import voice|import voice as|VOICE\.", r"contentintel research-tools|contentintel \"\$\{args|Research tools"),
    ("video facts for each item (views, likes, captions, who posted)", "yt-dlp (Batch 1)", "contentintel/videofetch.py", r"def video_page\(", r"videofetch", r"Research tools|contentintel collect|contentintel \"\$\{args"),
    ("YouTube reader through yt-dlp", "yt-dlp (Batch 1)", "contentintel/ytdlp_youtube.py", r"class YtDlpYouTube", r"ytdlp_youtube", r"Research tools|contentintel observatory|contentintel acceptance|acceptance"),
    ("video pace measured on each saved video (method from ReelMimic, re-written)", "ReelMimic (Batch 1)", "contentintel/pace.py", r"def probe\(", r"PACE\.|import pace|from \. import pace", r"Research tools|contentintel collect|contentintel \"\$\{args"),
    ("motion style read from a video's frames (method from ReelMimic, re-written)", "ReelMimic (Batch 1)", "contentintel/motion_style.py", r"def read_frames\(", r"import motion_style|from \. import motion_style|motion_style as", r"Research tools"),
    ("free-capacity catalogue (data only)", "OmniRoute (Batch 1)", "contentintel/poolcatalog.py", r"def parse\(", r"POOL\.|import poolcatalog|from \. import poolcatalog", r"Research tools"),
    ("OmniRoute as part of the free provider pool (installed by the ai-pool step)", "OmniRoute (Batch 1)", "contentintel/ai/connect.py", r"^def |^class ", r"ai\.connect\b|from \.connect import|from \. import connect\b|from \.ai import connect\b", r"ai-pool"),
    ("licence-safe pictures and sounds", "Openverse (Batch 1)", "contentintel/openverse.py", r"def search\(", r"OPENVERSE\.|import openverse|from \. import openverse|from \.\. import openverse", r"Research tools|contentintel research"),
    ("motion formats from the 703 prompts (data only)", "Opus-5.5 video prompts (Batch 1)", "contentintel/motion_prompts.py", r"def read\(", r"MOTION\.|import motion_prompts|from \. import motion_prompts", r"Research tools|contentintel brief|brief"),
    ("skills registry (Batch 2 skills)", "agent skills repos", "contentintel/skills.py", r"def catalogue\(", r"SK\.catalogue\(", r"contentintel skills|batch2"),
]


def _py_files(root, sub):
    base = Path(root) / sub
    return [p for p in base.rglob("*.py") if "__pycache__" not in p.parts] if base.exists() else []


def audit(root="."):
    """[(label, repo, status, detail)] for every entry, from the files under `root`."""
    root = Path(root)
    prod = _py_files(root, "contentintel")
    tests = _py_files(root, "tests")
    wfs = sorted((root / ".github" / "workflows").glob("*.yml")) if (root / ".github" / "workflows").exists() else []
    texts = {}

    def read(p):
        if p not in texts:
            texts[p] = p.read_text(encoding="utf-8", errors="replace")
        return texts[p]
    out = []
    for label, repo, defined, def_re, call_re, wf_words in ENTRIES:                                    # wf_words is a regex over the workflow text
        dpath = root / defined
        if not dpath.exists() or not re.search(def_re, read(dpath), re.M):
            out.append((label, repo, "NOT FOUND", f"the code is not in {defined}"))
            continue
        callers = sorted(str(p.relative_to(root)) for p in prod if p != dpath and p.name != "inuse_audit.py" and re.search(call_re, read(p)))
        wf = sorted(w.name for w in wfs if re.search(wf_words, read(w), re.I))
        covered = sorted(str(p.relative_to(root)) for p in tests if re.search(call_re, read(p)))
        if callers or wf:
            status = "IN USE (wired)" if callers else "IN USE (workflow only)"
            detail = f"defined in {defined}; called by {', '.join(callers[:4]) or 'no other module'}{' ...' if len(callers) > 4 else ''}; workflow(s): {', '.join(wf[:4]) or 'none name it'}; tests: {len(covered)} file(s)"
        else:
            status = "DEFINED ONLY (no production caller, no workflow)"
            detail = f"defined in {defined}; nothing else in the repository calls it, so it is not in use: mark it Not connected or wire it; tests: {len(covered)} file(s)"
        out.append((label, repo, status, detail))
    return out


def lane_audit(root="."):
    """FOLLOW-UP 41 item 17: per AI lane in ai_lanes.yaml, where Claude stands: LAST (a fallback only, after the free pool), LEADS (claude_leads: set on purpose for strategy lanes), IN THE CHAIN at a position (a flag), or NO FALLBACK (the task is deferred when the pool cannot answer).
    [(lane, state, free routes)] read from the file; nothing is called. The measured order inside each chain is the daily Provider health job's to write (ai_rankings.json), never set by hand here."""
    import yaml
    p = Path(root) / "ai_lanes.yaml"
    if not p.exists():
        return []
    data = yaml.safe_load(p.read_text(encoding="utf-8")) or {}
    out = []
    for name, lane in sorted((data.get("lanes") or {}).items()):
        chain = [r.get("provider", "") for r in (lane.get("chain") or []) if isinstance(r, dict)]
        free = [c for c in chain if c != "claude"]
        pos = [i for i, c in enumerate(chain) if c == "claude"]
        if lane.get("claude_leads"):
            state = "Claude LEADS on purpose (claude_leads: true)"
        elif pos and pos[0] != len(chain) - 1:
            state = f"Claude is IN THE CHAIN at position {pos[0] + 1} of {len(chain)} (not last: a flag)"
        elif pos:
            state = "Claude is LAST in the chain (after the free routes)"
        elif lane.get("claude_fallback"):
            state = "Claude is the LAST fallback (claude_fallback: true) after the free routes"
        else:
            state = "NO Claude fallback in the lane itself (claude_fallback is not set; a caller's own job client may still add Claude last, which this file cannot show)"
        out.append((name, state, len(free)))
    return out


def lane_lines(root="."):
    rows = lane_audit(root)
    if not rows:
        return ["ai lanes audit: ai_lanes.yaml not found (explicit)"]
    out = ["ai lanes audit (from ai_lanes.yaml; the measured order inside each chain is written by the daily Provider health job, never by hand; Claude last unless the lane says otherwise):"]
    out += [f"  {name}: {n} free route(s); {state}" for name, state, n in rows]
    flagged = [r for r in rows if "IN THE CHAIN" in r[1]]
    out.append(f"ai lanes audit: {len(rows)} lane(s): {sum(1 for r in rows if 'LAST' in r[1])} with Claude last, {sum(1 for r in rows if 'LEADS' in r[1])} where Claude leads on purpose, {sum(1 for r in rows if r[1].startswith('NO '))} without a Claude fallback, {len(flagged)} flagged")
    return out


def lines(root="."):
    rows = audit(root)
    out = ["in-use audit (static wiring evidence from the repository files: it proves the code is called and named by a workflow, not that a live run used it; that is the big test):"]
    for label, repo, status, detail in rows:
        out.append(f"  {repo}: {label}: {status}: {detail}")
    n_use = sum(1 for r in rows if r[2].startswith("IN USE"))
    out.append(f"in-use audit: {n_use} of {len(rows)} feature(s) wired, {sum(1 for r in rows if r[2].startswith('DEFINED'))} defined only, {sum(1 for r in rows if r[2] == 'NOT FOUND')} not found")
    return out


def main(argv=None):
    rows = audit(".")
    print("\n".join(lines(".") + lane_lines(".")))
    try:                                                                                               # ANSWERS-21: every guard, its class and its default, where the run's switches are listed
        from . import guards
        print(guards.summary_line())
    except Exception as exc:                                                                           # noqa: BLE001 - the guard line never stops the audit
        print(f"guards: the guard list could not be printed ({exc.__class__.__name__}: {str(exc)[:120]})")
    return 0 if all(r[2].startswith("IN USE") for r in rows) and not any("IN THE CHAIN" in r[1] for r in lane_audit(".")) else 1


if __name__ == "__main__":
    sys.exit(main())
