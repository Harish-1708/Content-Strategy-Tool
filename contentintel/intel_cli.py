"""`intel`: Stage 4 (Creative Intelligence) and the Stage 5 checks that need no model. formulas / winners / opportunities / report read the Idea Bank of each brand and print what the code can show, with sample
size and confidence; report also saves data/<brand>/extras/creative_intel.json and the cross-brand view data/_shared/creative_intel.json. golden runs the golden set against the validator bank (exit 1 when it fails);
gate runs the same bank, the same sample brief and the same golden set for every brand with no brand-specific code (the Defi gate)."""
import argparse
import json
import time
import os
from pathlib import Path

import yaml

from . import connections as CONN
from . import formulas as F
from . import storyboard as SB
from . import validators as V
from .brands import list_brand_slugs


def add_parsers(sub, common):
    p = sub.add_parser("intel", help="Stage 4 creative intelligence (formulas, winners, opportunities, cross-brand) and the Stage 5 golden set and brand gate; no model is called")
    common(p)
    p.add_argument("--action", choices=["formulas", "winners", "opportunities", "report", "golden", "gate", "refresh-library", "storyboard", "inspire", "collect-methods", "secondary-intake", "quality"], required=True)
    p.add_argument("--brand", default="all")
    p.add_argument("--since", default="", help="collect-methods: the start time (UTC, ISO) of the Collect run whose result is shown")
    p.add_argument("--research-config", default="research.yaml", help="inspire: the research settings the judge client is built from")
    p.add_argument("--top", type=int, default=10, help="how many winners / opportunities to print")
    p.add_argument("--brief-id", default="", help="storyboard: the brief record to use (BR-0001...); the latest when empty")
    p.add_argument("--concept", type=int, default=0, help="storyboard: which concept of the brief (1 = the first); all of them when 0")
    p.add_argument("--render", action=argparse.BooleanOptionalAction, default=True, help="storyboard: render each ready storyboard to a silent draft clip with ffmpeg (Stage 7 layer 2; no model, no credits; ON by default)")
    p.add_argument("--engine", choices=["both", "ffmpeg", "remotion"], default="both", help="storyboard: which clips to render (ON by default: both). ffmpeg = the quick silent draft (layer 2); remotion = the Remotion render (layer 3, timed; needs Node and the remotion/ folder installed); both = each concept gets both")
    p.add_argument("--keep-in-drive", action=argparse.BooleanOptionalAction, default=True, help="storyboard: copy each rendered clip to the brand's Drive folder (Drafts), like the other renders (ON by default; needs the Drive secret)")
    p.add_argument("--remotion-browser", default="", help="storyboard: the Chrome/Chromium file Remotion should use (empty = Remotion's own download)")
    p.add_argument("--stills", action=argparse.BooleanOptionalAction, default=True, help="storyboard: find a styleframe (a licensed still) for every shot (ON by default)")


SAMPLE_BRIEF = {"title": "A short video for the overalls", "key_message": "Soft cotton overalls for every day",
                "concepts": [{"name": "Cost confession", "format": "30 second vertical video", "hook": "$18,000 is what one missing clause cost me.",
                              "script": "Show the contract on a desk. Say what the missing clause was. Show the new overalls on a hanger and say what changed.", "visual_direction": "Close-up of the contract, then a wide shot of the overalls on a hanger in daylight.",
                              "cta": "See the overalls at the link."}]}


def scope_line(args, slugs, stage):
    """FOLLOW-UP 61 item 9 (secondary scoping): a single brand input means the stage touches that ONE brand only; the line states input and scope, and a mismatch is printed loud (never silently widened)."""
    one = str(getattr(args, "brand", "all")) != "all"
    ok = (len(slugs) == 1) if one else True
    return f"secondary scope: {stage}: brand input '{getattr(args, 'brand', 'all')}' -> brands touched: {', '.join(slugs) or 'none'}" + ("" if ok else f"  !! SCOPE LEAK: a single brand was asked but {len(slugs)} would run") + (" (single brand: items adapted for other brands are not read)" if one else " (all brands)")


def unknown_brand(args):
    """FOLLOW-UP 62 (Inspiration #24 said 'Brand prabhat; bank 0 entries'): a brand input that is not a folder of brands/ is refused BEFORE any work, naming the brands that exist. Nothing in this repository writes
    brands/prabhat/...: a name that is not a real brand can only arrive as the dispatch input, and the run used to carry on with an empty bank for it. '' when the input is fine."""
    brand = str(getattr(args, "brand", "all") or "all")
    if brand == "all":
        return ""
    real = list_brand_slugs(args.brands_dir)
    return "" if (brand in real or (Path(args.brands_dir) / brand).is_dir()) else f"brand '{brand}' is not a brand of this repository (brands/ holds: {', '.join(real) or 'none'}): nothing was run, nothing was saved. Dispatch again with one of these names or 'all'."


def _slugs(args):
    return list_brand_slugs(args.brands_dir) if getattr(args, "brand", "all") == "all" else [args.brand]


def _golden_extra(brands_dir, slug):
    path = Path(brands_dir) / slug / "golden.yaml"
    if not path.is_file():
        return []
    data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    return [c for c in (data.get("cases") or []) if isinstance(c, dict) and c.get("text") and c.get("expect") in ("pass", "flag")]


def _github_fetch(url):
    import os
    import urllib.request
    req = urllib.request.Request(url, headers={"User-Agent": "contentintel", "Accept": "application/vnd.github+json", **({"Authorization": "Bearer " + os.environ["GITHUB_TOKEN"]} if os.environ.get("GITHUB_TOKEN") else {})})
    with urllib.request.urlopen(req, timeout=30) as resp:
        return resp.read().decode("utf-8")


def _github_head(repo):
    """The newest commit of a repository: GitHub's API first, and `git ls-remote` when the API refuses (its anonymous limit is low and shared); a person's token lifts the limit."""
    import json
    import subprocess
    try:
        return json.loads(_github_fetch(f"https://api.github.com/repos/{repo}/commits/HEAD"))["sha"]
    except Exception:                                                                    # noqa: BLE001
        out = subprocess.run(["git", "ls-remote", f"https://github.com/{repo}.git", "HEAD"], capture_output=True, text=True, timeout=60, check=True).stdout.split()
        if not out or len(out[0]) != 40:
            raise RuntimeError(f"no commit id for {repo}")
        return out[0]


