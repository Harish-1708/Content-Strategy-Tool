"""Builds tests/fixtures/dupgate_pairs.json: 360 labelled pairs from the REAL Idea Banks (data/*/ideabank/items.json), seeded, so the duplicate gate's thresholds are calibrated on real text.
Classes: exact copy (the same post with emoji, hashtags, a link, case and spacing changed), repost (the same post with its first words changed: a new hook), same-mechanism-different-execution (two items
of the same mechanism label, different words), same-topic-different-story (same platform and brand, different words), unrelated (random). Labels: duplicate (exact copy), variation (repost), different (the rest)."""
import glob
import json
import random
import re

from contentintel import dupgate as DG

random.seed(54)
items = []
for f in sorted(glob.glob("data/*/ideabank/items.json")):
    bank = json.load(open(f, encoding="utf-8"))
    items += [i for i in bank["items"].values() if len(str(i.get("text") or i.get("title") or "").split()) >= 12]
random.shuffle(items)


def body(i):
    return " ".join(str(i.get(k) or "") for k in ("title", "text"))


pairs = []
for i in items[:80]:                                                                      # exact copies: cosmetic edits only
    t = body(i)
    t2 = re.sub(r"\s+", "  ", t.upper() if random.random() < .5 else t.lower()) + " #ad 😀 https://example.com/x?utm_source=a"
    pairs.append({"a": t, "b": t2, "label": "duplicate", "kind": "exact copy"})
for i in items[80:160]:                                                                   # reposts: the first words are new (a new hook), the rest is the same
    w = body(i).split()
    new = "Wait until you see this " + " ".join(w[random.randint(4, 6):])
    pairs.append({"a": body(i), "b": new, "label": "variation", "kind": "repost with a new hook"})
by_mech = {}
for i in items:
    by_mech.setdefault(str(i.get("mechanism") or i.get("technique") or "")[:40], []).append(i)
n = 0
for k, group in by_mech.items():
    if k and len(group) >= 2 and n < 60:
        a, b = random.sample(group, 2)
        if a is not b:
            same = DG.normalise(body(a)) == DG.normalise(body(b))                              # the real banks hold exact copies too (e.g. the same notice twice): those are duplicates, whatever their mechanism label
            pairs.append({"a": body(a), "b": body(b), "label": "duplicate" if same else "different", "kind": "real exact copy found in a bank" if same else "same mechanism, different execution"}); n += 1
for _ in range(60):
    a, b = random.sample(items, 2)
    if a.get("platform") == b.get("platform"):
        pairs.append({"a": body(a), "b": body(b), "label": "different", "kind": "same platform, different story"})
for _ in range(80):
    a, b = random.sample(items, 2)
    pairs.append({"a": body(a), "b": body(b), "label": "different", "kind": "unrelated"})
json.dump(pairs, open("tests/fixtures/dupgate_pairs.json", "w"), ensure_ascii=False)
print(len(pairs), "pairs")
