"""Update 73 v9: the deliberate-bug checks whose target text no longer exists exactly once (the sabotage run called them BAD: Tests #1320 to #1322), retargeted to the code as it is now, or retired with the reason.

A BAD check is not a caught bug and not a missed one: the check itself is broken, so it protects nothing. RETARGET gives each a new (path, text to break, broken text); RETIRED names the ones that guard nothing any more and why.
tests/test_sabotage_targets.py runs every check's target against the tree on every push, so a check can no longer go BAD without the ordinary test run saying so first.
"""
G = "contentintel/ai/gateway.py"
RETARGET = {
    'gateway-gets-direct-providers': (G, 'if p.id == "claude" or p.direct or p.omniroute:', 'if p.id == "claude" or p.omniroute:'),
    'cli-brief-not-routed': ('contentintel/cli.py', '_job_client(_routed(_claude(csettings, model), "brief", args, store), "brief")', '_job_client(_claude(csettings, model), "brief")'),
    'cooldown-guard': ('contentintel/collectors.py', 'if by_the_tool or guards.on("rest_after_refusal"):', 'if True:'),
    'ai-cmd-direct-missing-credential-fails': ('contentintel/ai/commands.py', 'notes.append("SKIPPED: " + p.id + ": no credential in the environment (" + ", ".join(p.credential_env) + "), so it is not tried; add the secret to use it")',
                                               'notes.append("APPLICATION: " + p.id + ": no credential in the environment (" + ", ".join(p.credential_env) + "), so it is not tried; add the secret to use it")'),
    'u47-gh-no-user-agent': ('contentintel/ai/clients.py', 'h = {"Content-Type": "application/json", "Accept": "application/json", "User-Agent": USER_AGENT}', 'h = {"Content-Type": "application/json", "Accept": "application/json"}'),
    'u47-cmd-openrouter-uses-github-client': ('contentintel/ai/commands.py', 'klass = cl.OpenRouterClient if str(p.direct["base_url"]).startswith("https://openrouter.ai") else cl.FreeDiscoveryClient', 'klass = cl.DirectClient if str(p.direct["base_url"]).startswith("https://openrouter.ai") else cl.FreeDiscoveryClient'),
    'u47-registry-openrouter-endpoint': ('contentintel/ai/registry.py', 'DIRECT_ENDPOINTS = ("https://openrouter.ai/api/v1", ', 'DIRECT_ENDPOINTS = ('),
    'u49-reg-github-endpoint-allowed': ('contentintel/ai/registry.py', 'DIRECT_ENDPOINTS = ("https://openrouter.ai/api/v1", ', 'DIRECT_ENDPOINTS = ("https://openrouter.ai/api/v1", "https://models.github.ai/inference", '),
    'u50-wf-sessions-no-browser': ('.github/workflows/sessions.yml', "      - name: Install the browser the rendered-page proof uses (TikTok and Instagram)\n        if: ${{ inputs.what != 'list' }}", "      - name: Install the browser the rendered-page proof uses (TikTok and Instagram)\n        if: ${{ inputs.what == 'read' }}"),
    'u52-live-evidence-dropped': ('contentintel/session_live.py', 'row["evidence"] = {**_evidence(platform, res, session, plain), ', 'row["evidence"] = {**{}, '),
    'u54-cmd-compare-off': ('contentintel/observatory/commands.py', '("collect", "compare", "check") else "compare"', '("collect", "check") else "compare"'),
    'u56-wf-save-read': ('.github/workflows/sessions.yml', "always() && (inputs.what == 'check' || inputs.what == 'read' || inputs.what == 'compare')", "always() && (inputs.what == 'check')"),
    'u57-live-streak-not-counted': ('contentintel/session_live.py', 'streak = (entry.get("unconfirmed_streak", 0) + 1) if ledger is not None else 1', 'streak = 1'),
    'u57-cfg-provider-switch-missing': ('contentintel/observatory/config.py', '"xkiro", "zhipu", "bazaarlink"', '"xkiro", "bazaarlink"'),
    'u59-direct-provider-expected': ('contentintel/ai/smoke.py', 'if p.id == "claude" or p.direct or p.omniroute or not p.enabled:', 'if p.id == "claude" or p.omniroute or not p.enabled:'),
    'u62-add-claude': (G, 'if p.id == "claude" or p.direct or p.omniroute or not p.enabled:\n                continue', 'if not p.enabled:\n                continue'),
    'u64-br-pass': ('contentintel/brief.py', 'settings, budget, extras, revise=revise, shapes=_shapes)', 'settings, budget, "", revise=revise, shapes=_shapes)'),
    'u64-voice-lanes-off': ('contentintel/voice.py', 'DEFAULT_SOURCES + (KEYED_LANES if env.get("SCRAPECREATORS_API_KEY") else ()) if s not in self.skipped)', 'DEFAULT_SOURCES if s not in self.skipped)'),
    'u65-rt-pace-flag': ('contentintel/research_tools.py', 'if args.url and (getattr(args, "pace", False) or want_speech) and not path:', 'if False:'),
    'u65-apify-ceilings': ('contentintel/voice.py', 'CEILINGS = {"tiktok": 0.50, "instagram": 0.25, "reddit": 0.25}', 'CEILINGS = {"tiktok": 0.25, "instagram": 0.25, "reddit": 0.25}'),
    'u67-ua': ('contentintel/cli.py', '"User-Agent": "Mozilla/5.0 (compatible; content-strategy-tool; read-only research)", "Accept": "text/html", "Accept-Language"', '"User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124 Safari/537.36", "Accept": "text/html", "Accept-Language"'),
    'u67-keys-monthly': ('contentintel/research_tools.py', 'apify_budget_mod.items("voice", keys), 1, 2000, int)', 'apify_budget_mod.items("voice", 1), 1, 2000, int)'),
    'u68-retry-half': ('contentintel/voice.py', 'n = n // 2 if budget >= 2 else 0', 'n = n if budget >= 2 else 0'),
    'u68-store-last': ('contentintel/store.py', '"last": last if isinstance(last, dict) else {},', '"last": last,'),
    'u70-wf-add': ('.github/workflows/skills.yml', 'if [ -e data/_shared/skills_catalogue.json ]; then git add -f data/_shared/skills_catalogue.json; fi', 'git add -f data'),
    'u70-rg-kind': ('contentintel/ai/registry.py', 'if direct.get("kind", "openai") not in ("openai", "horde") or not isinstance(direct.get("keyless", False), bool)', 'if False and not isinstance(direct.get("keyless", False), bool)'),
    'u70-rg-endpoint': ('contentintel/ai/registry.py', '"https://api.anyapi.ai/v1")', '"https://api.anyapi.ai/v1", "https://evil.example/v1")'),
    'u70-sv-autostash': ('.github/scripts/push-with-retry.sh', 'git pull --rebase --autostash origin "$branch"', 'git pull --rebase origin "$branch"'),
    'u72-wf-stage-autostash': ('.github/scripts/push-with-retry.sh', 'git pull --rebase --autostash origin "$branch" || resolve_conflicts', 'git pull --rebase origin "$branch" || resolve_conflicts'),
    'u72-ca-lower-only-blocked': ('contentintel/canon.py', 'elif outcome == "unverified" and not contradicts and (claim["status"] == "blocked" or', 'elif outcome == "unverified" and not contradicts and (True or'),
    'u72-ca-lower-contra': ('contentintel/canon.py', 'elif outcome == "unverified" and not contradicts and (claim["status"]', 'elif outcome == "unverified" and (claim["status"]'),
    'u73-as-expand': ('contentintel/assets_find.py', '    return (own + competitors)[:MAX_EXPANSIONS]', '    return []'),
    'u73-as-site': ('contentintel/assets_find.py', 'if brand is not None and kind == "images" and getattr(brand, "domain", ""):', 'if False:'),
    'u73f-tr-speech': ('contentintel/transcribe.py', 'if spoken and (not any(w in heard.lower() for w in SPEECH_WORDS) or wer > MAX_PROBE_WER):', 'if False:'),
    'u73f-wf-save': ('.github/scripts/push-with-retry.sh', "artifact of this run\"\nexit 1", "artifact of this run\"\nexit 0"),
    'u73g-st-terms': ('contentintel/batch3_cli.py', 'return AF.terms_from_files(args.brands_dir, slug, store)', 'return AF.terms_from_files(args.brands_dir, slug, store, include_competitors=True)'),
    'u73j-mode': ('contentintel/collectors.py', '"apify": {"mode": "fallback", "reddit_hold"', '"apify": {"mode": "off", "reddit_hold"'),
    'u73x-wall-wording': ('contentintel/collectors.py', 'was not accepted from this runner.{both} This cannot tell an expired session', 'may have expired.{both} This cannot tell an expired session'),
    'u73z-time': ('contentintel/reviews_cli.py', '    for handle in todo:\n        if clock() > deadline:', '    for handle in todo:\n        if False:'),
    'u73z-refusals': ('contentintel/reviews_cli.py', 'if refusals[app] >= STOP_AFTER_REFUSALS and app not in worked:', 'if False:'),
    'u73z-save-each': ('contentintel/reviews_cli.py', 'added, total = R.merge(store, slug, found, "judge.me widget (all review pages)" if not chosen else chosen["source"], now,',
                       'added, total = 0, 0\n        stats["merged"] = R.merge(store, slug, [], "judge.me widget (all review pages)" if not chosen else chosen["source"], now,'),
    'u73z-shop': ('contentintel/reviews.py', 'return {"shop": shop, "product_id": own, "id_source": "the page\'s own product number"}', 'return {"shop": shop, "product_id": "", "id_source": "the page\'s own product number"}'),
    'u73ac-okendo-next': ('contentintel/reviews.py', '"next": lambda n, last: state["next"], "parse": parse}', '"next": lambda n, last: "", "parse": parse}'),
    'u73ac-yotpo-next': ('contentintel/reviews.py', '&page={n}", "parse": lambda text: parse_yotpo(text, handle, url)}', '&page=1", "parse": lambda text: parse_yotpo(text, handle, url)}'),
    'u73ac-slices': ('.github/workflows/tests.yml', 'chunks = [f"{n}/12" for n in range(1, 13)]', 'chunks = [f"{n}/12" for n in range(1, 12)]'),
    'u65-apify-end-line': ('contentintel/research_tools.py', 'return (f"Apify usage after this run: voice', 'return (f"Apify use: voice'),
    'u73ad-judge-named': ('contentintel/reviews.py', '    return [out[k] for a in apps for k in ((a, f"{a} (new widget)") if a == "Yotpo" else (a,)) if k in out], apps', '    return list(out.values()), apps'),
    'u73ad-order': ('contentintel/reviews.py', '    return [out[k] for a in apps for k in ((a, f"{a} (new widget)") if a == "Yotpo" else (a,)) if k in out], apps', '    return list(out.values())[::-1], apps'),
    'u73ad-msg-limit': ('contentintel/acceptance.py', '"message": _clause_cut(scrub(message, 5000), 700)', '"message": scrub(message, 300)'),
    'u73ac-alt': ('contentintel/voice.py', 'if source == "reddit" and ("HTTP 400" in str(exc) or "sessionToken" in str(exc)', 'if False and ("HTTP 400" in str(exc) or "sessionToken" in str(exc)'),
    'u73ac-fallback': ('contentintel/collectors.py', '        if not (state == "login_wall" and creds.get(key) and not creds.get(f"_{key}_tried")):\n            continue', '        if True:\n            continue'),
    'u73ac-alt-once': ('contentintel/collectors.py', '        creds[f"_{key}_tried"] = True', '        pass'),
    'u73ac-alt-failed': ('contentintel/collectors.py', '        else:\n            creds["_alt_failed"] = True', '        else:\n            pass'),
    'u73ae-swap-missing': ('contentintel/collectors.py', 'print(f"{site}: the other capture ({label}) could not be tried', '(lambda *a: None)(f"{site}: the other capture ({label}) could not be tried'),
}