def _default_finder(args, store):
    """The still picker (stills.py): the product's own pictures, the brand site's pictures that match the shot, then a picture generated for the shot. No stock library, no competitor pictures."""
    from . import research_tools as RT
    from . import stills as STL
    from .brands import load_brand
    brand = load_brand(args.brand, args.brands_dir)
    latest = store.load_latest(args.brand) or {}
    return STL.build_finder(brand, latest.get("products") or {}, aspect_of=lambda board: (board or {}).get("aspect", "9:16"), get=lambda url: RT.default_get(url, headers={"Accept": "text/html,application/xhtml+xml"}, timeout=30))


def run_storyboard(args, store, now, finder=None, render_fetch=None, render_runner=None, remotion_runner=None, drive_client=None):
    """Stage 7 layer 1 for one brand: a storyboard per concept of a brief, checked and given styleframes; saved as data/<brand>/extras/storyboard.json and storyboard.html."""
    from . import brief as BR
    from . import canon as canon_mod
    from . import rules as rules_mod
    if args.brand == "all":
        print("storyboard: name one brand (--brand)")
        return 1
    records = store.list_briefs(args.brand)
    record = next((r for r in records if r["id"] == args.brief_id), None) if args.brief_id else (records[-1] if records else None)
    if record is None:
        print(f"storyboard: {'there is no brief ' + args.brief_id if args.brief_id else 'no brief has been made for this brand yet'}: make one first (Brief workflow)")
        return 1
    content = record.get("content")
    if not content or not content.get("concepts"):
        print(f"storyboard: {record['id']} has no saved content (briefs made before Update 73 v4 kept none): make the brief again")
        return 1
    concepts = list(enumerate(content["concepts"], start=1))
    if args.concept:
        concepts = [c for c in concepts if c[0] == args.concept]
        if not concepts:
            print(f"storyboard: {record['id']} has {len(content['concepts'])} concept(s), not {args.concept}")
            return 1
    rules_path = Path(getattr(args, "briefs_dir", "briefs")) / str(record.get("brief", "")) / "rules.yaml"
    ruleset = rules_mod.load_ruleset(rules_path) if rules_path.is_file() else None
    reg = canon_mod.Registry(store.data_dir, args.brand)
    gate = (lambda b: BR.gate_violations(b, reg)) if (reg.state()["canon"] or reg.state()["claims"]) else None
    lib = F.load_library(CONN.external_dir(), brand=args.brand, brands_dir=getattr(args, "brands_dir", "brands"))          # this brand's own patterns count in its storyboard check too
    finder = finder or (_default_finder(args, store) if args.stills else None)
    boards = []
    for no, concept in concepts:
        board = SB.build(concept, brief_id=record["id"], concept_no=no)
        findings = SB.check(board, lib, rules=ruleset, claim_gate=gate)
        got = SB.add_styleframes(board, finder) if finder else 0
        board["findings"], board["styleframes"] = findings, got
        errors = [f for f in findings if f["severity"] == "error"]
        board["status"] = "blocked" if errors else "ok"                                   # one blocked concept is flagged and left out of the ready ones; it never stops the others from being storyboarded and saved
        print(f"{args.brand}: {record['id']} concept {no}{'' if board['concept'] == f'Concept {no}' else ' (' + board['concept'] + ')'}: {len(board['shots'])} shot(s), {board['total_seconds']} s of {board['target_seconds']} s, {got} styleframe(s)" + (" (stills off)" if not finder else "") + f", {len(errors)} error(s), {len(findings) - len(errors)} warning(s)")
        for f in findings:
            f["where"] = f"concept {no}: {f['where']}" if not str(f["where"]).startswith("concept ") else f["where"]            # F14 item 18: every finding names ITS concept, so a run of several boards never shows two "shot 1" lines with no owner
        for f in findings[:8]:
            print(f"  {f['severity']}: {f['where']}: {f['message']}")
        boards.append(board)
    blocked = [b for b in boards if b["status"] == "blocked"]
    worst = 1 if boards and len(blocked) == len(boards) else 0                          # the run fails only when NOTHING could be storyboarded cleanly
    print(f"{args.brand}: {len(boards) - len(blocked)} of {len(boards)} concept(s) storyboarded cleanly" + (f"; BLOCKED and flagged, not ready: concept(s) {', '.join(str(b['concept_no']) for b in blocked)} (fix the brief, or revise it, then run this again for them: --concept N)" if blocked else ""))
    store.write_extra(args.brand, "storyboard", {"generated_at": now, "brief": record["id"], "rules_version": record.get("rules_version"), "library": lib.source,
                                                 "ready": [b["concept_no"] for b in boards if b["status"] == "ok"], "blocked": [b["concept_no"] for b in blocked], "boards": boards})
    html_path = store._brand_file(args.brand, "extras", "storyboard.html")
    html_path.parent.mkdir(parents=True, exist_ok=True)
    html_path.write_text("\n<hr>\n".join(SB.render_html(b, b["findings"]) for b in boards), encoding="utf-8")
    print(f"{args.brand}: saved data/{args.brand}/extras/storyboard.json and storyboard.html")
    if getattr(args, "render", True) and any(b["status"] == "ok" for b in boards):                       # F17 item 26: Stage 7 layer 2, the clips
        worst = max(worst, _render_clips(args, boards, render_fetch, render_runner, now=now, remotion_runner=remotion_runner, drive_client=drive_client))
    return worst


