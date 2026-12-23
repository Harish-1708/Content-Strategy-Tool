#!/usr/bin/env bash
# FOLLOW-UP 70 item 11: ONE shared install of the page-reading engines the chain [agent_browser, lightpanda, chrome] (bakeoff.yaml) can reach, so a workflow that reads a page does not meet "exit 127 (not found)".
# Each install is tried on its own; a failed one is SAID and the chain goes on to the next engine (Chrome stays the automatic fallback). Telemetry is switched off for Lightpanda. No secret is used or printed.
# AUDIT-FIX W15: the engines stay at their newest release (the owner's choice), but each install runs WITHOUT the job's secrets (scrub-env.sh), and the version that was really installed is printed.
mkdir -p "$HOME/bin"
scrub="$(cd "$(dirname "$0")" && pwd)/scrub-env.sh"
if bash "$scrub" npm install -g agent-browser >/dev/null 2>&1 && bash "$scrub" agent-browser install --with-deps >/dev/null 2>&1; then echo "engine installed: agent-browser"; else echo "engine NOT installed: agent-browser (the chain goes on to the next engine)"; fi
if bash "$scrub" curl -fsSL -o "$HOME/bin/lightpanda" https://github.com/lightpanda-io/browser/releases/download/nightly/lightpanda-x86_64-linux && chmod a+x "$HOME/bin/lightpanda"; then echo "engine installed: lightpanda"; else echo "engine NOT installed: lightpanda (the chain goes on to the next engine)"; fi
# ANSWERS-18 (22 Dec 2026): Obscura, the second logged-in BACKUP lane (contentintel/logged_in_lanes.py: obscura serve + CDP, never its stealth flag), at its latest release like the bake-off install, without the job's secrets
otag="$(bash "$scrub" curl -fsSIL -o /dev/null -w '%{url_effective}' https://github.com/h4ckf0r0day/obscura/releases/latest 2>/dev/null | sed 's#.*/tag/##')"
if bash "$scrub" curl -fsSL -o /tmp/obscura.tar.gz https://github.com/h4ckf0r0day/obscura/releases/latest/download/obscura-x86_64-linux.tar.gz && tar xzf /tmp/obscura.tar.gz -C "$HOME/bin"; then echo "engine installed: obscura"; echo "engine version: obscura ${otag:-unknown release} (latest), archive sha256 $(sha256sum /tmp/obscura.tar.gz | cut -c1-16)"; else echo "engine NOT installed: obscura (its logged-in lane reports 'not installed on this runner' and the next lane is used)"; fi
echo "engine version: agent-browser $(npm ls -g agent-browser --depth=0 2>/dev/null | sed -n 's/.*agent-browser@\([^ ]*\).*/\1/p' | head -1 || true) (npm, newest release at install time)"
[ -x "$HOME/bin/lightpanda" ] && echo "engine version: lightpanda nightly, sha256 $(sha256sum "$HOME/bin/lightpanda" | cut -c1-16) ($(LIGHTPANDA_DISABLE_TELEMETRY=true bash "$scrub" "$HOME/bin/lightpanda" version 2>&1 | head -1))"
echo "$HOME/bin" >> "${GITHUB_PATH:-/dev/null}"
echo "LIGHTPANDA_DISABLE_TELEMETRY=true" >> "${GITHUB_ENV:-/dev/null}"
if bash "$scrub" python -m pip install -q playwright >/dev/null 2>&1 && bash "$scrub" python -m playwright install --with-deps chromium >/dev/null 2>&1; then echo "engine installed: chrome (playwright)"; else echo "engine NOT installed: chrome (playwright; the Scrapling reader may still answer)"; fi
exit 0
