#!/usr/bin/env python3
"""Resolve a rebase conflict in ONE json data file by merging the two runs' data, not by choosing one of them.
Used by push-with-retry.sh while a `git pull --rebase` is stopped on a conflict. Stage 1 is the common ancestor, stage 2 the other run's saved version (already on the branch), stage 3 this run's version.
  * objects: every key either run added is kept; a key only one run changed takes that run's value; a key both changed is merged the same way (objects, lists) or, for plain values, takes THIS run's value (the newer result);
  * lists of records that carry an identity (key / id / item_id / site_id / url): merged BY IDENTITY, one record per identity (F28 R1: a record that both runs touched is NOT added twice; the two versions are merged field by field, the newer last_seen / this run's value winning a plain conflict);
  * other lists: the other run's items first, then this run's items that are not already there (an item is the same when its JSON is the same);
  * a key this run deleted stays deleted unless the other run changed it.
Usage: merge-json-conflict.py <path>   (writes the merged file; exits 1 when a version is not valid JSON, and the caller keeps this run's version)."""
import json
import subprocess
import sys


def stage(path, n):
    out = subprocess.run(["git", "show", f":{n}:{path}"], capture_output=True, text=True)
    return json.loads(out.stdout) if out.returncode == 0 and out.stdout.strip() else None


IDENTITY_FIELDS = ("key", "id", "item_id", "site_id", "url")


def identity_field(*lists):
    """The field that identifies a record in EVERY given list (all dicts, all carrying it), or None. Duplicates inside a list do not matter here: merge_keyed removes them first (F29: two already-duplicated files used to fall back to appending, which duplicated them again)."""
    for field in IDENTITY_FIELDS:
        ok = True
        for items in lists:
            if not items:
                continue
            vals = [x.get(field) if isinstance(x, dict) else None for x in items]
            if any(v in (None, "") for v in vals):
                ok = False
                break
        if ok and any(lists):
            return field
    return None


def dedupe_by(field, items):
    """One record per identity inside ONE list: the copy with the newest last_seen wins (the later one when none has it), and a field only an older copy had is kept."""
    best, order = {}, []
    for x in items or []:
        k = json.dumps(x[field])
        if k not in best:
            best[k] = dict(x)
            order.append(k)
            continue
        old, new = best[k], dict(x)
        keep, other = (new, old) if str(new.get("last_seen") or "") >= str(old.get("last_seen") or "") else (old, new)
        for f, v in other.items():
            if keep.get(f) in (None, "", [], {}) and v not in (None, "", [], {}):
                keep[f] = v
        best[k] = keep
    return [best[k] for k in order]


def merge_keyed(field, base, other, mine):
    """One record per identity. Order: the other run's records, then this run's new ones. A record deleted by one run and left alone by the other stays deleted."""
    base, other, mine = dedupe_by(field, base), dedupe_by(field, other), dedupe_by(field, mine)
    b = {json.dumps(x[field]): x for x in base}
    o = {json.dumps(x[field]): x for x in other}
    m = {json.dumps(x[field]): x for x in mine}
    out = []
    for k in list(o) + [k for k in m if k not in o]:
        if k in o and k in m:
            out.append(merge(b.get(k), o[k], m[k]))
        elif k in o:
            if not (k in b and b[k] == o[k]):
                out.append(o[k])
        elif not (k in b and b[k] == m[k]):
            out.append(m[k])
    return out


def merge(base, other, mine):
    if other == mine:
        return mine
    if other == base:
        return mine
    if mine == base:
        return other
    if isinstance(other, dict) and isinstance(mine, dict):
        base = base if isinstance(base, dict) else {}
        out = {}
        for key in list(other) + [k for k in mine if k not in other]:
            in_o, in_m, in_b = key in other, key in mine, key in base
            if in_o and in_m:
                out[key] = merge(base.get(key), other[key], mine[key])
            elif in_o:
                if not (in_b and base[key] == other[key]):                      # I deleted a key the other run left alone: it stays deleted
                    out[key] = other[key]
            elif not (in_b and base[key] == mine[key]):                          # the other run deleted a key I left alone: it stays deleted
                out[key] = mine[key]
        return out
    if isinstance(other, list) and isinstance(mine, list):
        field = identity_field(other, mine)
        if field and (not base or identity_field(base)):
            return merge_keyed(field, base if isinstance(base, list) else [], other, mine)
        seen = {json.dumps(x, sort_keys=True) for x in other}
        return list(other) + [x for x in mine if json.dumps(x, sort_keys=True) not in seen]
    return mine


def main(path):
    try:
        merged = merge(stage(path, 1), stage(path, 2), stage(path, 3))
    except ValueError:
        return 1
    if merged is None:
        return 1
    with open(path, "w", encoding="utf-8") as f:
        json.dump(merged, f, indent=2, ensure_ascii=False)
        f.write("\n")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1]))