def _render_clips(args, boards, fetch=None, runner=None, now="", remotion_runner=None, drive_client=None):
    """Each ready storyboard to out/storyboard/<brand>/: concept-N.mp4 (ffmpeg, layer 2) and concept-N-remotion.mp4 (Remotion, layer 3, timed), per --engine (both by default). The workflow uploads that folder as a run artifact and each clip is also copied to the brand's
    Drive folder (Drafts). A missing ffmpeg, a missing Remotion or a failed render is said, never silent, and turns the run red; the other engine's clip is still made. A test hands its own `runner`/`remotion_runner`; with only `runner` set the Remotion and Drive steps are not run."""
    import shutil
    import subprocess
    import urllib.request
    from . import remotion_render as RR
    from . import storyboard_render as SR
    engine = getattr(args, "engine", "ffmpeg")                                     # the command line defaults to both; a caller that does not say (the older tests) keeps the layer-2 draft only
    real = runner is None
    do_ffmpeg = engine in ("both", "ffmpeg")
    do_remotion = engine in ("both", "remotion") and (real or remotion_runner is not None)
    if do_ffmpeg and real and not shutil.which("ffmpeg"):
        print(f"{args.brand}: clips NOT rendered: ffmpeg is not installed here (the Storyboard workflow installs it)")
        return 1
    def default_fetch(url):
        if not url.startswith("https://"):
            raise ValueError("only https pictures are read")
        with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "KelsonResearchBot/1.0"}), timeout=30) as resp:   # noqa: S310
            return resp.read(8 * 1024 * 1024)
    outdir = Path(getattr(args, "render_dir", "out/storyboard")) / args.brand
    bad, made = 0, []
    for b in boards:
        if b["status"] != "ok":
            continue
        if do_ffmpeg:
            try:
                r = SR.render_board(b, outdir, fetch or default_fetch, runner=runner or subprocess.run)
                measured = SR.probe_seconds(r["video"]) if real else None
                print(f"{args.brand}: concept {b['concept_no']} clip: {r['shots']} shot(s), {r['with_still']} with a licensed still, {r['seconds']} s planned" + (f", {measured} s measured in the file" if measured else "") + f" -> {r['video']}" + (" | " + "; ".join(r["notes"]) if r["notes"] else ""))
                made.append({"label": f"concept {b['concept_no']} (ffmpeg draft)", "path": r["video"]})
            except SR.RenderError as exc:
                bad = 1
                print(f"{args.brand}: concept {b['concept_no']} clip NOT rendered: {exc}")
        if do_remotion:
            try:
                r = RR.render_board(b, outdir, fetch or default_fetch, runner=remotion_runner or subprocess.run, browser=getattr(args, "remotion_browser", "") or "")
                print(f"{args.brand}: concept {b['concept_no']} REMOTION clip: {r['shots']} shot(s), {r['with_still']} with a licensed still, {r['frames']} frames ({r['seconds']} s planned)" + (f", {r['measured']} s measured in the file" if r["measured"] else "")
                      + f"; render time {r['render_seconds']} s -> {r['video']}" + (" | " + "; ".join(r["notes"]) if r["notes"] else ""))
                made.append({"label": f"concept {b['concept_no']} (Remotion)", "path": r["video"]})
            except SR.RenderError as exc:
                bad = 1
                print(f"{args.brand}: concept {b['concept_no']} REMOTION clip NOT rendered: {exc}")
    if made and getattr(args, "keep_in_drive", False) and (real or drive_client is not None):
        print(f"{args.brand}: {_keep_clips(args, made, now, drive_client)}")
    return bad


def _keep_clips(args, made, now, drive_client=None):
    """Copy the rendered clips to the brand's Drive folder (Drafts), the way MoneyPrinterTurbo's drafts are. Says what happened; never raises."""
    from . import cli as CLI
    from . import draft_media as DM
    from . import drive as D
    if drive_client is None:
        try:
            drive_client, missing = CLI._drive()
        except D.DriveError as exc:
            return f"the clips were NOT copied to Drive ({str(exc)[:120]}); they stay in the run artifact for 14 days"
        if drive_client is None:
            return f"the clips were NOT copied to Drive: the {missing} secret is not set; they stay in the run artifact for 14 days"
    try:
        from .brands import load_brand
        name = load_brand(args.brand, args.brands_dir).name
    except Exception:                                                                       # noqa: BLE001
        name = args.brand
    got, errors = DM.keep_in_drive(drive_client, name, made, lambda p: Path(p).read_bytes(), now)
    return f"{len(got)} clip(s) kept in Drive ({name} / Drafts)" + (": " + "; ".join(f"{k} {v}" for k, v in got.items()) if got else "") + (f"; NOT kept: {'; '.join(f'{k}: {v}' for k, v in errors.items())}" if errors else "")


def _youtube_mechanism_search(api, now):
    """(query, n) -> (rows, said) from the official YouTube search (the most-viewed videos for a mechanism query), each row in the corpus video shape."""
    from .observatory import corpus as CORPUS

    def search(q, n):
        hits = api.search(q, "video", n)
        ids = [h.get("id", {}).get("videoId") for h in hits if isinstance(h.get("id"), dict) and h["id"].get("videoId")]
        return [CORPUS.video_record(it, now) for it in api.videos(ids)] if ids else [], "official YouTube search, most viewed"
    return search


def _web_mechanism_search(env, store=None, config_path="research.yaml"):
    """(query, site, n) -> (rows, said) from the public web search (Serper), or None with no SERPER_API_KEY. `site` '' is the open web; 'tiktok.com' and 'instagram.com' ask the search engine for the public pages it lists on that site.
    AUDIT-FIX C05: every search is checked against and charged to the shared Serper credit cap (research.yaml providers.serper_dev), like Research's own searches."""
    from .providers import build_serper
    from . import research as _R
    pool = build_serper(env)                                                                          # ANSWERS-4: every Serper key set (SERPER_API_KEY .. _4), rotated; out-of-credit keys are skipped inside
    if pool is None:
        return None
    provider = _R.counted(pool, store, "Inspiration / AI scout web", config_path=config_path)

    def search(q, site, n):
        query = f"site:{site} {q}" if site else f"{q} creative idea examples"
        hits = provider.search(query, num=n)
        return [{"title": h.title, "snippet": h.snippet, "url": h.url, "date": h.date} for h in hits], "public search, no login, no post opened"
    return search


def _load_shared_record(path, warn=True):
    """AUDIT-FIX C25: the saved Inspiration record, or {} when there is none yet. A record that exists but cannot be read (cut off, not JSON) is NOT silently taken as empty: it is copied to <name>.bak untouched (the
    owner can restore it), and a warning line says so; the run then carries on from an empty record, as it did before, so the lane keeps working."""
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {}
    except (OSError, ValueError) as exc:
        if warn:
            bak = path.with_name(path.name + ".bak")
            try:
                bak.write_bytes(path.read_bytes())
                kept = f"its bytes are kept untouched as {bak.name}"
            except OSError as exc2:
                kept = f"it could not be copied ({exc2.__class__.__name__})"
            print(f"::warning title=Inspiration record unreadable::{path} could not be read ({exc.__class__.__name__}: {str(exc)[:100]}); {kept}; this run starts from an empty record and its save replaces the unreadable file")
        return {}


