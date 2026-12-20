#!/usr/bin/env bash
# FOLLOW-UP 70 item 11: ONE shared install of the page-reading engines the chain [agent_browser, lightpanda, chrome] (bakeoff.yaml) can reach, so a workflow that reads a page does not meet "exit 127 (not found)".
# Each install is tried on its own; a failed one is SAID and the chain goes on to the next engine (Chrome stays the automatic fallback). Telemetry is switched off for Lightpanda. No secret is used or printed.
mkdir -p "$HOME/bin"
if npm install -g agent-browser >/dev/null 2>&1 && agent-browser install --with-deps >/dev/null 2>&1; then echo "engine installed: agent-browser"; else echo "engine NOT installed: agent-browser (the chain goes on to the next engine)"; fi
if curl -fsSL -o "$HOME/bin/lightpanda" https://github.com/lightpanda-io/browser/releases/download/nightly/lightpanda-x86_64-linux && chmod a+x "$HOME/bin/lightpanda"; then echo "engine installed: lightpanda"; else echo "engine NOT installed: lightpanda (the chain goes on to the next engine)"; fi
echo "$HOME/bin" >> "${GITHUB_PATH:-/dev/null}"
echo "LIGHTPANDA_DISABLE_TELEMETRY=true" >> "${GITHUB_ENV:-/dev/null}"
if python -m pip install -q playwright >/dev/null 2>&1 && python -m playwright install --with-deps chromium >/dev/null 2>&1; then echo "engine installed: chrome (playwright)"; else echo "engine NOT installed: chrome (playwright; the Scrapling reader may still answer)"; fi
exit 0
