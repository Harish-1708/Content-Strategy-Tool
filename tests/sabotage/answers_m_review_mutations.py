"""ANSWERS M REVIEW (2 Jan 2027; u149-new-finding-dropped re-aimed by the Answers M check, whose fix rewrote that line): deliberate breaks of the developer's fix to M11 (the reviewer's word swaps are checked again by the exact rules). Each must be caught by tests/test_answers_m_review.py. (id, path, old_text, new_text, description); old_text occurs exactly once."""
U149A = [
    ('u149-swap-not-rechecked', 'contentintel/brief.py', '        if swapped:                                                                                        # ANSWERS M REVIEW R1', '        if False:                                                                                        # ANSWERS M REVIEW R1',
     'the words swapped in at the reviewer\'s request are never checked again by the exact rules, so a banned word the reviewer asks for is passed'),
    ('u149-new-finding-dropped', 'contentintel/brief.py', '                found = list(found) + [v for v in _added if v not in (bank or [])]\n', '                pass\n',
     'a rule broken by a reviewer\'s swap is found but not kept on the brief'),
    ('u149-added-returns-everything', 'contentintel/brief.py', '    seen = {key(v) for v in before or [] if isinstance(v, dict)}', '    seen = set()',
     'the re-check returns every finding, not only the ones the swap caused, so earlier findings are doubled'),
    ('u149-swap-without-before', 'contentintel/brief.py', 'if _before_swaps is not None else (rev, [])', 'if True else (rev, [])',
     'a swap is made even when the exact checks could not be taken before it'),
]