def _job_client_for(client, job):
    """The routed client asking the lane ranked for ONE job; any other client is returned as it is."""
    return client.for_job(job) if callable(getattr(client, "for_job", None)) else client


def run_inspiration(args, store, now, client=None, archive=None):
    """F16 N4: the inspiration lane. References from outside the brands' own corner (the owner's inbox, public archive queries, posts the brand filter set aside) are judged on creative MECHANISM and adapted to EVERY brand
    folder; saved as data/_shared/inspiration.json (proposals only). Brand-agnostic: the brand list is the folders under brands/."""
    from . import inspiration as INS
    from . import reddit_archive as RA
    cfg = INS.load_config(getattr(args, "inspiration_config", INS.CONFIG))
    _t0 = time.monotonic()                                                                              # FOLLOW-UP 56 (Inspiration #21, 22-minute limit built in v54, run still cancelled with an EMPTY summary): the clock now starts HERE, so gathering, the top-up passes and the scout all count against the one time limit, not only the judging loop
    _over = lambda minutes: (time.monotonic() - _t0) > float(minutes) * 60                              # noqa: E731
    if not cfg["enabled"]:
        print("inspiration: switched off in inspiration.yaml")
        return 0
    _bad = unknown_brand(args)
    if _bad:
        print(f"inspiration: {_bad}")
        print(f"::error title=Unknown brand::{_bad}")
        return 1
    slugs = _slugs(args)                                                                                     # FOLLOW-UP 61 item 9 (secondary scoping): a single brand input scopes the stage to THAT brand (it used to read every brand's folder and adapt for all of them, whatever the input)
    from .brands import roster_lines as _roster
    for _l in _roster(args.brands_dir, "sheets.yaml", args.data_dir):                                       # FOLLOW-UP 65 item 3a
        print(_l)
    brands = [INS.brand_input(slug, args.data_dir, args.brands_dir) for slug in slugs]
    print(scope_line(args, slugs, "AI scout / inspiration"))                                              # FOLLOW-UP 61 (secondary scoping): the brand input and the brands this stage will touch, said before any work
    from . import youtube_collect as YT
    yt_api = YT.default_api(os.environ, args.data_dir, now)
    yt_search = None if yt_api is None else _youtube_mechanism_search(yt_api, now)                      # FOLLOW-UP 37 item 1: YouTube is a source of mechanism references (official API, same item shape); no key means the line says so
    day = int(now[8:10]) + 31 * int(now[5:7]) if len(str(now)) >= 10 else 0
    from .store import Store as _Store
    _budget, _budget_line = INS.budget_minutes(cfg, os.environ)                                         # AUDIT-FIX C09: the whole-run limit, kept STEP_MARGIN_MINUTES under the workflow step's own limit when the step says it
    print(_budget_line)
    cfg = {**cfg, "max_minutes": _budget}                                                                # AUDIT-FIX C09: every later use of max_minutes (the judging limit, its TIME LIMIT lines) is the budget actually used
    _brk = INS.SourceBreaker(cfg.get("source_breaker", True))                                            # AUDIT-FIX C06: one breaker for the whole run (first gather, top-ups, scout)
    _asked = set()                                                                                       # AUDIT-FIX C08: the archive queries asked in this run
    _find_end = INS.find_deadline(cfg, _t0)                                                              # AUDIT-FIX C09: the gathering starts no new query after this
    web_search = _web_mechanism_search(os.environ, store if store is not None else _Store(args.data_dir), getattr(args, "research_config", "research.yaml"))                                                       # FOLLOW-UP 38 item 1: the open web, TikTok and Instagram through the public search (Serper), same item shape
    refs, notes = INS.gather(cfg, args.data_dir, slugs, archive or (lambda q, n: RA.search(q, n)), youtube_search=yt_search, day_number=day, web_search=web_search, breaker=_brk, deadline=_find_end, asked=_asked)
    # FOLLOW-UP 52 (Inspiration #17: the fixed queries returned 48 references, ALL already kept or set aside, so nothing was judged): when too few are NEW, the next rotating windows of the same query lists are read as well (owner control: topup_min_fresh / topup_passes in inspiration.yaml, ON by default)
    _prev = _load_shared_record(Path(args.data_dir) / INS.SHARED)                                         # AUDIT-FIX C25: an unreadable record is said and kept as .bak, never silently taken as empty
    _known = {i.get("id") for i in _prev.get("items", [])} | {i.get("url") for i in _prev.get("items", []) if i.get("url")} | {a.get("id") for a in _prev.get("set_aside", []) if isinstance(a, dict)} | {a.get("url") for a in _prev.get("set_aside", []) if isinstance(a, dict) and a.get("url")}
    _fresh = lambda rows: [r for r in rows if r["id"] not in _known and not (r.get("url") and r["url"] in _known)]          # noqa: E731
    _n_fresh = len(_fresh(refs))
    print(f"inspiration top-up: {_n_fresh} of {len(refs)} gathered reference(s) are new (wanted at least {cfg['topup_min_fresh']})")
    for _pass in range(1, int(cfg["topup_passes"]) + 1):
        if _n_fresh >= int(cfg["topup_min_fresh"]):
            break
        if _over(float(cfg.get("find_minutes", 8)) - float(cfg.get("scout_reserve_minutes", 3))):                    # FOLLOW-UP 59 (Inspiration #24: the top-up passes used the whole finding budget and the scout was skipped: 0 usable angles): the scout's minutes are RESERVED, the top-ups stop before them
            print(f"inspiration: TIME LIMIT: the finding stage keeps its last {cfg.get('scout_reserve_minutes', 3)} minute(s) of {cfg.get('find_minutes', 8)} for the AI scout; the next top-up passes are skipped so the scout and the judging still have their time")
            break
        _more, _more_notes = INS.gather(cfg, args.data_dir, slugs, archive or (lambda q, n: RA.search(q, n)), youtube_search=yt_search, day_number=day + _pass, web_search=web_search, breaker=_brk, deadline=_find_end, asked=_asked)
        notes.extend(n for n in _more_notes if str(n).startswith(("inspiration: archive:", "inspiration: finding-stage time limit")))          # AUDIT-FIX C08/C09: what a top-up pass skipped is said too
        _have = {r["id"] for r in refs}
        _added = [r for r in _more if r["id"] not in _have]
        refs = refs + _added
        _n_fresh = len(_fresh(refs))
        print(f"inspiration top-up pass {_pass}: the next query windows gave {len(_added)} more reference(s); {_n_fresh} new in all")
    print(f"inspiration: {len(refs)} reference(s) to judge from {len({r['source'] for r in refs})} source kind(s); {len(brands)} brand(s) to adapt for")
    for n in notes[:6]:
        print(n if str(n).startswith("inspiration:") else f"inspiration: {n}")                                    # AUDIT-FIX L16: a note that already starts with "inspiration:" is not prefixed twice
    for n in notes[6:]:
        if n.startswith(("inspiration: YouTube", "inspiration: web", "inspiration: where the candidates came from",
                         "inspiration: handed on", "inspiration: archive:", "inspiration: finding-stage time limit")):                 # the YouTube source and the per-source counts are always shown, never cut by the six-line cap; AUDIT-FIX C07/C08/C09: and the fair cut, the archive's top-up line and the finding-stage limit
            print(n)
    if client is None:
        from . import cli as CLI
        client = CLI._job_client(CLI._routed(CLI._claude(__import__("contentintel.collectors", fromlist=["x"]).load_collector_settings(getattr(args, "research_config", "research.yaml"))), "planning", args, store), "inspiration")
    if client is None:
        print("inspiration: no model is available in this run (no free provider credential and no Claude key), so nothing was judged")
        return 1
    from . import scout as SCOUT
    sc = SCOUT.controls(cfg)
    print(SCOUT.controls_line(sc))
    scout_refs, scout_angles, scout_state = [], [], SCOUT.load_state(args.data_dir)
    if sc["scout_enabled"] and _over(float(cfg.get("find_minutes", 8)) + 1.0):                                  # the reserved minutes are the scout's: it is only skipped when even those are gone (gathering alone ran past the budget)
        print(f"inspiration scout: skipped, the finding stage already used its {cfg.get('find_minutes', 8)} minute(s) (+1); the fixed-query route carries on alone and the scout runs again next time")
        sc = {**sc, "scout_enabled": False}
    if sc["scout_enabled"]:                                                                                # FOLLOW-UP 43 section 8: the AI scout; a failure of any part leaves the fixed-query route to carry on alone
        scout_client = _job_client_for(client, SCOUT.JOB)
        print(SCOUT.staleness_line(scout_state, now, sc))
        try:
            evidence = [SCOUT.brand_evidence(b["slug"], args.data_dir, args.brands_dir, now, b, angles=sc["scout_angles"]) for b in brands]
            from . import gap_matrix as _GM
            _stored = [" ".join(str(i.get(k) or "") for k in ("mechanism", "concept", "hook_line", "angle", "title")) for _its in _GM.load_banks(args.data_dir).values() for i in _its]
            _derived, _dlate = INS.bounded_map(lambda _x: SCOUT.derive(scout_client, evidence, now, scout_state, sc, stored=_stored), [0], 1,
                                               _t0 + (float(cfg.get("find_minutes", 8) or 8) + 1.0) * 60 + INS.CALL_GRACE_SECONDS)      # AUDIT-FIX C09: the angle call is waited for until the finding stage's end (+1 minute, + the call grace) at most
            if _dlate:
                raise TimeoutError("the angle derivation was still running at the end of the finding stage")
            scout_angles, sl = _derived[0]
            for line in sl:
                print(line)
            print(SCOUT.chosen_line(str(Path(args.data_dir) / "_shared"), str(getattr(scout_client, "last_route", "") or "")))
            if scout_angles:
                print("inspiration scout angles this run: " + " | ".join(a["angle"] for a in scout_angles))
                scout_refs, fl = SCOUT.follow_threads(scout_client, scout_angles, cfg, sc, {INS._key(r["title"] or r["text"]) for r in refs},
                                                      archive or (lambda q, n: RA.search(q, n)), yt_search, web_search, breaker=_brk, say=print)          # AUDIT-FIX C06 + C09: the run's breaker, and each line printed as it happens
                refs = SCOUT.merge(refs, scout_refs)
        except Exception as exc:                                                                           # noqa: BLE001 - the scout never fails the run
            print(f"inspiration scout: failed ({exc.__class__.__name__}: {str(exc)[:100]}); the fixed-query route carries on alone this run")
            scout_refs, scout_angles = [], []
    else:
        print("inspiration scout: switched off in inspiration.yaml (scout_enabled: false); the fixed-query route runs alone")
    if _brk.summary():
        print(_brk.summary())
    path = Path(args.data_dir) / INS.SHARED
    previous = _load_shared_record(path, warn=False)                                                     # AUDIT-FIX C25: an unreadable record was already said (and kept as .bak) at the first read above
    run_cfg = {**cfg, "max_minutes": max(1.0, float(cfg.get("max_minutes", 22) or 22) - (time.monotonic() - _t0) / 60)}          # what is left of the whole limit goes to judging (AUDIT-FIX C09: cfg max_minutes is the step-aware budget, set above)
    if scout_refs:
        extra = min(len(scout_refs), sc["scout_extra_judged"])
        run_cfg = {**run_cfg, "max_judged": cfg["max_judged"] + extra}
        print(f"inspiration scout: judging cap {cfg['max_judged']} + {extra} for the scout's candidates = {run_cfg['max_judged']} (the two routes alternate in one list, so neither halves the other; owner control scout_extra_judged)")
    def _checkpoint(items_so_far, aside_so_far, progress=None):                                               # FOLLOW-UP 61 item 4: the partial result is merged into the shared record and written at once (atomic replace); FOLLOW-UP 71 item 10: and so is the progress (gathered, judged, mechanism-kept, marketing-kept, adapted) with the unfinished kept references
        part = dict(previous)
        ids = {i["id"] for i in items_so_far}
        part["items"] = list(items_so_far) + [i for i in previous.get("items", []) if i.get("id") not in ids]
        part["set_aside"] = INS._unique_aside(list(aside_so_far), [a for a in previous.get("set_aside", []) if isinstance(a, dict)])[:INS.SET_ASIDE_KEEP]
        part["updated_at"] = now
        part["checkpoint"] = {"at": now, "kept_this_run": len(items_so_far), "set_aside_this_run": len(aside_so_far), **({"progress": {k: v for k, v in progress.items() if k != "pending"}} if progress else {})}
        if progress is not None:
            part["pending"] = progress.get("pending") or []
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(part, indent=1, sort_keys=True, ensure_ascii=False), encoding="utf-8")
        tmp.replace(path)
    record, lines = INS.run(run_cfg, client, refs, brands, now, previous=previous, say=print, checkpoint=_checkpoint)          # AUDIT-FIX C09: each line is printed the moment it is written (say=print), not all at the end
    gathered = {}
    for r in refs:
        gathered[r["source"]] = gathered.get(r["source"], 0) + 1
    said = {}
    if yt_search is None:
        said["youtube"] = "YOUTUBE_API_KEY is not set in this run (the key's name only; nothing was asked)"
    if web_search is None:
        for s in ("web", "tiktok", "instagram"):
            said[s] = "SERPER_API_KEY is not set in this run (nothing was asked)"
    else:
        for n in notes:
            if str(n).startswith("inspiration: web query") and "failed" in str(n):
                said.setdefault("web", "a search failed this run: " + str(n)[:140])
    if scout_angles:
        a_lines, a_res = SCOUT.angle_lines(scout_refs, record)
        for line in a_lines:
            print(line)
        SCOUT.save_state(args.data_dir, now, scout_state, scout_angles, a_res, sc)
    for line in INS.source_lines(record, gathered, said):                                                  # FOLLOW-UP 39 item 1: per source, from the saved record, a 0 always has its exact reason
        print(line)
    from . import quality as _Q
    _new = [i for i in record.get("items", []) if str(i.get("found_at") or "") >= now[:10]]                  # FOLLOW-UP 53 (Inspiration #18: 5 new top items, ALL Christmas YouTube): the breadth of what was kept in THIS run is printed, with a warning when one theme or one source dominates
    _line, _warn = _Q.breadth(_new)
    if _line:
        print(_line)
    if _warn:
        print(f"::warning title=Inspiration breadth::{_warn}")
    from .store import _write_text as _atomic_text
    _atomic_text(path, json.dumps(record, indent=1, sort_keys=True, ensure_ascii=False))                   # AUDIT-FIX C25: written to a temporary file and moved into place, so a kill during the write can never leave a cut-off record
    judged_now = int(record.get("judged_this_run", 0) or 0)
    _new_items = [i for i in record.get("items", []) if str(i.get("found_at") or "") >= now[:10]]
    print("inspiration per brand (kept this run, adapted for that brand; the names are the brands of brands/): " + ", ".join(f"{b['slug']} {sum(1 for i in _new_items if b['slug'] in (i.get('adapted') or {}))}/{len(_new_items)}" for b in brands))          # FOLLOW-UP 65 item 3a: per-brand counts under the real brand names
    if judged_now == 0:                                                                                      # FOLLOW-UP 52 (Inspiration #17: SUCCESS, judged 0, kept 0): never a plain green with nothing judged
        fresh_n = len([r for r in refs if r["id"] not in _known and not (r.get("url") and r["url"] in _known)])
        why = (f"only {fresh_n} of the {len(refs)} gathered reference(s) were new (the rest were already kept or set aside), even after {int(cfg['topup_passes'])} top-up pass(es)" if fresh_n < 1
               else "new references were gathered but none reached judging (see the lines above)")
        print(f"inspiration: RESULT PARTIAL: 0 judged, 0 kept in this run: {why}; the scout gave {len(scout_angles)} usable angle(s)")
        print(f"::warning title=Inspiration judged nothing::0 references judged: {why}")
    elif any("TIME LIMIT" in str(l) for l in lines):
        print(f"inspiration: RESULT PARTIAL: {judged_now} judged this run and saved; the whole-run time limit stopped new work (see the TIME LIMIT lines): the rest waits for the next run, nothing judged was lost")
    else:
        print(f"inspiration: RESULT OK: {judged_now} judged this run")
    from . import run_compare as RC                                                       # FOLLOW-UP 64 item 2: kept now against the previous Inspiration run, with examples
    _kept_now = [it for it in record.get("items", []) if str(it.get("found_at") or "") >= now[:10]]
    for _l in RC.compare(args.data_dir, "inspiration", getattr(args, "brand", "all") or "all", now, now[:10],
                         {"kept": {"taken": judged_now, "kept": len(_kept_now), "examples": [str(it.get("title") or it.get("idea") or it.get("url") or it.get("id")) for it in _kept_now]}}):
        print(_l)
    return 0


