"""`footage`: the footage inventory, built from the brand's Footage folder in Google Drive (see footage.py for where the clips go). scan = list the folder and save the inventory; status = what is saved."""
from pathlib import Path

import yaml

from . import footage as FT
from . import footage_fetch as FF
from .brands import list_brand_slugs, load_brand


def add_parsers(sub, common):
    p = sub.add_parser("footage", help="the footage inventory, built from <Idea Bank folder>/<brand>/Footage in Google Drive: scan it, or show what is saved")
    common(p)
    p.add_argument("--action", choices=["fetch_and_scan", "scan", "fetch", "status"], default="fetch_and_scan",
                   help="fetch_and_scan (the default: bring in the brand's own public videos, then list the folder), scan (list the folder), fetch (only bring in the videos), status")
    p.add_argument("--max-new", type=int, default=FF.MAX_NEW_DEFAULT, help="fetch: the most new clips to bring in per brand in one run")
    p.add_argument("--brand", default="all")


def run_footage(args, store, now, drive=None, missing="", fetch_deps=None):
    slugs = list_brand_slugs(args.brands_dir) if args.brand == "all" else [args.brand]
    worst = 0
    limited = set()                                                                       # platforms that answered 'rate limited' in this run, across the brands
    for slug in slugs:
        if args.action in ("fetch", "fetch_and_scan") and drive is not None and fetch_deps is not None:
            brand = load_brand(slug, args.brands_dir)
            raw = yaml.safe_load((Path(args.brands_dir) / slug / "brand.yaml").read_text(encoding="utf-8")) or {}
            try:
                lines, _n = FF.fetch_brand(brand, raw, store, drive, now, max_new=getattr(args, "max_new", FF.MAX_NEW_DEFAULT), limited=limited, **fetch_deps)
            except Exception as exc:                                                       # noqa: BLE001 - the fetch is a bonus: a failure of it never stops the scan
                lines = [f"{slug}: the fetch of the brand's own videos failed ({exc.__class__.__name__}: {str(exc)[:160]}); the scan goes on"]
            print("\n".join(lines))
        if args.action == "fetch":
            if drive is None:
                print(f"{slug}: cannot fetch: the {missing or 'Google Drive'} secret is not set in this workflow")
                worst = 1
            continue
        if args.action == "status":
            data = FT.load(store, slug)
            if not data.get("clips"):
                print(f"{slug}: no footage inventory yet: put the clips in <Idea Bank folder>/{load_brand(slug, args.brands_dir).name}/Footage in Google Drive and run Footage > scan")
                continue
            print(f"{slug}: {data['count']} clip(s) ({data['videos']} video, {data['total_seconds']:g} s in all, {data['without_length']} without a length yet), scanned {str(data['updated'])[:10]}; folder {data['folder_url']}")
            continue
        if drive is None:
            print(f"{slug}: cannot scan: the {missing or 'Google Drive'} secret is not set in this workflow")
            worst = 1
            continue
        brand = load_brand(slug, args.brands_dir)
        folder = drive.footage_folder(brand.name)                                          # made now when it is not there yet
        clips, ignored = FT.build_inventory(drive.list_tree(folder))
        before = {c["id"]: c for c in (FT.load(store, slug).get("clips") or []) if isinstance(c, dict) and c.get("id")}
        gone = [before[i] for i in before if i not in {c["id"] for c in clips}]
        if getattr(drive, "incomplete", False):
            print(f"{slug}: Drive said this folder listing may be INCOMPLETE (incompleteSearch): some clips may be missing from it")
        restored, still_gone = [], []
        for c in gone:                                                                     # F17 item 25: a clip the listing did not return is looked up BY ITS ID: still alive under the Footage folder = kept (the 12 DeFi TikTok clips were alive in Footage/own-public/tiktok the whole time)
            alive = drive.in_tree(c["file_id"], folder) if hasattr(drive, "in_tree") else None
            (restored if alive is True else still_gone).append((c, alive))
        if restored:
            clips = sorted(clips + [dict(c, note="kept: found by its id under the Footage folder though the listing did not return it") for c, _a in restored], key=lambda c: (c["path"], c["name"]))
            print(f"{slug}: {len(restored)} clip(s) the folder listing did not return were found by their id, still in the Footage folder, and are KEPT: " + ", ".join(c["name"][:40] for c, _a in restored[:12]))
        gone = [c for c, _a in still_gone]
        if gone:                                                                           # F14 item 2: a rescan that LOSES clips says which ones and why that can happen, instead of the count just dropping (DeFi went from N to N-12 with no word)
            print(f"{slug}: {len(gone)} clip(s) of the last inventory are NOT in the Drive folder now: " + ", ".join(f"{c['name']} ({c['id']})" for c in gone[:12]) + (f" and {len(gone) - 12} more" if len(gone) > 12 else "")
                  + ". " + "; ".join(f"{c['name'][:30]}: " + ("trashed or moved out of the Footage folder" if a is False else "Drive could not say") for c, a in still_gone[:3]) + ". Drive is the truth: they were moved, renamed into another folder, trashed, or the footage folder id changed (the folder scanned now is https://drive.google.com/drive/folders/" + str(folder) + "). Put them back and scan again if that was not meant.")
        clips = _account_for_fetched(slug, store, drive, folder, clips)
        FT.save(store, slug, clips, ignored, folder, now)
        videos = [c for c in clips if c["kind"] == "video"]
        print(f"{slug}: scanned {brand.name}/Footage: {len(clips)} clip(s) ({len(videos)} video, {sum(c['seconds'] or 0 for c in videos):g} s in all), {sum(1 for c in videos if not c['seconds'])} video(s) with no length read by Drive yet, "
              f"{ignored} other file(s) ignored" + ("" if clips else f". The folder is empty: put the clips in https://drive.google.com/drive/folders/{folder} (Footage inside the {brand.name} folder of the Idea Bank Drive folder) and scan again"))
    return worst


