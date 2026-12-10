"""Update 74 (follow-up 19, M9): the 32 deliberate-bug checks of the FIRST script (run_sabotage.py) whose target text no longer existed exactly once. Full sabotage #1370 reported each as ERROR ("text found 0 times",
twice "found 2 times"): the bug was never put in, so the tests had nothing to catch. They are NOT test gaps and NOT missed bugs: the checks were written against code that has since changed.
RETARGET gives each the code as it is now (matched exactly once, checked by tests/test_sabotage_anchors.py on every push) and the same broken behaviour; RETIRED names the one that guards nothing any more and why.
"""
RETARGET = {
    'serper-key-header-missing': ('contentintel/providers.py', 'headers = {"X-API-KEY": self.api_key, "Content-Type": "application/json"}', 'headers = {"Content-Type": "application/json"}', None),
    'deep-research-button-failure-silent': ('contentintel/collectors.py', '        if not clicked:\n            browser.screenshot("gemini-no-deep-research-button")', '        if False:\n            browser.screenshot("gemini-no-deep-research-button")', None),
    'apify-on-by-default': ('contentintel/collectors.py', '"apify": {"mode": "fallback", "reddit_hold"', '"apify": {"mode": "off", "reddit_hold"', 'Apify is switched off by default (the shipped default is on, as a fallback)'),
    'u15-session-no-facts': ('contentintel/collectors.py', '{no_password}{cookie_facts(site, creds)}")', '{no_password}")', None),
    'u16-yaml-more-tools': ('browser.yaml', '- [\'[role="menuitem"]:has-text("More tools")\', \'[role="menuitemcheckbox"]:has-text("More tools")\'', '- [\'[role="menuitem"]:has-text("Tools")\', \'[role="menuitemcheckbox"]:has-text("Tools")\'', None),
    'u16-switch-skips-step': ('contentintel/collectors.py', 'for number, selectors in enumerate(steps, start=1):', 'for number, selectors in enumerate(steps[:2], start=1):', None),
    'u18-rest-boundary': ('contentintel/collectors.py', 'if not isinstance(entry, dict) or not _parse(entry["until"]) > _parse(now):', 'if not isinstance(entry, dict) or not _parse(entry["until"]) >= _parse(now):', None),
    'u19-rest-reason-blank': ('contentintel/collectors.py', '"reason": "rested by hand", "kind": "owner"}', '"reason": "", "kind": "owner"}', None),
    'u20-drive-one-page': ('contentintel/drive.py', '            token = body.get("nextPageToken")\n            if not token:\n                break', '            token = None\n            if not token:\n                break', None),
    'u20-ib-default-sources': ('contentintel/ideabank.py', 'sources: tuple = ("meta_ads", "instagram", "tiktok", "facebook", "reddit", "observatory")', 'sources: tuple = ("meta_ads",)', None),
    'u20-ib-score-no-summary': ('contentintel/ideabank.py', '        if not texts["summary"]:\n            tally["no summary"]', '        if False:\n            tally["no summary"]', None),
    'u20-ib-score-any-id': ('contentintel/ideabank.py', 'real = sent if sent in wanted_ids else _loose_id(sent, table)', 'real = sent', None),
    'u20-br-script-scope': ('contentintel/brief.py', 'add(f"{label} {field}", rules_mod.check_text(ruleset, concept[field], scope="copy"))', 'add(f"{label} {field}", rules_mod.check_text(ruleset, concept[field], scope="hook"))', None),
    'u20-br-repair-calls': ('contentintel/brief.py', 'if not (calls < settings.brief_max_calls and (budget.left > 0 or hasattr(getattr(claude, "_routed", claude), "allow_claude"))):', 'if not ((budget.left > 0 or hasattr(getattr(claude, "_routed", claude), "allow_claude"))):', None),   # F23 2.1: the repair gate now asks the budget through counted_json
    'u20-br-no-questions': ('contentintel/brief.py', ' + [f"Open question: {q}" for q in asked]', '', None),
    'u20-br-status': ('contentintel/brief.py', '"status": "needs review" if (errors_of(won["violations"]) or errors_of(bank_findings) or review["verdict"] == "revise") else "ready",', '"status": "ready",', None),
    'u25-ib-calls-default': ('contentintel/ideabank.py', '    max_scoring_calls: int = 30', '    max_scoring_calls: int = 6', None),
    'u25-yaml-calls': ('research.yaml', '  max_scoring_calls: 30 ', '  max_scoring_calls: 6 ', None),
    'u26-relevance-required': ('contentintel/ideabank.py', '            if rel is None:\n                tally["no fit/idea/relevance number"]', '            if False:\n                tally["no fit/idea/relevance number"]', None),
    'u29-calls-default': ('contentintel/ideabank.py', '    max_scoring_calls: int = 30', '    max_scoring_calls: int = 12', None),
    'u29-yaml-calls': ('research.yaml', '  max_scoring_calls: 30 ', '  max_scoring_calls: 6 ', None),
    'u30-wf-cookies': ('.github/workflows/collect.yml', '          IDEA_BANK_FOLDER_ID: ${{ secrets.IDEA_BANK_FOLDER_ID }}\n          INSTAGRAM_COOKIES: ${{ secrets.INSTAGRAM_COOKIES }}\n', '          IDEA_BANK_FOLDER_ID: ${{ secrets.IDEA_BANK_FOLDER_ID }}\n', None),
    's1-acc-secret-kept': ('contentintel/acceptance.py', '"message": _clause_cut(scrub(message, 5000), 700)', '"message": _clause_cut(message, 700)', None),
    's1-cli-sync-not-saved': ('contentintel/cli.py', '    result = sync_mod.run_sync(brand, store, raw_products=raw, sitemap_handles=handles, health=ledger)\n    _save_health(ledger, store, args)', '    result = sync_mod.run_sync(brand, store, raw_products=raw, sitemap_handles=handles, health=ledger)', None),
    's1-col-clip-hidden': ('contentintel/collectors.py', 'return _word_clip(" ".join(clean_text(text or "").split()), TEXT_LIMIT)', 'return _word_clip(" ".join(str(text or "").split()), TEXT_LIMIT)', None),
    's2-rev-overwrite': ('contentintel/ai/review.py', '        if item["decision"] and not str(item["decided_by"]).startswith(AUTO_PREFIX):\n            raise ValueError(', '        if False:\n            raise ValueError(', None),
    's2-cl-temperature': ('contentintel/ai/clients.py', 'request = {"model": route.get("gateway_model") or route["model"], "messages": messages, "max_tokens": max_tokens, "temperature": 0}', 'request = {"model": route.get("gateway_model") or route["model"], "messages": messages, "max_tokens": max_tokens, "temperature": 1}', None),
    's2-cl-empty-system': ('contentintel/ai/clients.py', '        messages = ([{"role": "system", "content": system}] if system else []) + [{"role": "user", "content": prompt}]\n        t0 = self.clock()', '        messages = [{"role": "system", "content": system}] + [{"role": "user", "content": prompt}]\n        t0 = self.clock()', None),
    's2-gw-claude-key': ('contentintel/ai/gateway.py', '        if p.id == "claude" or p.direct or p.omniroute:\n            continue', '        if False:\n            continue', None),
    's2-cmd-plan-clients': ('contentintel/ai/commands.py', 'clients = {pid: None for pid, p in registry.providers.items() if (p.direct.get("keyless") or p.credential_env) and (p.direct.get("keyless") or (any if p.direct else all)(os.environ.get(n, "").strip() for n in p.credential_env))}', 'clients = {}', None),
    's2d-ig-settle': ('browser.yaml', '    settle_seconds: 20            # Instagram', '    settle_seconds: 3            # Instagram', None),
    's2d-ig-pause': ('browser.yaml', '    scroll_pause_seconds: 10      # and this long after each scroll', '    scroll_pause_seconds: 3      # and this long after each scroll', None),
    's2d-tt-fallback-off': ('browser.yaml', '    password_fallback: when_cookies_fail   # applies ONLY when the stealth identity allows a login. With the stealth layer on (the default) the collectors are cookie-only and this never fires, by design; the one password login is the manual Sessions password backup (its own routine). A refused session says so in its message.\n    max_pages_per_run: 2             # careful mode, as for Instagram', '    max_pages_per_run: 2             # careful mode, as for Instagram', None),
}

RETIRED = {
    'u20-wf-brief-ask': "the brief workflow's `ask` input is optional on purpose since the revise option (a blank ask reuses the brief's own ask), so 'the purpose is optional' is no longer a bug; the rule that a NEW brief needs an ask is enforced in the command itself (brief.py raises BriefError \"say what the brief is for\" when a new brief has no ask)",
}


def apply(mutations):
    """The mutations with each retarget applied (its description replaced when the retarget gives one) and each retired one dropped."""
    out = []
    for m in mutations:
        if m[0] in RETIRED:
            continue
        if m[0] in RETARGET:
            path, old, new, desc = RETARGET[m[0]]
            m = (m[0], path, old, new, desc or m[4], *m[5:])
        out.append(m)
    return out