def run_collect_methods(args, store, now):
    """FOLLOW-UP 52: the per-method result of ONE Collect run (primary collectors vs the secondary AI loop). --since is the run's start time."""
    from . import two_way as TW
    since = str(getattr(args, "since", "") or "") or (now[:10] + "T00:00:00Z")
    slugs = _slugs(args)
    lines, _totals = TW.rollup(store.data_dir, slugs, since)
    from . import ab_prefetch as AB                                                       # FOLLOW-UP 63 item 6: the A/B pre-fetch arm and its no-regression comparison, printed on every Collect result
    from . import run_compare as RC                                                       # FOLLOW-UP 64 item 2 (audit item 25): a compare line against the previous Collect, per method, with examples
    _cmp = RC.compare(store.data_dir, "collect", getattr(args, "brand", "all") or "all", since, now[:10],
                      {"primary": {"taken": _totals[TW.PRIMARY][0], "kept": _totals[TW.PRIMARY][1], "examples": TW.run_examples(store.data_dir, slugs, since, TW.PRIMARY)},
                       "ai": {"taken": _totals[TW.SECONDARY][0], "kept": _totals[TW.SECONDARY][1], "examples": TW.run_examples(store.data_dir, slugs, since, TW.SECONDARY)}})
    from .brands import roster_lines as _roster
    for line in _roster(args.brands_dir, "sheets.yaml", store.data_dir):                      # FOLLOW-UP 65 item 3a: the brands this Collect is about, from the one source, first
        print(line)
    from . import brand_guard as _BG                                                          # FOLLOW-UP 71 item 4: the READ-ONLY wrong-brand guard inside this live run (Collect, Brief, Sheets and Sync call it the same way)
    print(_BG.live_check_line("Collect", store.data_dir, args.brands_dir))
    from . import apify_gateway as _GWs                                                       # AUDIT-FIX C29: the summary has no Apify keys: it reports the live cap the Collect step recorded, not "FALLBACK ... cap is reached"
    _src_line = _GWs.adopt_recorded_live(now[:10])
    if _src_line:
        print(_src_line)
    for line in lines + TW.method_accounting(store.data_dir, _totals, since) + AB.finish(store.data_dir, _totals, since, now[:10]) + _cmp + [TW.inspiration_line(store.data_dir, since), TW.apify_cap_line(store.load_usage(), now[:7], today=now[:10])] + TW.apify_gateway_lines(store.load_usage(), now[:7], now[:10]) + _platform_lines(store, since, now):
        print(line)
    return 0


