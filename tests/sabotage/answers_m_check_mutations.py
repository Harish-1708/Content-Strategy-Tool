"""ANSWERS M CHECK (2 Jan 2027): deliberate breaks of the check of the developer's review of Answers M (the reviewer's word swaps are checked again by each exact check on its own). Each must be caught by
tests/test_answers_m_check.py. (id, path, old_text, new_text, description); old_text occurs exactly once."""
U150A = [
    ('u150-unchecked-words-pass', 'contentintel/brief.py', '            if _unchecked:                                                                                 # ANSWERS M CHECK', '            if False:                                                                                      # ANSWERS M CHECK',
     'when the checks after the swaps cannot run, the brief is saved as ready with words nobody checked'),
    ('u150-gate-failure-drops-rules', 'contentintel/brief.py', '                    _unchecked.append(f"the claims gate ({exc.__class__.__name__})")', '                    _added = []\n                    _unchecked.append(f"the claims gate ({exc.__class__.__name__})")',
     'a failed claims gate throws away the rule the brief checks had already found'),
    ('u150-bank-not-rerun', 'contentintel/brief.py', '                bank = list(VALIDATORS.brief_bank(brief_obj, library))\n                _added +=', '                bank = list(bank or [])\n                _added +=',
     'the validator bank is not run again on the swapped words, so a swap that makes the hook a paragraph is passed'),
    ('u150-bank-finding-doubled', 'contentintel/brief.py', 'found = list(found) + [v for v in _added if v not in (bank or [])]', 'found = list(found) + list(_added)',
     'a new bank error is counted twice, once with the bank and once in the rule findings'),
    ('u150-unchecked-not-error', 'contentintel/brief.py', '"rule": "swap_not_rechecked", "severity": "error"', '"rule": "swap_not_rechecked", "severity": "warning"',
     'words that could not be checked are only a warning, so the brief is still ready'),
]
