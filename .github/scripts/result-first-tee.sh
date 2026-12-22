#!/usr/bin/env bash
# FOLLOW-UP 57: RESULT FIRST. A drop-in for `tee -a "$GITHUB_STEP_SUMMARY"`: the run's own lines still stream to the job log as they happen, and when the step's output ends the
# summary gets a short "RESULT (read this first)" block (the lines that say how it went: outcomes, counts, failures, limits, the route table) ABOVE the full log. It never fails a step:
# its own exit code is always 0 (the step's verdict is the command's, read with PIPESTATUS).
log="$(mktemp 2>/dev/null || echo /tmp/rf-$$.log)"
tee "$log"
if [ -n "${GITHUB_STEP_SUMMARY:-}" ]; then
  {
    echo "RESULT (read this first):"
    { { grep -aE '^RESULT reviews ' "$log" 2>/dev/null; grep -aE '(^|[^A-Za-z])(ERROR|FAILED|FAIL|NOTHING|ADDED|KEPT|REJECTED|TIME LIMIT|STOPPED|CAP|RESULT|SUMMARY|route table|duplicate judge|UNCLASSIFIED)([^A-Za-z]|$)|=[0-9]+' "$log" 2>/dev/null | grep -avE '^RESULT reviews |claimed_total=[0-9]+, browser_checked='; } | head -12; } || true          # UPDATE 127 (v74, Reviews #26): the one-line RESULT of each brand comes first; the per-product accounting lines of Reviews end in 'tolerance=0', which the =[0-9]+ pattern reads as a count, and 17 of them filled the whole block (they stay in the full log below)
    if [ ! -s "$log" ]; then echo "(this step printed nothing)"; fi
    # FOLLOW-UP 59: the EVIDENCE lines of the wired features, collected in one place so they are never lost in a long log (each is printed by the code that does the work)
    ev="$(grep -aiE 'known before any Apify|skipped before spend|yield ledger|yield throttle|^embeddings:|^canon:|CANON STATE|catalogue archive|PUSHED SHA|DEFAULT RULES|gap matrix|inspiration scout: (lanes|angle novelty|scout schema)|route reconcile|cost per kept|method chosen|header proof|columns proof|methods tab proof|voice cookie reader|BRAND\/SOURCE GUARD|FOREIGN SOURCE|ZERO CAUSE|inspiration parallel proof|CATCH MAP TIMESTAMP|CATCH MAP VERDICT|engine installed|engine NOT installed|wrong-brand monitor SUMMARY|CONFIG AUDIT RESULT|photo-trial: |video-trial: |generation lane|generation made|generation: |picture hash \(duplicate layer 3|apify fallback values|voice cookie route|Idea Bank decisions read live|Idea Bank decisions NOT read live|apify pacing|apify pool reconcile|OPTIONAL STEP|compare vs previous|BRAND ROSTER|yield throttle (LIFT|SUSPENDED)' "$log" 2>/dev/null | head -30)" || true
    if [ -n "$ev" ]; then echo "EVIDENCE (the wired features of this run):"; echo "$ev"; fi
    echo "----- full log -----"
    cat "$log"
  } >> "$GITHUB_STEP_SUMMARY" 2>/dev/null || true
fi
rm -f "$log" 2>/dev/null || true
exit 0
