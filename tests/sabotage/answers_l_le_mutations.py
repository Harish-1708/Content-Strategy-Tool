"""Answers L (part le): deliberate breaks of the sabotage time-out fix (Tests #1717) and of the Brief #80 fixes. Each is caught by tests/test_answers_l_runs.py."""

U146E = [
    ('u146e-l6-def-tests-off', 'tests/sabotage/run_sabotage.py', '        if 0 < len(files) <= 20:\n            out += [f"tests/{n}"', '        if False:\n            out += [f"tests/{n}"', 'the test file that calls the broken function is no longer found by its name (the 46 time-outs come back)'),
    ('u146e-l6-short-module-off', 'tests/sabotage/run_sabotage.py', 'or len(stem) >= 4 or not stem.isidentifier():', 'or len(stem) >= 0 or not stem.isidentifier():', 'a module with a short name (cli.py) again gets no test files of its own'),
    ('u146e-l6-full-limit-unmeasured', 'tests/sabotage/run_sabotage.py', '        limit = max(limit, int(CLEAN_SECONDS * FULL_FACTOR) + 300)', '        limit = limit', 'the whole-suite run of a broken copy keeps what is left of 30 minutes, shorter than the suite itself'),
    ('u146e-l6-hard-stop-ignored', 'tests/sabotage/run_sabotage.py', '        limit = min(limit, int(STARTED + hard * 60 - _t.monotonic()))', '        limit = limit', "a whole-suite run may go past the slice's hard stop and the job's time limit"),
    ('u146e-l5-hook-shape-old', 'contentintel/brief.py', 'HOOK_REPAIR_ANSWER_KEYS = ("concepts", "hooks")', 'HOOK_REPAIR_ANSWER_KEYS = ("hooks",)', "a rewrite in the lane's shape is ignored"),
    ('u146e-l5-hook-prompt-old', 'contentintel/brief.py', 'Answer JSON only: {\\"concepts\\": [{\\"id\\": string, \\"hook\\": string,', 'Answer JSON only: {\\"hooks\\": [{\\"id\\": string, \\"hook\\": string,', 'the hook repair asks for a shape every free route of its lane is turned down for'),
    ('u146e-l5-empty-stops-repair', 'contentintel/brief.py', '        if _refused_call(exc):\n            return [], {i: f"the rewrite could not be asked', '        if True:\n            return [], {i: f"the rewrite could not be asked', 'an empty Claude answer ends the whole hook repair again'),
    ('u146e-l5-claude-cutoff-not-retried', 'contentintel/claude_client.py', '        if not text and stop == "max_tokens":', '        if False:', 'an empty answer that ran out of room is not asked again with more room'),
    ('u146e-l5-capped-search-asked-again', 'contentintel/search_fallback.py', '                spent[name] = type(exc).__name__\n', '                pass\n', 'a capped search provider is asked again for every query'),
    ('u146e-l5-serper-only', 'contentintel/cli.py', '        search = SF.ordered(_registry_search_chain(args, store))', '        search = SF.ordered(_registry_search_chain(args, store)[:1])', 'the story-bank refresh asks Serper alone again'),
    ('u146e-l5-job-line-most-calls', 'contentintel/ai/job_report.py', '            top = sorted(rows, key=lambda kv: (-(kv[1][0] - known.get(kv[0], 0)), -kv[1][0]))[0]', '            top = rows[0]', 'the job line credits the provider with most calls even when it answered none'),
]
