"""`batch3`: the Batch 3 tools. forecast (TimesFM 3.0: forecast, anomalies, momentum, Idea Bank timeliness), stock (the CLIP-indexed stock corpus), mpt (MoneyPrinterTurbo drafts and hook A/B renders: OFF until a
host is ready, never publishes) and concat (the Concat go/no-go gate on GitHub Actions)."""
import json
import os
import subprocess
import urllib.request
from pathlib import Path

from . import concat_gate as CG
from . import draft_media as DM
from . import forecast as FC
from . import mpt as MPT
from . import openmontage as OM
from .brands import list_brand_slugs


def _read_text(path):
    try:
        return Path(path).read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""


def add_parsers(sub, common):
    p = sub.add_parser("batch3", help="forecasting (TimesFM), the CLIP stock corpus, MoneyPrinterTurbo drafts (off until a host is ready) and the Concat gate")
    common(p)
    p.add_argument("--action", choices=["forecast", "stock-index", "stock-search", "mpt-drafts", "mpt-hooks", "mpt-status", "avif-proof", "openmontage", "concat-discover", "concat-gate", "concat-auto"], required=True)
    p.add_argument("--brand", default="all")
    p.add_argument("--strict-briefs", dest="strict_briefs", action=argparse_bool(), default=True, help="openmontage: ON by default: a brand with no brief, or a broken or not-ready brief, is RED and the run fails; --no-strict-briefs keeps them as warnings")
    p.add_argument("--skip-brands", dest="skip_brands", default="", help="openmontage: brand slugs, separated by commas, that are left out on purpose (no red for them)")
    p.add_argument("--query", default="", help="stock-search: the script line or idea to find a picture for")
    p.add_argument("--hooks", default="", help="mpt-hooks: other opening lines, separated by |")
    p.add_argument("--brief-id", dest="brief_id", default="", help="mpt-drafts and mpt-hooks: the brief to use, for example BR-0005 (empty: the brand's latest brief)")
    p.add_argument("--concept", type=int, default=1, help="mpt-hooks: which concept of the latest brief (1 = the first)")
    p.add_argument("--prove-load", action=argparse_bool(), default=True, help="forecast: load the model and forecast a built-in test series even when there is too little history for a backtest, so the install, the weights download and the call are proven (ON by default)")
    p.add_argument("--backtest", action=argparse_bool(), default=True, help="forecast: run the backtest gate before trusting the model (ON by default)")
    p.add_argument("--mpt-config", default=MPT.CONFIG)
    p.add_argument("--concat-config", default="concat.yaml")
    p.add_argument("--force-dropped", action="store_true", help="concat-*: run the Concat gate although Concat is DROPPED (concat.yaml): for a person who wants to look at it once more")


def argparse_bool():
    import argparse
    return argparse.BooleanOptionalAction


def _slugs(args):
    return list_brand_slugs(args.brands_dir) if args.brand == "all" else [args.brand]


def _ideas(store, slug):
    bank = store.read_ideabank(slug) if hasattr(store, "read_ideabank") else {"items": {}}
    return [{"id": iid, "title": str(i.get("title", "")), "topic": str(i.get("topic") or i.get("category") or "")} for iid, i in list(bank["items"].items())[-60:] if isinstance(i, dict)]


def run_forecast(args, store, now, *, model_loader=FC.load_timesfm):
    """Per brand: the series this tool really has, the forecast, anomalies and momentum, and the timeliness of the Idea Bank items. The model is used only if the backtest across every brand's series passes."""
    all_series = {slug: FC.series_for_brand(store, slug) for slug in _slugs(args)}
    pooled = [v for s in all_series.values() for v in s.values()]
    model_fn, gate = None, None
    try:
        loaded = model_loader()
    except ImportError as exc:
        loaded = None
        print(f"forecast: TimesFM is not on this machine ({exc}); the naive baseline is used and every answer says so")
    except Exception as exc:                                                                                    # noqa: BLE001
        loaded = None
        print(f"forecast: TimesFM could not be loaded ({type(exc).__name__}: {str(exc)[:120]}); the naive baseline is used")
    if loaded is not None and getattr(args, "prove_load", True):
        try:
            sample = [10 + (i % 7) * 2 + i * 0.5 for i in range(48)]
            out = loaded(sample, 4)
            print(f"forecast: MODEL LOAD PROVEN: TimesFM 3.0 forecast a 48-point test series: {[round(x, 1) for x in out]} (this proves the install, the weights and the call, not that it beats the baseline)")
        except Exception as exc:                                                                                # noqa: BLE001
            print(f"forecast: MODEL LOAD FAILED: {type(exc).__name__}: {str(exc)[:600]}; the model is NOT used")
            loaded = None
    if loaded is not None and args.backtest:
        gate = FC.backtest(pooled, loaded)
        model_fn = loaded if gate["gate"] == "PASS" else None
        if model_fn is None:
            print(f"forecast: the model did NOT pass the backtest ({gate['gate']}: {gate['model_wins']} of {gate['tested']}); the naive baseline is used until it does")
    elif loaded is not None:
        print("forecast: --no-backtest: the model is used WITHOUT having been shown to beat the baseline")
        model_fn = loaded
    for slug in all_series:
        analysis = FC.analyse_brand(store, slug, model_fn=model_fn, ideas=_ideas(store, slug))
        analysis["backtest"], analysis["at"] = gate, now
        store.write_extra(slug, "forecasts", analysis)
        for line in FC.format_report(slug, analysis, gate):
            print(line)
    return 0


