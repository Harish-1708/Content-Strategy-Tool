"""ANSWERS L REVIEW (1 Jan 2027): deliberate breaks of the developer's fix to the kept Instagram proof. Each must be caught by tests/test_answers_l_review.py. (id, path, old_text, new_text, description); old_text occurs exactly once."""
U147A = [
    ('u147-kept-proof-only-while-cleared', 'contentintel/session_live.py', '        if entry.get("proof_kept_after_rejection"):     # ANSWERS L: a proof KEPT', '        if entry.get("proof_kept_after_rejection") and entry.get("state") in CLEARS_PROOF:     # ANSWERS L: a proof KEPT',
     'a kept proof after a rejection is live proof again as soon as a later check learns nothing (CANNOT CHECK, UNCONFIRMED, BLOCKED)'),
    ('u147-accepted-keeps-mark', 'contentintel/session_live.py', '            entry.pop("proof_kept_after_rejection", None)\n', '            pass\n',
     'a new ACCEPTED check does not clear the kept-proof mark, so a session that was accepted again is never used'),
    ('u147-rejection-does-not-mark', 'contentintel/session_live.py', '            entry["proof_kept_after_rejection"] = True\n', '            pass\n',
     'a rejection keeps the date but does not mark it, so the kept date is live proof while the state is unchanged'),
]
