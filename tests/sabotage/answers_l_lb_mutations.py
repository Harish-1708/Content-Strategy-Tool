"""ANSWERS L (1 Jan 2027): deliberate-break checks for the browser choice (engine_choice.py, engines.py, logged_in_lanes.py, the workflow browser box). Same format as run_observatory_sabotage.MUTATIONS; caught by tests/test_answers_l_browsers.py."""
U146B = [
    ('u146b-public-forced', 'contentintel/engines.py', '        chain = [(forced, {**(engines.get(forced) or {"label": forced, "command": ""}), "forced": True})]', '        chain = chain', 'a named browser is ignored for public pages: the whole chain reads, so a test of one engine is not honest'),
    ('u146b-forced-breaker', 'contentintel/engines.py', 'and not force_fail and not forced:', 'and not force_fail:', 'a forced engine is stopped by the 2-failure breaker, so later pages are never asked of it'),
    ('u146b-forced-probe', 'contentintel/engines.py', '                    result["forced"] = True\n                    return result\n', '                    result["forced"] = True\n', 'a forced read still runs the completeness probe'),
    ('u146b-public-label', 'contentintel/engines.py', 'if int(s.get("ok") or 0) > 0 else "[not proven: 0 answered reads]"', 'if True else ""', 'an engine with zero answered reads is not labelled not proven'),
    ('u146b-unknown-auto', 'contentintel/engine_choice.py', '    if value not in VALUES:', '    if False:', 'an unknown browser value is not read as auto'),
    ('u146b-lane-forced', 'contentintel/logged_in_lanes.py', '        order = [forced]\n', '        order = order\n', 'a named logged-in lane is ignored: other lanes take over'),
    ('u146b-ab-lane-note', 'contentintel/logged_in_lanes.py', '    if choice == "agent-browser":', '    if False:', 'agent-browser as the choice gives no plain line that it has no logged-in lane'),
    ('u146b-lane-label', 'contentintel/logged_in_lanes.py', 'if int(s.get("answered") or 0) > 0 else " [not proven: 0 answered reads]"', 'if True else ""', 'a lane with zero answered reads is not labelled not proven'),
    ('u146b-wf-auto', '.github/workflows/collect.yml', "  CONTENTINTEL_BROWSER: ${{ inputs.browser || 'auto' }}", '  CONTENTINTEL_BROWSER: ${{ inputs.browser }}', 'a scheduled Collect run gets an empty browser choice instead of auto'),
    ('u146b-wf-box', '.github/workflows/observatory.yml', '        options: [auto, chrome, lightpanda, obscura, agent-browser]', '        options: [auto, chrome, lightpanda]', 'the Observatory browser box lacks obscura and agent-browser'),
    ('u146b-worker-env', 'contentintel/observatory/worker_client.py', ', "PLAYWRIGHT_BROWSERS_PATH", "CONTENTINTEL_BROWSER")', ', "PLAYWRIGHT_BROWSERS_PATH")', 'the observatory worker never sees the browser choice'),
]