def _fetch(url):
    if not url.startswith("https://"):
        raise ValueError("only https pictures are read")
    req = urllib.request.Request(url, headers={"User-Agent": "KelsonResearchBot/1.0"})
    with urllib.request.urlopen(req, timeout=30) as resp:                                                      # noqa: S310 - an https picture address from the brand's own assets
        return resp.read(8 * 1024 * 1024)


def _brand_terms(args, store, slug):
    """The words that make a picture relevant to a brand, read from the brand's own files at run time: its name, the keywords and topics in its research file and its catalogue's product terms. NEVER its competitors' names (Allbirds shoes are not Swoveralls pictures)."""
    from . import assets_find as AF
    return AF.terms_from_files(args.brands_dir, slug, store)


def run_stock(args, store, now, *, embedders=OM.clip_embedders, fetch=_fetch):
    code = 0
    try:
        embed_text, embed_image = embedders()
    except ImportError as exc:
        print(f"stock: the CLIP model is not on this machine: {exc}")
        return 1
    for slug in _slugs(args):
        corpus = OM.StockCorpus(Path(args.data_dir) / slug / "extras" / "stock_corpus.json")
        if args.action == "stock-index":
            assets = [a for a in (store.read_extra(slug, "assets") or {}).get("assets", []) if a.get("kind", "image") == "image"]
            terms = _brand_terms(args, store, slug)
            fit = [a for a in assets if OM.on_brand(a, terms)]
            for a in assets:
                if a not in fit:
                    print(f"stock: {slug}:   dropped {str(a.get('title') or a.get('url'))[:60]!r}: off-target for this brand (its title mentions none of: {', '.join(terms[:4])})")
            done, skipped = OM.index_assets(fit, corpus, embed_image, fetch)
            corpus.save()
            print(f"stock: {slug}: {done} picture(s) indexed, {len(corpus.items)} in the corpus, {len(skipped)} skipped, {len(assets) - len(fit)} dropped as off-target")
            for title, why in skipped[:8]:
                print(f"stock: {slug}:   skipped {title[:60]!r}: {why}")
        else:
            if not args.query.strip():
                print("stock: --query is empty")
                return 1
            found = corpus.search(embed_text(args.query))
            kept = store.read_extra(slug, "stock_matches") or {"searches": []}
            kept["searches"] = ([{"at": now, "query": args.query, "matches": found, "corpus_size": len(corpus.items)}] + kept["searches"])[:30]
            store.write_extra(slug, "stock_matches", kept)
            print(f"stock: {slug}: {len(found)} picture(s) match {args.query!r} out of {len(corpus.items)}" + ("" if found else " (nothing close enough: none is forced)"))
            for f in found:
                print(f"stock: {slug}:   {f['score']:.2f} {f['title'][:60]!r} [{f['license'].upper()}] {f['url']} | {f['credit'][:80]}")
    return code


def brief_content(record):
    """F15 item 21: the brief's concepts, from either shape of record. The 'last_brief' extra keeps them under "brief" (a dict); a numbered record (BR-0005.json, read with --brief-id) keeps them under "content" and keeps the
    rules folder name as a STRING under "brief" ("duderobe-swipe-to-robe"), which crashed jobs_from_brief with "'str' object has no attribute 'get'"."""
    for key in ("content", "brief"):
        if isinstance((record or {}).get(key), dict):
            return record[key]
    return {}


def _catalogue(args, slug):
    path = Path(args.data_dir) / slug / "catalogue" / "products.json"
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    if isinstance(data, dict) and isinstance(data.get("products"), list):                    # the real file is a wrapper {brand, count, products: [...], schema}, not {id: product} (F17 M2)
        data = data["products"]
    if isinstance(data, dict):
        return {k: v for k, v in data.items() if isinstance(v, dict)}
    return {str(p.get("handle") or i): p for i, p in enumerate(data) if isinstance(p, dict)}


