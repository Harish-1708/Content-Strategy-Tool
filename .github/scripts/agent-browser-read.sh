#!/usr/bin/env bash
# FOLLOW-UP 62 item 1 (Engine #47: 'No active page. Use "open" to navigate to a page first (no_active_page)'): agent-browser's get/eval commands only work AFTER a page is open.
# The old command was `agent-browser open URL >/dev/null && agent-browser get html html`: an `open` that returned before the page was ready (or died quietly) left the next command with no active page.
# This script: (1) opens the page and CHECKS that open worked, retrying once; (2) waits for the page to settle (best effort); (3) reads the html; (4) if that read says there is no active page, opens AGAIN and reads
# with a script evaluation of the page's own html; (5) prints each step's failure to stderr so the engine proof can quote it; (6) closes the browser. Prints only the html on stdout.
url="$1"
log() { echo "agent-browser-read: $*" >&2; }
open_page() {
  out=$(agent-browser open "$url" 2>&1); code=$?
  if [ $code -ne 0 ] || echo "$out" | grep -qi "no active page\|^error"; then log "open failed (exit $code): $(echo "$out" | head -c 160)"; return 1; fi
  return 0
}
open_page || { sleep 1; open_page; } || { log "no_active_page: the page could not be opened"; exit 3; }
agent-browser wait --load networkidle >/dev/null 2>&1 || sleep 2
html=$(agent-browser get html html 2>&1); code=$?
if [ $code -ne 0 ] || echo "$html" | grep -qi "no active page"; then
  log "get html answered '$(echo "$html" | head -c 100)': opening the page again, then reading with eval"
  open_page || { log "no_active_page: the page did not open the second time"; exit 3; }
  agent-browser wait --load networkidle >/dev/null 2>&1 || sleep 2
  how="eval"
  html=$(agent-browser eval "document.documentElement.outerHTML" 2>&1); code=$?
  if [ $code -ne 0 ] || echo "$html" | grep -qi "no active page"; then log "no_active_page: eval answered '$(echo "$html" | head -c 100)'"; agent-browser close >/dev/null 2>&1; exit 3; fi
fi
agent-browser close >/dev/null 2>&1
log "PROOF opened=yes read=${how:-get html} bytes=${#html}"
printf '%s' "$html"
