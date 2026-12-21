# FOLLOW-UP 71 item 13: qapi ARGS... = gh api ARGS..., but a FAILED call is never silent: it is counted in $RUNNER_TEMP/qw/apifail.txt with its reason, so a step that could not read the queue
# says PARTLY (the queue could not be read) instead of printing a green "no run waiting". It always returns 0 so the caller's own logic runs; the caller reads api_failures.
# FOLLOW-UP 73 item 13: each STEP names its own failure file in QW_FAIL (apifail-list.txt, apifail-stall.txt, apifail-restart.txt), so one step's failed call is never counted against another step's verdict. Without QW_FAIL the old shared file is used.
qw_fail_file() { printf '%s' "${QW_FAIL:-${RUNNER_TEMP:-/tmp}/qw/apifail.txt}"; }
qapi() {
  local out rc
  mkdir -p "${RUNNER_TEMP:-/tmp}/qw"
  out="$(gh api "$@" 2>"${RUNNER_TEMP:-/tmp}/qw/qapi.err")"; rc=$?
  if [ "$rc" -ne 0 ]; then
    echo "gh api ${1:-} failed (exit $rc): $(head -c 140 "${RUNNER_TEMP:-/tmp}/qw/qapi.err" | tr '\n' ' ')" >> "$(qw_fail_file)"
    return 0
  fi
  [ -n "$out" ] && printf '%s\n' "$out"
  return 0
}
# api_failures: the number of failed calls so far (0 when none).
api_failures() { [ -s "$(qw_fail_file)" ] && grep -c . "$(qw_fail_file)" || echo 0; }
api_partly_line() { local n; n="$(api_failures)"; [ "$n" != "0" ] && echo "PARTLY: $n GitHub API call(s) failed, so the queue could NOT be read in full: this is NOT 'no run waiting' / 'no run lost'. First failure: $(head -1 "$(qw_fail_file)")"; return 0; }