def run_mpt(args, store, now, *, environ=None, http=MPT.default_http, fetch=None, probe=OM.probe_video, sleep=None, getter=None):
    environ = environ if environ is not None else os.environ
    cfg = MPT.load_config(args.mpt_config)
    if args.action == "mpt-status":
        on = "ON" if cfg["enabled"] else "OFF"
        print(f"mpt: MoneyPrinterTurbo is {on}; host {'set' if (environ.get('MPT_URL') or '').startswith('https://') else 'NOT set'}; stock footage from {MPT.stock_source(cfg, environ)} (Pexels has paused new keys; Pixabay is the default until one can be made); publishing is off and has no switch (there is no publish function in this tool)")
        for provider, state, detail in MPT.check_stock_keys(environ, getter or MPT.default_get_json):
            print(f"mpt: {provider} key: {state}: {detail}")
        return 0
    try:
        base = MPT.ensure_on(cfg, environ)
    except MPT.MptOff as exc:
        print(f"mpt: {exc}")
        return 0
    if environ.get("MPT_TOKEN") and http is MPT.default_http:
        import functools
        http = functools.partial(MPT.default_http, token=environ["MPT_TOKEN"].strip())                       # the identity token of the private host
    client = MPT.Client(base, http=http, **({"sleep": sleep} if sleep else {}))
    code = 0
    for slug in _slugs(args):
        last = store.read_extra(slug, "last_brief")
        wanted = (getattr(args, "brief_id", "") or "").strip().upper()
        if wanted:
            last = next((b for b in store.list_briefs(slug) if b.get("id") == wanted), None)
            if not last:
                print(f"mpt: {slug}: there is no brief {wanted} for this brand")
                code = 1
                continue
        if not last:
            print(f"mpt: {slug}: no brief has been written yet")
            continue
        content = brief_content(last)
        brief_id = str(last.get("id") or "")
        blocked = DM.blocked_concepts(store, slug, brief_id)                                      # F16 N5-4: the storyboard gate decides before anything is rendered
        seo, stamp = DM.seo_terms(store, slug, now)                                               # F16 N2/N3: read afresh on every run
        print(f"mpt: {slug}: " + DM.freshness_note(stamp, cfg["terms_max_age_days"]))
        local_ok = (environ.get("MPT_IN_JOB") == "1") and cfg["brand_pictures"]                  # local pictures only work when MPT runs on THIS machine
        products = list((_catalogue(args, slug) or {}).values()) if local_ok else []
        notes, skipped, no_picture = [], [], []
        fetch_fn = fetch or (lambda u: urllib.request.urlopen(u, timeout=60).read())             # noqa: S310

        def prepare(n, concept):
            board = DM.board_for(store, slug, brief_id, n)
            out = {"terms": DM.terms_for(concept, seo, board)}
            notes.append(DM.script_line(n, concept, seo, out["terms"]))                          # F22 2.1: the footage terms are a comma-joined STRING; v20 iterated it as characters
            if local_ok:
                root = MPT.materials_root(environ) / slug                                   # F19 M8: inside the server's own allowed folder, not /tmp
                conv = []
                fitted = []
                pics, miss = DM.fetch_pictures(DM.brand_pictures(board, products), root / f"concept-{n}", fetch_fn, converted=conv, fit=DM.frame_size(cfg["aspect"]), fitted=fitted)
                fill = []
                if pics and cfg["ai_filler_images"]:
                    refused = []
                    fp, _m = DM.fetch_pictures(DM.ai_filler_urls(concept.get("visual_direction", ""), cfg["ai_filler_images"]), root / f"concept-{n}-filler", fetch_fn, limit=int(cfg["ai_filler_images"]), accept=DM.filler_ok, rejected=refused)
                    fill = fp
                    notes.append(f"concept {n}: filler: {len(fp)} of {int(cfg['ai_filler_images'])} wanted kept" + (f"; {len(refused)} candidate(s) skipped ({'; '.join(sorted(set(refused))[:2])})" if refused else "")
                                 + ("; a shot with no usable picture is skipped, no stock clip is put in its place" if len(fp) < int(cfg["ai_filler_images"]) else ""))
                notes.append(f"concept {n}: {len(pics)} brand picture(s) staged in {root / f'concept-{n}'}" + (f" ({len(conv)} re-saved as JPEG: {', '.join(sorted(set(conv)))})" if conv else "") + (f" ({len(fitted)} laid whole on a blurred background so the frame crops none and shows no black bar)" if fitted else "") + (f" + {len(fill)} AI filler (Pollinations, drafts only)" if fill else "") + (f"; not downloaded: {'; '.join(miss[:2])}" if miss else "") + ("" if len(pics) >= 2 else "; fewer than 2 own pictures, so stock footage is used"))
                if pics:
                    out["materials"] = DM.materials_for(pics, fill)
                elif not cfg["stock_fallback"]:
                    out["skip"] = True
                    no_picture.append(f"concept {n}: NOT rendered: no brand picture could be used for it and no stock clip is put in its place (mpt.yaml stock_fallback is false); add a picture to the storyboard or the catalogue")
            return out
        try:
            if args.action == "mpt-drafts":
                jobs = MPT.jobs_from_brief(content, cfg, status=last.get("status", ""), violations=last.get("violations") or [], brand=slug, source=MPT.stock_source(cfg, environ), blocked=blocked, skipped=skipped, prepare=prepare)
            else:
                concept = (content.get("concepts") or [])[max(0, args.concept - 1):][:1]
                if not concept:
                    raise MPT.MptError(f"the brief has no concept {args.concept}")
                if last.get("status") != "ready":
                    raise MPT.MptError("the brief is not executable: its status is not 'ready'")
                if args.concept in blocked:
                    raise MPT.MptError(f"concept {args.concept} is BLOCKED by the storyboard gate ({blocked[args.concept]}): it is not rendered")
                ex = prepare(args.concept, concept[0])
                if ex.get("skip"):
                    raise MPT.MptError(no_picture[-1].split(": NOT rendered: ", 1)[-1])
                jobs = MPT.hook_variants(concept[0], [h for h in args.hooks.split("|")], cfg, brand=slug, source=MPT.stock_source(cfg, environ), terms=ex["terms"], materials=ex.get("materials"))
        except MPT.MptError as exc:
            print(f"mpt: {slug}: {exc}")
            code = 1
            continue
        for label, why in skipped:
            print(f"mpt: {slug}: {label}: NOT rendered: the storyboard gate blocked it ({why})")
        for line in notes + no_picture:
            print(f"mpt: {slug}: {line}")
        if not jobs and no_picture:
            print(f"mpt: {slug}: nothing to render: every concept was skipped (see above)")
            continue
        manifest = OM.Manifest(f"mpt-{slug}-{now[:10]}", Path(args.data_dir) / slug / "extras" / "mpt_manifest.json", now)
        gate = {"min_duration_s": 5, "has_audio": True, "min_bytes": 50_000}
        results = MPT.render(client, jobs, cfg, manifest=manifest, outdir=Path(args.data_dir) / "_drafts" / slug, fetch=fetch or (lambda u: urllib.request.urlopen(u, timeout=120).read()), probe=probe, gate=gate, stock_source=(MPT.stock_source(cfg, environ) if cfg["stock_fallback"] else ""), log_tail=lambda: MPT.read_log_tail(environ.get("MPT_LOG", "/tmp/mpt.log")))   # noqa: S310
        manifest.close(now)
        if local_ok:
            print(MPT.materials_verdict(_read_text(environ.get("MPT_LOG", "/tmp/mpt.log"))))      # F19 M8: the server's own log decides, so a stock retry cannot pass for a brand-pictures draft
        links, drive_note, drive_failed = {}, "", []
        if cfg["keep_in_drive"] and any(r.get("path") for r in results):
            drive_note = _keep_drafts(slug, args, results, now, links, drive_failed)
            print(f"mpt: {slug}: {drive_note}")
        for r in results:
            if r["label"] in links:
                r["drive_link"] = links[r["label"]]
        kept = store.read_extra(slug, "mpt_drafts") or {"drafts": []}
        kept["drafts"] = ([{"at": now, **{k: v for k, v in r.items() if k != "measured"}, "measured": r.get("measured")} for r in results] + kept["drafts"])[:60]
        store.write_extra(slug, "mpt_drafts", kept)
        for r in results:
            print(f"mpt: {slug}: {r['label']}: " + (f"error: {r['error']}" if r.get("error") else f"task {r.get('task_id')} done" + (f", {'passed' if r.get('passed') else 'FAILED'} the quality gate" + ("" if r.get("passed") else f" ({'; '.join(r.get('failures', []))})") if "passed" in r else "")))
        if drive_failed:
            print(f"mpt: {slug}: FAILED: {len(drive_failed)} draft(s) were not kept in Drive ({', '.join(map(str, drive_failed))}): the run is marked failed so it is seen")
        code = code or (1 if drive_failed or any(r.get("error") or r.get("passed") is False for r in results) else 0)
    return code


