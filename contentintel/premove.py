"""FOLLOW-UP 41 item 8: the Phase 2 PRE-MOVE check. Everything that can be proven BEFORE Harish says "move", read from the repository files, with no Google or Cloudflare call, no card, no secret and no change.
Prints, per check, PASS or FAIL with the file it looked at; then exactly what only the switch-on can prove, and the switch-on steps with the SECRET NAMES only (never a value). The live move itself stays gated on Harish saying "move"."""
import json
import re
import sys
from pathlib import Path

SECRET_NAMES = ("WRITE_API_TOKEN", "GOOGLE_SERVICE_ACCOUNT_JSON")                   # name-only; the optional KV namespace is bound as LOCKS
ONLY_SWITCH_ON = (
    "that the Worker deploys on Cloudflare's free plan from this repository (no card)",
    "that the service account can append to each brand's Decisions tab (the tab must exist)",
    "the first real write from the page, read back through /read",
    "that /healthz on the deployed Worker reports token_configured true",
)
SWITCH_ON_STEPS = (
    "Cloudflare dashboard > Workers & Pages > create a Worker from this repository (root cloudflare-worker), free plan, no card",
    "add the secrets WRITE_API_TOKEN (24+ random characters, at least 10 different) and GOOGLE_SERVICE_ACCOUNT_JSON (the key the Sheets sync already uses) in the dashboard; optional free KV namespace bound as LOCKS",
    "the brand sheet ids come from sheets.generated.json (built from sheets.yaml); SHEETS_JSON stays an optional override only",
    "Cloudflare Pages > create a project from this repository, build output directory platform-site; set ALLOWED_ORIGIN on the Worker to the Pages address",
    "open /healthz, write one decision from the page and read it back",
)


def checks(root="."):
    """[(name, ok, detail)] from the files under `root`."""
    root = Path(root)

    def text(rel):
        p = root / rel
        return p.read_text(encoding="utf-8", errors="replace") if p.exists() else None
    out = []
    worker = text("cloudflare-worker/worker.js")
    out.append(("Worker present with /healthz, /read and a write route", bool(worker) and all(x in worker for x in ('"/healthz"', '"/read"', "ACTIONS")), "cloudflare-worker/worker.js"))
    out.append(("Worker refuses a weak token (24+ characters, 10+ different)", bool(worker) and "token.length < 24" in worker and "size < 10" in worker, "cloudflare-worker/worker.js"))
    out.append(("Worker lock-out works without KV and says so (per instance) and is shared when KV LOCKS is bound", bool(worker) and "env.LOCKS" in worker and "per instance" in worker, "cloudflare-worker/worker.js"))
    wr = text("cloudflare-worker/wrangler.toml")
    out.append(("wrangler.toml names the secrets and holds no secret value", bool(wr) and all(n in wr for n in SECRET_NAMES) and not re.search(r"BEGIN (RSA |EC )?PRIVATE KEY|\"private_key\"", wr), "cloudflare-worker/wrangler.toml"))
    gen = text("cloudflare-worker/sheets.generated.json")
    try:
        ids = json.loads(gen) if gen else None
    except ValueError:
        ids = None
    out.append(("brand sheet ids come from one generated file", isinstance(ids, dict) and bool(ids) and all(isinstance(v, str) and v for v in ids.values()), "cloudflare-worker/sheets.generated.json"))
    out.append(("generator that writes them from sheets.yaml", bool(text("cloudflare-worker/build-sheets.py")) and bool(text("sheets.yaml")), "cloudflare-worker/build-sheets.py"))
    out.append(("Pages front end exists (read view and decision/controls forms)", bool(text("platform-site/index.html")), "platform-site/index.html"))
    out.append(("no-card route is the primary one in the docs", "Recommendation: the Worker" in (text("docs/platform/cloudflare-google-cloud.md") or "") and "None" in (text("docs/platform/cloudflare-google-cloud.md") or ""), "docs/platform/cloudflare-google-cloud.md"))
    out.append(("Cloud Run variant kept, marked as the one that needs a card", "needs a Google Cloud billing account" in (text("docs/platform/cloudflare-google-cloud.md") or "") and bool(text("cloudrun/write-api/server.py")), "cloudrun/write-api/server.py"))
    out.append(("tests against a real generated key signature (node) are in the repository", bool(text("tests/fixtures/cf_worker_test.mjs")) and bool(text("tests/test_cloudflare_worker.py")), "tests/fixtures/cf_worker_test.mjs"))
    out.append(("controls written by the page are read back by the Sheets sync (read side)", "def _read_controls(" in (text("contentintel/sheets.py") or "") and "apply_sheet_controls" in (text("contentintel/sheets.py") or ""), "contentintel/sheets.py"))
    return out


def lines(root="."):
    rows = checks(root)
    out = ["pre-move check (Phase 2; static, from the repository files; no Google or Cloudflare call, no card, no secret, nothing moved; the live move waits for Harish saying \"move\"):"]
    for name, ok, where in rows:
        out.append(f"  {'PASS' if ok else 'FAIL'}: {name} ({where})")
    out.append(f"pre-move check: {sum(1 for r in rows if r[1])} of {len(rows)} pass")
    out.append("only the switch-on can prove: " + "; ".join(ONLY_SWITCH_ON))
    out.append("switch-on steps (secret NAMES only: " + ", ".join(SECRET_NAMES) + "; optional KV LOCKS; none is needed or asked now):")
    out += [f"  {i}. {s}" for i, s in enumerate(SWITCH_ON_STEPS, 1)]
    return out


def main(argv=None):
    print("\n".join(lines(".")))
    return 0 if all(ok for _n, ok, _w in checks(".")) else 1


if __name__ == "__main__":
    sys.exit(main())