def _platform_lines(store, since, now):
    """ANSWERS L (1 Jan 2027, owner requirement): the owner's $25 plan against the live pool, spent/cap per platform this month, and cost per kept item per platform this run (the reads are already saved by the Collect step)."""
    from . import apify_platforms as APL
    return APL.reconcile_lines(now[:10], store.data_dir, calls=[]) + APL.run_lines(store.data_dir, since, now[:10])


def _brand_name(args, slug):
    try:
        from .brands import load_brand
        return load_brand(slug, args.brands_dir).name
    except Exception:                                                                    # noqa: BLE001 - a name is only used to leave the brand's own words out of the theme check
        return slug


def run_secondary_intake(args, store, now):
    """FOLLOW-UP 53 gap 2: the AI scout's adapted references become LABELLED Idea Bank items ('AI scout angle: ...'), so the secondary way has a real count."""
    from . import ai_secondary as AS, ideabank as IB, quality as Q
    cfg = Q.load_config(getattr(args, "quality_config", Q.CONFIG))
    if not cfg["enabled"]:
        print("secondary intake: switched off in quality.yaml")
        return 0
    _bad = unknown_brand(args)
    if _bad:
        print(f"secondary intake: {_bad}")
        print("SECONDARY_ADDED=0")
        return 1
    refs, total = AS.load_inspiration(store.data_dir), 0
    print(scope_line(args, _slugs(args), "AI scout intake"))
    try:
        min_rel = IB.load_settings(getattr(args, "research_config", "research.yaml")).min_relevance
    except Exception:                                                                    # noqa: BLE001 - the keep line falls back to the shipped default
        min_rel = 50
    reuse = {}                                                                           # reference id -> brands it has fed in this run (the gate caps and reports it)
    from . import dup_judge as DJ
    _judge_report = {}
    _judge = None
    try:
        from . import cli as _CLI
        _jc = _CLI._routed(_CLI._NoClaude(), "autoseeds", args, store)                    # FOLLOW-UP 57: the ambiguous-duplicate judge is wired: free pool only (never Claude), its own ranked lane duplicate_judge_json
        _jc = _jc.for_job("duplicate_judge") if callable(getattr(_jc, "for_job", None)) else None
        _judge = DJ.make_judge(_jc, report=_judge_report) if _jc is not None else None
    except Exception as _exc:                                                              # noqa: BLE001 - without a judge the gate stores ambiguous pairs labelled, as before
        print(f"duplicate judge: not available ({_exc.__class__.__name__}); ambiguous pairs are stored and labelled for a person")
    for slug in _slugs(args):
        bank = IB.normalise_bank(store.read_ideabank(slug))
        new, c = AS.intake(bank, refs, slug, now, min_resonance=cfg["ai_min_resonance"], min_relevance=min_rel, max_new=cfg["ai_max_new_per_run"], wildcard_min_resonance=cfg["wildcard_min_resonance"], reuse=reuse, judge=_judge)
        print(f"duplicate gate: {slug}: AI scout: read {len(refs)} reference(s) -> already in this bank {c['already']} -> same mechanism and angle {c['same_mechanism']} -> reference reuse capped {c['reuse_capped']} -> ambiguous stored-labelled {c['ambiguous']} -> genuinely new stored {c['added']}")
        try:                                                                                 # FOLLOW-UP 71 item 5: the AI way's intake causes are kept apart from the primary's, so the Collect reconcile can name them (known, same mechanism, reuse cap, ambiguous, empty source)
            import json as _json
            from pathlib import Path as _P
            _path = _P(store.data_dir) / "_shared" / "secondary_intake_last.json"
            try:
                _doc = _json.loads(_path.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                _doc = {}
            _doc[slug] = {"at": now, "refs": len(refs), "counts": {k: int(v) for k, v in c.items() if isinstance(v, (int, float)) and not isinstance(v, bool)}}
            _path.parent.mkdir(parents=True, exist_ok=True)
            _path.write_text(_json.dumps(_doc, indent=1, sort_keys=True), encoding="utf-8")
        except Exception:                                                                    # noqa: BLE001 - a help for the summary, never a stop
            pass
        if new:
            store.write_ideabank(slug, bank)
        total += len(new)
        print(f"secondary intake: {slug}: {c['added']} AI scout item(s) added to the Idea Bank as 'AI scout angle: ...' ({c['wildcard']} labelled wildcard; {c.get('fresh', 0)} made from references found in this run, {c.get('stored', 0)} from the stored list); skipped: {c['already']} already there, {c['below_resonance']} under the resonance line {cfg['ai_min_resonance']}, {c['not_adapted']} not adapted for this brand; {len(refs)} Inspiration reference(s) read")
    if reuse:
        multi = sum(1 for n in reuse.values() if n > 1)
        print(f"duplicate gate: AI scout reuse: {sum(reuse.values())} row(s) came from {len(reuse)} unique reference(s); {multi} reference(s) fed more than one brand (each brand adapts a reference once; the cap per run is in quality.yaml duplicate_gate.reference_reuse_cap)")
    print(DJ.report_line(_judge_report) if _judge is not None else "duplicate judge: no pool route is configured for it in this run; ambiguous pairs are stored and labelled for a person")
    print(f"SECONDARY_ADDED={total}")
    return 0


def run_quality(args, store, now):
    """FOLLOW-UP 53: label and rank each brand's Idea Bank (lane, age, near-copy cluster, surfaced rank, exploration) and print the diversity facts. Never removes anything."""
    from . import ideabank as IB, quality as Q
    cfg = Q.load_config(getattr(args, "quality_config", Q.CONFIG))
    if not cfg["enabled"]:
        print("quality layer: switched off in quality.yaml")
        return 0
    since = str(getattr(args, "since", "") or "") or (now[:10] + "T00:00:00Z")
    for slug in _slugs(args):
        bank = IB.normalise_bank(store.read_ideabank(slug))
        before = {k: (v.get("state"), v.get("approved")) for k, v in bank["items"].items()}
        taken = sum(1 for v in bank["items"].values() if str(v.get("added_at") or "") >= since and not str(v.get("method") or "").lower().startswith("ai"))
        try:
            lines, warns = Q.run(bank, slug, _brand_name(args, slug), since, now, cfg)
        except Exception as exc:                                                         # noqa: BLE001 - the layer failing never touches the primary result
            print(f"quality layer: {slug}: FAILED and skipped ({type(exc).__name__}: {str(exc)[:120]}); the primary result stands untouched")
            continue
        changed = sum(1 for k, v in bank["items"].items() if before.get(k) != (v.get("state"), v.get("approved")))
        store.write_ideabank(slug, bank)
        for line in lines:
            print(line)
        print(f"quality layer: {slug}: primary taken in this run: {taken}; items whose state or decision the layer changed: {changed} (it only labels and ranks)")
        for w in warns:
            print(f"::warning title=Quality concentration::{w}")
            print(f"CONCENTRATION WARNING: {w}")
    return 0


def run_intel(args, store, now, fetch=None, head=None):
    if args.action == "secondary-intake":
        return run_secondary_intake(args, store, now)
    if args.action == "quality":
        return run_quality(args, store, now)
    if args.action == "collect-methods":
        return run_collect_methods(args, store, now)
    if args.action == "inspire":
        return run_inspiration(args, store, now)
    if args.action == "storyboard":
        return run_storyboard(args, store, now)
    if args.action == "refresh-library":
        res = F.refresh(fetch or _github_fetch, now, golden=lambda lib: V.run_golden(lib), head=head or (None if fetch else _github_head))
        for line in res["lines"]:
            print(line)
        print(f"library refresh: {res['status']}; checked {now[:10]}")
        return 0 if res["status"] in ("up to date", "updated") else 1
    lib = F.load_library(CONN.external_dir())
    if args.action == "golden":
        res = V.run_golden(lib)
        print(f"golden set: {res['checked']} case(s) against the validator bank; library: {lib.source}")
        for line in res["failures"]:
            print(f"  FAILED: {line}")
        for line in res["library_mismatches"][:10]:
            print(f"  library mismatch (the example and the pattern come from the library, not from us): {line}")
        if len(res["library_mismatches"]) > 10:
            print(f"  ... and {len(res['library_mismatches']) - 10} more library mismatch(es)")
        print("golden set: " + ("PASSED" if not res["failures"] else f"FAILED ({len(res['failures'])})"))
        return 0 if not res["failures"] else 1
    if args.action == "gate":
        bad = 0
        for slug in _slugs(args):
            res = V.run_golden(lib, _golden_extra(args.brands_dir, slug))
            found = V.brief_bank(SAMPLE_BRIEF, lib)
            errors = [f for f in found if f["severity"] == "error"]
            ok = not res["failures"] and not errors
            bad += 0 if ok else 1
            print(f"{slug}: {'PASSED' if ok else 'FAILED'}: the same validator bank, sample brief and golden set as every other brand ({res['checked']} case(s), {len(errors)} error(s) on the sample brief)"
                  + "".join(f"\n  {x}" for x in res["failures"] + [e['message'] for e in errors]))
        print("brand gate: " + ("every brand passes with no brand-specific code" if not bad else f"{bad} brand(s) FAILED"))
        return 0 if not bad else 1
    reports = []
    for slug in _slugs(args):
        bank = store.read_ideabank(slug) or {"items": {}}
        blib = F.load_library(CONN.external_dir(), brand=slug, brands_dir=getattr(args, "brands_dir", "brands"))          # F17 14(a): THIS brand's own patterns (brands/<slug>/formula_overrides.json); the one shared library above never read them, so coverage did not lift
        print(f"{slug}: {F.override_count(blib, slug, getattr(args, 'brands_dir', 'brands'))}")
        rep = F.build_report(slug, bank, blib, now, top=max(1, args.top))
        reports.append(rep)
        for line in F.render(rep):
            print(line)
        if args.action == "report":
            store.write_extra(slug, "creative_intel", rep)
            print(f"{slug}: saved data/{slug}/extras/creative_intel.json")
    if args.action == "report":
        info = {}
        for rep in reports:
            try:
                from . import brands as BR
                b = BR.load_brand(rep["brand"], getattr(args, "brands_dir", "brands"))
                latest = store.load_latest(rep["brand"]) if hasattr(store, "load_latest") else None
                titles = [str(p.get("title") or "") for p in ((latest or {}).get("products") or {}).values()][:3] if isinstance(((latest or {}).get("products")), dict) else []
                info[rep["brand"]] = {"name": getattr(b, "name", "") or rep["brand"], "sells": ", ".join(t for t in titles if t)}
            except Exception:
                info[rep["brand"]] = {"name": rep["brand"], "sells": ""}
        cross = F.cross_brand(reports, info)
        store.write_shared("creative_intel", {"generated_at": now, "weights": F.WEIGHTS, "cross_brand": cross, "brands": {r["brand"]: r["sample"] for r in reports}})
        print("cross-brand: " + (f"winning in several brands: {', '.join(cross['winning_in_several_brands']) or 'none'}; could transfer: " + (", ".join(f"{t['formula']} (wins in {'/'.join(t['wins_in'])}, unused in {'/'.join(t['unused_in'])})" for t in cross["could_transfer"]) or "none") if not cross["note"] else cross["note"]))
        for idea in cross.get("ideas", []):
            print(f"cross-brand idea ({idea['kind']}): {idea['formula']} {idea['name']}: wins in {'/'.join(idea['wins_in'])}, {('not yet used in ' + '/'.join(idea['unused_in'])) if idea['unused_in'] else 'already used in every brand'}; adapt: {idea['adapt']}")
            for target, line in (idea.get('adapt_by_brand') or {}).items():
                if line != idea["adapt"]:
                    print(f"    {line}")
        print("saved data/_shared/creative_intel.json (the cross-brand ideas are under cross_brand.ideas)")
    return 0