def _keep_drafts(slug, args, results, now, links, failed=None):
    """F16 item 13: copy the finished drafts to the brand's Drive folder (Drafts). Says what happened; never raises. F27 7.13: a draft that was meant to be kept and was not (no Drive secret, a Drive error, a failed upload) is
    ADDED to `failed` so the run can fail: a Drive failure is no longer a success with a polite line."""
    from . import cli as CLI
    from . import drive as D
    failed = failed if failed is not None else []
    wanted = [r.get("label") for r in results if r.get("path") and r.get("passed") is not False]
    try:
        client, missing = CLI._drive()
    except D.DriveError as exc:
        failed.extend(wanted)
        return f"the drafts were NOT copied to Drive ({str(exc)[:120]}); they stay in the run artifact for 7 days"
    if client is None:
        failed.extend(wanted)
        return f"the drafts were NOT copied to Drive: the {missing} secret is not set; they stay in the run artifact for 7 days"
    try:
        from .brands import load_brand
        name = load_brand(slug, args.brands_dir).name
    except Exception:                                                                       # noqa: BLE001
        name = slug
    got, errors = DM.keep_in_drive(client, name, results, lambda p: Path(p).read_bytes(), now)
    links.update(got)
    if errors:
        failed.extend([k for k in errors if k != "*"] or wanted)
    return f"{len(got)} draft(s) kept in Drive ({name} / Drafts)" + (f"; NOT kept: {'; '.join(f'{k}: {v}' for k, v in errors.items())}" if errors else "")


def run_concat(args, store, now, *, runner=subprocess.run, probe=OM.probe_video):
    cfg = CG.load_config(args.concat_config)
    if cfg.get("dropped") and not getattr(args, "force_dropped", False):
        print(f"concat: Concat is DROPPED (decided {cfg.get('dropped_on', '')}): it is a desktop GUI editor with no headless render command (Concat gate #2: every help command opened a window, none of six guessed render commands made a video), and a host for it would need a desktop session and GUI automation. Nothing is run. Video drafts come from MoneyPrinterTurbo. Pass --force-dropped to look at it once more.")
        return 0
    work = Path(args.data_dir) / "_probe" / "concat"
    if args.action == "concat-discover":
        for line in CG.format_report({"verdict": "NOT RUN", "runs": [], "reason": "discovery only: this step prints what the installed Concat says about its command line"}, CG.discover(cfg, runner)):
            print(line)
        return 0
    if args.action == "concat-auto":
        result, discovered, tried = CG.run_auto(cfg, work, runner=runner, probe=probe)
        for line in CG.format_report(result, discovered):
            print(line)
        print(f"concat: {len(tried)} render command(s) tried: " + " | ".join(tried))
    else:
        result = CG.run_gate(cfg, work, runner=runner, probe=probe)
        for line in CG.format_report(result):
            print(line)
    Path(args.data_dir, "_shared").mkdir(parents=True, exist_ok=True)
    Path(args.data_dir, "_shared", "concat_gate.json").write_text(json.dumps({"at": now, **result}, indent=1), encoding="utf-8")
    return 0 if result["verdict"] == "GO" or (result["verdict"] == "NOT RUN" and args.action != "concat-auto") else 1


def _why_not_ready(last):
    """The exact unblock for a brief that stopped the render: no brief at all, its status, or the error violations it still carries (FOLLOW-UP 32 RF4: 'stopped not-ready' must not hide a fixable violation)."""
    if not last:
        return "no brief has been written for this brand: run Brief first"
    errors = [f"{v.get('where', '?')}: {v.get('message', v.get('rule', ''))}"[:110] for v in (last.get("violations") or []) if v.get("severity") == "error"]
    return f"brief {last.get('id', '?')} has status '{last.get('status', '?')}'" + (f" and {len(errors)} error violation(s): " + " | ".join(errors[:3]) if errors else "") + ("; revise it (Brief with 'revise' set) until it is ready" if last.get("status") != "ready" or errors else "")


