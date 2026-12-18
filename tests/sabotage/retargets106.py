"""FOLLOW-UP 54 (Update 106): the intake code of the Idea Bank now runs through the layered duplicate gate, so five deliberate-bug checks of the FIRST script (run_sabotage.py) found their target text moved.
They are retargeted to the code as it is now (matched exactly once, checked by tests/test_sabotage_anchors.py), with the same broken behaviour."""
RETARGET = {
    "u20-ib-intake-duplicates": ("contentintel/ideabank.py", '        if iid in known:\n            gate_counts["known_id"] += 1', '        if False:\n            gate_counts["known_id"] += 1', None),
    "u20-ib-intake-any-source": ("contentintel/ideabank.py", '        if row["source"] not in settings.sources:\n            continue\n        gate_counts["read"] += 1', '        gate_counts["read"] += 1', None),
    "u20-ib-intake-cap": ("contentintel/ideabank.py", '        if len(new) >= settings.max_new_per_run:\n            queue.append(draft)', '        if False:\n            queue.append(draft)', None),
    "u20-ib-web-guards": ("contentintel/ideabank.py", '        if not row.get("url"):\n            continue\n        gate_counts["read"] += 1', '        gate_counts["read"] += 1', None),
    "u23-web-dup": ("contentintel/ideabank.py", '        if item["fingerprint"] in seen:\n            skipped["duplicate"] += 1\n            gate_counts["exact_text"] += 1\n            continue', '        if False:\n            skipped["duplicate"] += 1\n            gate_counts["exact_text"] += 1\n            continue', None),
}


def apply(mutations):
    out = []
    for m in mutations:
        if m[0] in RETARGET:
            path, old, new, desc = RETARGET[m[0]]
            m = (m[0], path, old, new, desc or m[4], *m[5:])
        out.append(m)
    return out