RETIRED = {
    'u47-yaml-openrouter-via-gateway': "targets ai_providers.yaml, a file the daily health run rewrites; the rule (OpenRouter is called directly, never through the gateway) is covered by u47-registry-openrouter-endpoint and u47-cmd-openrouter-uses-github-client",
    'u57-data-nvidia-limit': "targets a provider limit in ai_providers.yaml, which the health run rewrites; the limit's use is covered by the pacing checks",
    'u57-data-pool-kilo': "targets one line of ai_lanes.yaml that now appears in 12 lane chains (the lane files are data the health run rewrites); the lane and pool rules are covered by the lane loader's own tests",
    'u60-dead-model-back': "targets ai_lanes.yaml (12 matching lines); a withdrawn model returning to a chain is covered by the RETIRED-model test in tests/test_ai_config.py",
    'u67-cap-300': "the Collect allowance moved from an item count to a dollar share of the Apify month (apify_budget.py); covered by u67-keys-monthly and the budget checks",
    'u73z-page-limit': "the 600 page limit was removed in v8: a product is read until the data ends; the time limit that replaced it is covered by u73ad-timeloop and u73z-time",
    'u73g-wf-analyze': "the research-tools save step now runs always() and saves the whole data tree, so analyze cannot be left out of it",
}


def apply(*lists):
    """Replace each retargeted entry and drop each retired one, in place, in every list given (the runner's combined list and each update's own)."""
    for lst in lists:
        lst[:] = [(m[0], *RETARGET[m[0]], *m[4:]) if m[0] in RETARGET else m for m in lst if m[0] not in RETIRED]