def _which_brief(slug, last):
    """ANSWERS-16: the red of a missing or not-ready brief names the brand AND the brief (its id, title and status, or the file that does not exist yet), so the owner knows exactly what to make or fix."""
    if not last:
        return f"{slug}: no brief exists yet (data/{slug}/extras/last_brief.json is absent): run Brief for {slug}"
    errors = len([v for v in (last.get("violations") or []) if isinstance(v, dict) and v.get("severity") == "error"])
    title = str(last.get("title") or "").strip()
    return (f"{slug}: brief {last.get('id', '?')}" + (f" '{title[:60]}'" if title else "") + f" is not ready (status '{last.get('status', '?')}'" + (f", {errors} error violation(s)" if errors else "")
            + f"): revise it with Brief (revise set) for {slug}")


def run_openmontage(args, store, now, *, environ=None, **kw):
    """OPENMONTAGE AS A PIPELINE: script check -> stock corpus -> a SCORED choice of renderer -> render -> the quality gate, every step in one manifest (data/<brand>/extras/openmontage_run.json). It uses the pieces already built
    (openmontage.choose/score, StockCorpus, Manifest, quality_gate) and renders through MoneyPrinterTurbo: on a host (MPT_URL) or inside the job (workflows/mpt-job.yml). With no renderer reachable it stops after the scored choice and says so.
    It never publishes: no step does."""
    environ = environ if environ is not None else os.environ
    cfg = MPT.load_config(args.mpt_config)
    for _line in MPT.stock_lines(cfg, environ):
        print(_line)                                                                                    # FOLLOW-UP 31 RF4: which stock-footage route is configured, said plainly (a name, never a value); Pexels is dropped
    try:
        MPT.ensure_on(cfg, environ)
        reachable = True
    except MPT.MptOff as exc:
        reachable, why = False, str(exc)
    code = 0
    _excluded = {x.strip() for x in str(getattr(args, "skip_brands", "") or "").split(",") if x.strip()}
    _named = {}                                                                                         # ANSWERS-16: brand -> which brief is missing or not ready
    outcomes = {}                                                                                       # F28 R5: one outcome per brand: rendered / skipped (not an error) / FAILED (an error)
    for slug in _slugs(args):
        last = store.read_extra(slug, "last_brief")
        run = OM.Manifest(f"openmontage-{slug}-{now[:10]}", Path(args.data_dir) / slug / "extras" / "openmontage_run.json", now)
        run.data["brief"] = (last or {}).get("id", "")                                                  # F26 1.7: the manifest names the brief it was made from
        run.data["brief_title"] = (last or {}).get("title", "")
        step = run.start("script check", "brief", {"brand": slug, "brief": (last or {}).get("id", "")})
        ok_script = bool(last and last.get("status") == "ready" and not [v for v in (last.get("violations") or []) if v.get("severity") == "error"])
        run.finish(step, output="ready" if ok_script else "not ready", ok=ok_script, note="" if ok_script else "no brief, or its status is not 'ready', or it has an error violation: nothing is rendered from it")
        corpus = OM.StockCorpus(Path(args.data_dir) / slug / "extras" / "stock_corpus.json")
        step = run.start("stock corpus", "stock_corpus", {"items": len(corpus.items)})
        run.finish(step, output=f"{len(corpus.items)} indexed picture(s)", ok=True, note="the corpus is searched by the stock-search action; the renderer takes its own stock footage (Pixabay/Pexels)")
        history = [d for d in ((store.read_extra(slug, "mpt_drafts") or {}).get("drafts") or [])[:20] if isinstance(d, dict)]      # F14 item 37: the candidate's numbers come from what its own past drafts did, not from constants
        made = [d for d in history if not d.get("error")]
        reliability = round(len(made) / len(history), 2) if history else 0.8
        quality = round(sum(1 for d in made if d.get("passed") is not False) / len(made), 2) if made else 0.6
        candidates = [{"name": "MoneyPrinterTurbo", "healthy": reachable, "quality": quality, "headroom": 1.0, "reliability": reliability, "latency_s": 40, "cost_usd": 0.0, "capability": 1.0, "terms": 1.0},
                      _slideshow_candidate(store, slug, corpus)]                                        # F17 item 13: a real second renderer (Stage 7 layer 2), scored on what it has: ffmpeg here, the storyboard's stills, the indexed corpus
        best, ranking = OM.choose(candidates)
        step = run.start("choose renderer", "score", {"candidates": [c["name"] for c in candidates]})
        run.finish(step, output=best["name"] if best else "none", ok=best is not None, note="; ".join(f"{r['name']} {r['score']}" for r in ranking))
        print(f"openmontage: {slug}: renderer ranking: " + "; ".join(f"{r['name']} {r['score']}" + ("" if r.get("healthy", True) else " (not reachable)") for r in ranking))
        if not reachable:
            print(f"openmontage: {slug}: MoneyPrinterTurbo is not reachable, so it scores 0.0 and the slideshow renderer is chosen when it can run: {why}")             # F28 R5: the reason, in the run
        if ok_script:                                                                                    # FOLLOW-UP 32 RF4: the Pixabay clips for this brief's concepts, found and recorded with their licence (0 is printed as 0, with the reason)
            from . import stock_clips as SCL
            try:
                _clips, _lines = SCL.gather(slug, (((last.get("brief") or last.get("content") or {})).get("concepts") or []), lambda c: DM.terms_for(c, ()), environ.get("PIXABAY_API_KEY", ""), MPT.default_get_json)
                SCL.save(Path(args.data_dir) / slug / "extras" / "stock_clips.json", slug, _clips, now)
            except Exception as exc:                                                                     # noqa: BLE001 - a footage search never stops the render
                _lines = [f"stock clips: {slug}: the search could not run ({exc.__class__.__name__}: {str(exc)[:120]}); the slideshow of the brand's own pictures still renders"]
            for _l in _lines:
                print(_l)
        else:
            print(f"openmontage: {slug}: no stock clips searched: the brief is not ready ({_why_not_ready(last)})")
        if not ok_script:
            if slug in _excluded:
                outcomes[slug] = ("skipped", "left out on purpose by the owner control (skip_brands): nothing to render and not counted as a failure")
            elif not last:
                outcomes[slug] = ("NO BRIEF", "no brief — run Brief first")                                # FOLLOW-UP 51 (Harish, 2026-12-16): RED, never plain green
            else:
                outcomes[slug] = ("BRIEF NOT READY", _why_not_ready(last))
            print(f"openmontage: {slug}: stopped before rendering: " + outcomes[slug][1])
            if slug not in _excluded:
                _named[slug] = _which_brief(slug, last)                                                  # ANSWERS-16: which brand and which brief
                print(f"openmontage: {slug}: stopped, which brief: {_named[slug]}")
            run.close(now)
            continue
        if best is None:
            outcomes[slug] = ("FAILED", f"no renderer can run: {why if not reachable else 'none scored'}")
            print(f"openmontage: {slug}: stopped before rendering: " + outcomes[slug][1])
            run.close(now)
            code = code or 1
            continue
        if best["name"].startswith("storyboard slideshow"):                                                 # MoneyPrinterTurbo is not reachable and the scored choice is the slideshow: it renders, it does not stop
            rc = _render_slideshow(slug, store, run, kw.get("runner"), kw.get("fetch"), args=args, now=now)
            run.close(now)
            outcomes[slug] = ("rendered", "slideshow draft(s) made") if rc == 0 else ("FAILED", "the slideshow render or its Drive copy failed (see the lines above)")
            code = code or rc
            continue
        sub = argparse_copy(args, "mpt-drafts")                                                       # the manifest stays OPEN across the render (F14 item 37: it was closed before the render, so the render and the gate were never in it)
        step = run.start("render", "moneyprinterturbo", {"brief": (last or {}).get("id", "")})
        rc = run_mpt(sub, store, now, environ=environ, **{k: v for k, v in kw.items() if k in ("http", "fetch", "probe", "sleep", "getter")})
        drafts = [d for d in ((store.read_extra(slug, "mpt_drafts") or {}).get("drafts") or []) if d.get("at") == now]
        run.finish(step, output=f"{len([d for d in drafts if not d.get('error')])} draft(s) made, {len([d for d in drafts if d.get('error')])} failed", ok=rc == 0 and bool(drafts), note="" if rc == 0 else "the render step reported a problem")
        step = run.start("quality gate", "quality_gate", {"drafts": len(drafts)})
        failed_gate = [d for d in drafts if d.get("passed") is False]
        run.finish(step, output=f"{len([d for d in drafts if d.get('passed')])} passed, {len(failed_gate)} failed", ok=not failed_gate and bool(drafts), note="; ".join(f"{d.get('label')}: {', '.join(d.get('failures') or [])}" for d in failed_gate)[:300])
        run.close(now)
        outcomes[slug] = ("rendered", f"{len(drafts)} draft(s)") if rc == 0 else ("FAILED", "the render step reported an error")
        code = code or rc
    _strict = bool(getattr(args, "strict_briefs", True))
    for slug, (what, detail) in outcomes.items():
        print(f"openmontage: outcome: {slug}: {what}: {detail}")
    if outcomes:                                                                                          # FOLLOW-UP 50 D5 / 51: the per-brand RESULT is SUCCESS, PARTIAL or FAILED with its reason; a brand stopped for a missing, broken or not-ready brief is RED (error annotation, the run fails) unless the owner excluded it or switched strictness off (strict_briefs, ON by default)
        _done = [s for s, (w, _d) in outcomes.items() if w == "rendered"]
        _red = [s for s, (w, _d) in outcomes.items() if w in ("NO BRIEF", "BRIEF NOT READY")]
        _stopped = [s for s, (w, _d) in outcomes.items() if w not in ("rendered", "skipped")]
        for slug, (what, detail) in outcomes.items():
            verdict = "SUCCESS" if what == "rendered" else ("EXCLUDED" if what == "skipped" else ("FAILED" if what == "FAILED" else "PARTIAL" if _done else "FAILED"))
            print(f"openmontage: brand RESULT {verdict}: {slug}: {what}: {detail[:200]}")
            if what in ("NO BRIEF", "BRIEF NOT READY"):
                print(f"::{'error' if _strict else 'warning'}::Batch 3 {slug}: {what.lower()}: {detail[:200]}" + (f" (which brief: {_named[slug]})" if slug in _named else ""))          # ANSWERS-16
        _overall = "SUCCESS" if _done and not _stopped else ("PARTIAL" if _done else "FAILED")
        print(f"openmontage: RESULT {_overall}: {len(_done)} of {len(outcomes)} brand(s) rendered ({', '.join(_done) or 'none'}); " + (f"{len(_stopped)} STOPPED and NOT a success: {', '.join(f'{s} ({outcomes[s][0]}: {outcomes[s][1][:80]})' for s in _stopped)}" if _stopped else "none stopped") + ("" if _overall == "SUCCESS" else ("; the run is marked FAILED because a brand has a missing, broken or not-ready brief (strict_briefs is ON): " + "; ".join(_named.get(s, s) for s in _red) if _red and _strict else "")))          # ANSWERS-16: the red names each brand and brief
        if _red and _strict:
            code = code or 1
    if outcomes and all(w == "skipped" for w, _d in outcomes.values()):
        print("openmontage: nothing was rendered: every brand was left out by the owner control (skip_brands).")
        code = code or 1
    return code


