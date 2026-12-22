#!/usr/bin/env bash
# AUDIT-FIX W15: run ONE command without the run's secrets. The page engines (agent-browser from npm, Lightpanda nightly, Obscura's latest release) are outside code installed at their newest version
# (the owner's choice: version mode "latest"), so their install scripts and programs get the environment WITHOUT every variable whose NAME looks like a secret (keys, tokens, passwords, cookies,
# stored sessions, service-account JSON); PATH, HOME and the other ordinary variables stay, so the install works as before. Names only are tested; no value is read or printed.
# The same name rule as contentintel/bakeoff.py outside_tool_env. Usage: bash .github/scripts/scrub-env.sh <command> [args...]
drop=()
for name in $(compgen -e); do
  upper="${name^^}"
  [[ "$upper" =~ ^(.*[^_0-9])_?[0-9]+$ ]] && upper="${BASH_REMATCH[1]}"          # APIFY_TOKEN_2, APIFY_TOKEN3: a numbered secret is still a secret
  case "$upper" in
    *_KEY|*_KEYS|*_TOKEN|*_TOKENS|*_SECRET|*_PASSWORD|*_B64|*_COOKIES|*_JSON|*_CREDENTIALS|*SECRET*|*PASSWORD*|*SESSION*|*COOKIE*|*CREDENTIAL*|GITHUB_TOKEN|ACTIONS_RUNTIME_*|ACTIONS_ID_TOKEN_REQUEST_*) drop+=(-u "$name") ;;
  esac
done
exec env "${drop[@]}" "$@"
