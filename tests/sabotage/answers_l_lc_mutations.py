"""ANSWERS L part lc: deliberate breaks, each caught by tests/test_answers_l_fixes.py. (id, path, old_text, new_text, description); old_text occurs exactly once in its file."""

U146C = [
    ('U146C-01', 'contentintel/brief.py', '    blanked = _occasion_blanked(text, ask)\n', '    blanked = text\n', "L1: occasion names read as product facts again (BR-0014 'New Year')"),
    ('U146C-02', 'contentintel/brief.py', '            if (len(fact) <= 3 and fact.lower() in _COMMON_SHORT) or _is_not_fact_word(fact):\n', '            if False:\n', "L1: the same-fact sweep keys on 'New' or a month again"),
    ('U146C-03', 'contentintel/brief.py', 'and field == "title" and _title_from_ask(ask, reg, pending_norm):', 'and field == "title" and False:', 'L1: an emptied title gets the placeholder even when the ask is known'),
    ('U146C-04', 'contentintel/brief.py', "{safe_name(file_title(record['title'], record['ask']), 60)}", "{safe_name(record['title'], 60)}", 'L1: the Drive file name can carry the placeholder again'),
    ('U146C-05', 'contentintel/debug_scrub.py', '        small.resize((w, h), Image.NEAREST).save(path, "PNG")\n', '        rgb.save(path, "PNG")\n', 'L2: the logged-in picture is kept readable'),
    ('U146C-06', 'contentintel/browser.py', '            if logged_in:\n                from .debug_scrub import privatise_logged_in_proof\n', '            if False:\n                from .debug_scrub import privatise_logged_in_proof\n', 'L2: the browser writes the HTML of a logged-in page again'),
    ('U146C-07', 'contentintel/session_live.py', '    logged_in = tag == "accepted" or bool(signs.get("logged_in_any"))', '    logged_in = False', 'L2: the Sessions proof no longer makes an accepted page private'),
    ('U146C-08', 'contentintel/debug_scrub.py', 're.search(r"-accepted\\.html?$", p.name, re.I)', 're.search(r"-nevermatch\\.html?$", p.name, re.I)', 'L2: the scrub step keeps a leftover accepted HTML'),
    ('U146C-09', 'contentintel/ai/ranking.py', '        got = IBK.clean_visuals(out, {"p1"})\n', '        got = {"p1": v for v in IBK.clean_visuals(out, {"p1", "IB-0001"}).values()}\n', "L3: the probe accepts an answer that names the prompt's example id, which the real job throws away"),
    ('U146C-10', 'contentintel/ideabank.py', '    for entry in items if isinstance(items, list) else []:\n        if not isinstance(entry, dict) or entry.get("id") not in wanted:\n            continue\n        look = ', '    for entry in items if isinstance(items, list) else []:\n        if not isinstance(entry, dict):\n            continue\n        look = ', 'L3: the real picture review keeps an answer whose id is not one of the pictures sent'),
]