def _slideshow_candidate(store, slug, corpus):
    """The silent storyboard slideshow as a scored candidate. Healthy only with ffmpeg here AND at least one ready storyboard; its capability grows with the share of shots that have a licensed still and with how many pictures the corpus holds (silent: it never reaches MoneyPrinterTurbo's 1.0, which voices the draft)."""
    import shutil
    boards = [b for b in ((store.read_extra(slug, "storyboard") or {}).get("boards") or []) if isinstance(b, dict) and b.get("status") == "ok"]
    shots = [s for b in boards for s in (b.get("shots") or [])]
    cover = round(sum(1 for s in shots if (s.get("still") or {}).get("url")) / len(shots), 2) if shots else 0.0
    held = min(1.0, len(corpus.items) / 20)
    return {"name": "storyboard slideshow (ffmpeg, silent)", "healthy": bool(shutil.which("ffmpeg")) and bool(boards), "quality": round(0.5 + 0.2 * cover, 2), "headroom": 1.0, "reliability": 0.9, "latency_s": 20, "cost_usd": 0.0,
            "capability": round(0.4 + 0.4 * cover + 0.2 * held, 2), "terms": 1.0}


def _render_slideshow(slug, store, run, runner=None, fetch=None, args=None, now=""):
    import subprocess
    from . import storyboard_render as SR
    boards = [b for b in ((store.read_extra(slug, "storyboard") or {}).get("boards") or []) if isinstance(b, dict) and b.get("status") == "ok"]
    step = run.start("render", "storyboard slideshow", {"boards": len(boards)})
    outdir, made, bad = Path("out") / "storyboard" / slug, [], []
    stock_by_concept, recorded, got, used_concepts = {}, [], {}, set()
    try:                                                                                              # FOLLOW-UP 33 §1.5: the Pixabay clips recorded for this brand fill the shots that have no still of the brand's own
        from . import stock_clips as SCL
        recorded = [c for c in ((store.read_extra(slug, "stock_clips") or {}).get("clips") or []) if isinstance(c, dict) and c.get("url")]
        got, dl_lines = SCL.download(recorded, outdir / "stock", fetch or _fetch) if recorded else ({}, [])
        print(f"openmontage: {slug}: stock footage note: any 'add PEXELS_API_KEY' wording printed by the upstream renderer is STALE UPSTREAM text (it is not in this repository; Pexels is dropped and only PIXABAY_API_KEY is used). Whether that upstream text can be suppressed has not been tested, so nothing is claimed either way")
        for _l in dl_lines:
            print(f"openmontage: {slug}: {_l}")
        for c in recorded:
            if c.get("id") in got:
                stock_by_concept.setdefault(int(c.get("concept") or 0), []).append(got[c["id"]])
    except Exception as exc:                                                                          # noqa: BLE001 - stock never stops the slideshow
        print(f"openmontage: {slug}: stock clips could not be prepared ({exc.__class__.__name__}: {str(exc)[:100]}); the slideshow uses the brand's own pictures and plain cards")
    for b in boards:
        try:
            r = SR.render_board(b, outdir, fetch or _fetch, runner=runner or subprocess.run, stock=stock_by_concept.get(int(b.get("concept_no") or 0)))
            made.append(r)
            if r.get("stock_used", 0) > 0:
                used_concepts.add(int(b.get("concept_no") or 0))
            print(f"openmontage: {slug}: concept {b.get('concept_no')}: {r.get('stock_used', 0)} stock clip(s) cut in, {r.get('with_still', 0)} shot(s) from the brand's own pictures, {r.get('shots', 0) - r.get('stock_used', 0) - r.get('with_still', 0)} plain card(s)")
        except SR.RenderError as exc:
            bad.append(str(exc))
    run.finish(step, output=f"{len(made)} clip(s) made, {len(bad)} failed", ok=bool(made) and not bad, note="; ".join(bad)[:300])
    try:                                                                                              # FOLLOW-UP 46 item 10: the credit and licence of every stock clip that was cut in travel with the draft
        from . import stock_clips as SCL2
        _used = [c for c in recorded if int(c.get("concept") or 0) in used_concepts and c.get("id") in got]
        _txt = SCL2.credits_text(slug, _used, now)
        if _txt:
            outdir.mkdir(parents=True, exist_ok=True)
            (outdir / "credits.txt").write_text(_txt, encoding="utf-8")
            print(f"openmontage: {slug}: credits and licence for {len(_used)} stock clip(s) written to {outdir / 'credits.txt'} (kept with the draft)")
        else:
            print(f"openmontage: {slug}: no stock clip was cut in, so there are no credits to write (explicit zero)")
    except Exception as exc:                                                                          # noqa: BLE001 - credits never stop the slideshow
        print(f"openmontage: {slug}: credits could not be written ({exc.__class__.__name__}: {str(exc)[:100]})")
    step = run.start("quality gate", "clip length", {"clips": len(made)})
    lengths = [SR.probe_seconds(r["video"]) for r in made] if runner is None else [r["seconds"] for r in made]
    whole = [x for x in lengths if x]
    run.finish(step, output=f"{len(whole)} of {len(made)} clip(s) have a readable length", ok=len(whole) == len(made) and bool(made), note="")
    if made and args is not None and CG_keep(args):                                                       # F26 item 13: a slideshow draft is kept in the brand's Drive folder (Drafts) like every other draft, not only in the 7-day run artifact
        links, drive_failed = {}, []
        note = _keep_drafts(slug, args, [{"label": f"slideshow {i}", "path": r["video"], "passed": True} for i, r in enumerate(made, 1)], now, links, drive_failed)
        print(f"openmontage: {slug}: {note}")
        run.data["drive_links"] = links                                                                 # F27 7.13: the manifest records where each slideshow draft went
        if drive_failed:
            print(f"openmontage: {slug}: FAILED: {len(drive_failed)} slideshow draft(s) were not kept in Drive: the run is marked failed so it is seen")
            return 1
    print(f"openmontage: {slug}: MoneyPrinterTurbo was not the scored choice, so the storyboard slideshow rendered {len(made)} silent clip(s) to {outdir}" + (f"; {len(bad)} failed: {bad[0][:120]}" if bad else ""))
    return 0 if made and not bad else 1