def _account_for_fetched(slug, store, drive, folder, clips, limit=40):
    """F18 item 25: every clip the fetch record says was brought in is accounted for BY NAME against Drive: found alive under the Footage folder (its Drive file id is printed and the clip joins the inventory), or not found (said, with what that means). Never raises."""
    fetched = (store.read_extra(slug, "footage_fetch") or {}).get("fetched") or {}
    have = {c["name"] for c in clips}
    wanted = [(k, v) for k, v in fetched.items() if isinstance(v, dict) and v.get("name") and v["name"] not in have]
    todo = wanted[:limit]
    if len(wanted) > limit:
        print(f"{slug}: {len(wanted) - limit} more clip(s) named in the fetch record were not looked up this run (at most {limit} a run); the next scan looks at the next ones")
    if not todo or not hasattr(drive, "find_by_name"):
        return clips
    found, absent, elsewhere = [], [], []
    for key, rec in todo:
        try:
            files = drive.find_by_name(rec["name"])
        except Exception as exc:                                                            # noqa: BLE001 - a lookup failing is said, never fatal
            absent.append(f"{rec['name'][:40]} (lookup failed: {exc.__class__.__name__})")
            continue
        alive = [f for f in files if drive.in_tree(f["id"], folder) is True] if files else []
        if alive:
            found.append((rec, alive[0]))
        elif files:
            elsewhere.append((rec["name"], files[0]["id"]))
        else:
            absent.append(rec["name"][:40])
    if found:
        extra, _ign = FT.build_inventory([f for _r, f in found])
        clips = sorted(clips + [dict(c, note="kept: named in the fetch record and found by name under the Footage folder") for c in extra], key=lambda c: (c["path"], c["name"]))
        print(f"{slug}: {len(found)} clip(s) named in the fetch record were missing from the inventory and were found by name under the Footage folder, now KEPT (Drive file ids): " + ", ".join(f"{c['name'][:34]} = {c['file_id']}" for c in extra[:12]))
    if elsewhere:
        import os
        where = {}
        for name, fid in elsewhere:
            where[fid] = drive.place_of(fid) if hasattr(drive, "place_of") else ""
        places = sorted({p for p in where.values() if p})
        print(f"{slug}: {len(elsewhere)} clip(s) named in the fetch record exist in Drive but NOT under the Footage folder (moved out); they sit in: " + ("; ".join(places) if places else "(Drive could not say where)")
              + "; " + ", ".join(f"{n[:34]} = {fid}" for n, fid in elsewhere[:12]) + (f" and {len(elsewhere) - 12} more" if len(elsewhere) > 12 else ""))
        if str(os.environ.get("FOOTAGE_RESTORE_MOVED", "1")).strip().lower() in ("0", "false", "no", "off"):
            print(f"{slug}: moving them back is switched off (FOOTAGE_RESTORE_MOVED=0): they stay where they are")
        elif hasattr(drive, "move_into"):
            back, refused = [], []
            for name, fid in elsewhere:
                try:
                    left = drive.move_into(fid, folder)
                    back.append((name, fid, left))
                except Exception as exc:                                                    # noqa: BLE001 - a refusal is said with its reason, never fatal
                    refused.append(f"{name[:34]} ({exc.__class__.__name__}: {str(exc)[:80]})")
            if back:
                good = [(n, f) for n, f, _l in back]
                extra, _ign = FT.build_inventory([c for c in drive.list_tree(folder) if c["id"] in {f for _n, f in good}])
                clips = sorted(clips + [dict(c, note="kept: it had been moved out of the Footage folder and was moved back by this run") for c in extra if c["name"] not in have], key=lambda c: (c["path"], c["name"]))
                print(f"{slug}: {len(back)} moved-out clip(s) were MOVED BACK into the Footage folder (each left folder id is kept here so a move can be undone by hand): " + ", ".join(f"{n[:30]} = {f} (left {','.join(l) or '?'})" for n, f, l in back[:12]))
            if refused:
                print(f"{slug}: Drive refused to move {len(refused)} clip(s) back (the service account may not own them): " + "; ".join(refused[:6]))
    if absent:
        print(f"{slug}: {len(absent)} clip(s) named in the fetch record are NOT in Drive at all (trashed, deleted, or the upload never happened): " + ", ".join(absent[:8]))
    return clips
