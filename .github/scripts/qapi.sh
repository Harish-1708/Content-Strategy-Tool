# FOLLOW-UP 71 item 13: qapi ARGS... = gh api ARGS..., but a FAILED call is never silent: it is counted in $RUNNER_TEMP/qw/apifail.txt with its reason, so a step that could not read the queue
# says PARTLY (the queue could not be read) instead of printing a green "no run waiting". It always returns 0 so the caller's own logic runs; the caller reads api_failures.
qapi() {
  local out rc
  mkdir -p "${RUNNER_TEMP:-/tmp}/qw"
  out="$(gh api "$@" 2>"${RUNNER_TEMP:-/tmp}/qw/qapi.err")"; rc=$?
  if [ "$rc" -ne 0 ]; then
    echo "gh api ${1:-} failed (exit $rc): $(head -c 140 "${RUNNER_TEMP:-/tmp}/qw/qapi.err" | tr '\n' ' ')" >> "${RUNNER_TEMP:-/tmp}/qw/apifail.txt"
    return 0
  fi
  [ -n "$out" ] && printf '%s\n' "$out"
  return 0
}
# api_failures: the number of failed calls so far (0 when none).
api_failures() { [ -s "${RUNNER_TEMP:-/tmp}/qw/apifail.txt" ] && grep -c . "${RUNNER_TEMP:-/tmp}/qw/apifail.txt" || echo 0; }
api_partly_line() { local n; n="$(api_failures)"; [ "$n" != "0" ] && echo "PARTLY: $n GitHub API call(s) failed, so the queue could NOT be read in full: this is NOT 'no run waiting' / 'no run lost'. First failure: $(head -1 "${RUNNER_TEMP:-/tmp}/qw/apifail.txt")"; return 0; }