def CG_keep(args):
    """Drafts are kept in Drive unless mpt.yaml says keep_in_drive: false (it is true by default)."""
    try:
        return bool(MPT.load_config(getattr(args, "mpt_config", "mpt.yaml"))["keep_in_drive"])
    except Exception:                                                                       # noqa: BLE001
        return True


def argparse_copy(args, action):
    import copy
    new = copy.copy(args)
    new.action = action
    return new


def run_avif_proof(args, store, now, **kw):
    """F26 P4b: proves, on the machine that runs it, that an AVIF picture is opened and turned into a real JPEG before MoneyPrinterTurbo sees it. No brand, no catalogue entry and no decision are needed: the proof makes a real AVIF file with the same
    picture library the drafts use, sends it through the very function that prepares every draft picture (draft_media.fetch_pictures) as if a shop CDN had served it, and opens what comes out. Says PASSED or FAILED, and why."""
    import io
    import tempfile
    try:
        from PIL import Image, features
    except ImportError:
        print("avif-proof: FAILED: the Pillow picture library is not installed here")
        return 1
    if not features.check("avif"):
        print("avif-proof: FAILED: this Pillow build cannot read AVIF (the drafts would drop AVIF pictures here): the pinned Pillow must be 11.3 or newer")
        return 1
    buf = io.BytesIO()
    import random
    rnd = random.Random(26)                                                      # F27 2.1: a plain gradient squeezes to under 2,000 bytes with the runner's encoder, below the drafts' own "too small to be a picture" gate; a noisy picture of a fixed seed cannot
    noise = Image.frombytes("RGB", (480, 640), bytes(rnd.getrandbits(8) for _ in range(480 * 640 * 3))).resize((900, 1200))
    noise.save(buf, "AVIF", quality=60)
    avif = buf.getvalue()
    if len(avif) < 4000:
        print(f"avif-proof: FAILED: the test AVIF is only {len(avif)} bytes, so it would not exercise the real path (the drafts drop anything under 2,000 bytes as 'too small to be a picture')")
        return 1
    if avif[4:12] not in (b"ftypavif", b"ftypavis"):
        print("avif-proof: FAILED: the test file is not an AVIF")
        return 1
    converted, out = [], Path(tempfile.mkdtemp(prefix="avif-proof-"))
    got, notes = DM.fetch_pictures([("https://cdn.example/products/robe.jpg", "proof")], out, lambda u: avif, converted=converted)
    if not got:
        print(f"avif-proof: FAILED: the AVIF picture was dropped: {'; '.join(notes)}")
        return 1
    data = Path(got[0][0]).read_bytes()
    with Image.open(io.BytesIO(data)) as im:
        fmt, size = im.format, im.size
    ok = fmt == "JPEG" and data[:2] == b"\xff\xd8" and any("AVIF" in c for c in converted)
    print(f"avif-proof: {'PASSED' if ok else 'FAILED'}: an AVIF picture ({len(avif)} bytes) served under a .jpg name came out as a real {fmt} {size[0]}x{size[1]} ({'; '.join(converted) or 'no conversion note'}); Pillow {Image.__version__}")
    return 0 if ok else 1


def run_batch3(args, store, now, **kw):
    if args.action == "avif-proof":
        return run_avif_proof(args, store, now)
    if args.action == "openmontage":
        return run_openmontage(args, store, now, **{k: v for k, v in kw.items() if k in ("environ", "http", "fetch", "probe", "sleep", "getter")})
    if args.action == "forecast":
        return run_forecast(args, store, now, **{k: v for k, v in kw.items() if k == "model_loader"})
    if args.action in ("stock-index", "stock-search"):
        return run_stock(args, store, now, **{k: v for k, v in kw.items() if k in ("embedders", "fetch")})
    if args.action in ("mpt-drafts", "mpt-hooks", "mpt-status"):
        return run_mpt(args, store, now, **{k: v for k, v in kw.items() if k in ("environ", "http", "fetch", "probe", "sleep", "getter")})
    return run_concat(args, store, now, **{k: v for k, v in kw.items() if k in ("runner", "probe")})
