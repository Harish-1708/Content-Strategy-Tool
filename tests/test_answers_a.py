"""ANSWERS-A: Harish's answers of 2026-12-22, items 3 (wrong-brand rows), 10 (removed products), 11 (wrong benchmark pages + checker) and 20 (empty sitemap).
Every test here fails without its fix (sabotage results are in the builder's report)."""
from __future__ import annotations

import json
import shutil
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
FIX = ROOT / "tests" / "fixtures" / "answers_a"
BRANDS = ROOT / "brands"


# ---- ITEM 3: the 6 wrong-brand rows: never `apply`; `remove` takes out only the exact flagged rows ------------------------------------------------------


@pytest.fixture
def wb(tmp_path, monkeypatch):
    """A copy of the real-shaped wrong-brand data: DeFi Snacks' and DudeRobe's collected.jsonl (4 real lines each, 2 of them the copied Swoveralls YouTube search),
    their real observatory_aged_out.json (16 of 30 / 49 entries name Swoveralls) and the real pending proposals."""
    data = tmp_path / "data"
    shutil.copytree(FIX / "wrong_brand" / "store", data)                    # the fixture folder is not called data/ (.gitignore ignores every data/ folder)
    monkeypatch.setenv("BRAND_FIX_BACKUP_DIR", str(tmp_path / "backups"))
    monkeypatch.delenv("BRAND_FIX_ALLOW_WHOLE_FILE_APPLY", raising=False)
    monkeypatch.delenv("BRAND_GUARD_NEW_ONLY", raising=False)
    return data


def _props(data, slug):
    return json.loads((data / slug / "wrong_brand_proposals.json").read_text())


def _set(data, slug, decision):
    doc = _props(data, slug)
    for r in doc["proposals"]:
        r["decision"] = decision
    (data / slug / "wrong_brand_proposals.json").write_text(json.dumps(doc, indent=2))


def _record_rows(data):
    from contentintel import brand_guard as BG
    BG.run(str(data), str(BRANDS), write=True)                    # write_proposals: records rows / locations / row_ids, keeps each decision


def test_a3_the_read_only_monitor_stays_green_on_the_known_rows_and_names_each_pending_row_with_its_location(wb, capsys):
    from contentintel import brand_guard as BG
    assert BG.main(["--read-only", str(wb), str(BRANDS)]) == 0
    out = capsys.readouterr().out
    pend = [ln for ln in out.splitlines() if ln.startswith("wrong-brand PENDING:")]
    assert len(pend) == 4
    assert "wrong-brand PENDING: defi_snacks: data/defi_snacks/research/collected.jsonl: 2 row(s) naming 'Swoveralls' at line 2, line 3; decision pending" in out
    assert "wrong-brand PENDING: duderobe: data/duderobe/extras/observatory_aged_out.json: 16 row(s) naming 'Swoveralls' at items[3], items[4]" in out
    assert "4 still waiting for your decision" in out


def test_a3_write_proposals_records_the_exact_rows_and_keeps_the_decision(wb):
    _record_rows(wb)
    p = {r["file"]: r for r in _props(wb, "defi_snacks")["proposals"]}
    c = p["defi_snacks/research/collected.jsonl"]
    a = p["defi_snacks/extras/observatory_aged_out.json"]
    assert c["decision"] == "pending" and c["rows"] == 2 and c["locations"] == ["line 2", "line 3"] and len(c["row_ids"]) == 2
    assert a["rows"] == 16 and len(set(a["row_ids"])) == 16 and a["locations"][0] == "items[0]"


def test_a3_remove_takes_out_only_the_flagged_rows_count_checked_and_keeps_every_other_row_byte_for_byte(wb, tmp_path, capsys, monkeypatch):
    from contentintel import brand_guard as BG
    from contentintel.store import _dump
    before = {s: {"c": (wb / s / "research" / "collected.jsonl").read_text(), "a": (wb / s / "extras" / "observatory_aged_out.json").read_text()} for s in ("defi_snacks", "duderobe")}
    _record_rows(wb)
    for s in ("defi_snacks", "duderobe"):
        _set(wb, s, "remove")
    capsys.readouterr()
    monkeypatch.setenv("BRAND_FIX_COMMIT_NOTE", str(tmp_path / "note.txt"))
    assert BG.main(["--apply-approved", str(wb), str(BRANDS)]) == 0               # nothing is left to flag afterwards
    assert (tmp_path / "note.txt").read_text() == ("removed 36 wrong-brand row(s) (count-checked, 0 other rows touched) from 4 file(s): defi_snacks/extras/observatory_aged_out.json, "
                                                  "defi_snacks/research/collected.jsonl, duderobe/extras/observatory_aged_out.json, duderobe/research/collected.jsonl")          # the save commit is named by it
    (tmp_path / "note.txt").unlink()
    out = capsys.readouterr().out
    removed = [ln for ln in out.splitlines() if ln.startswith("brand-fix REMOVED:")]
    assert len(removed) == 4 and "4 exact row(s)" not in out
    assert "brand-fix REMOVED: defi_snacks: defi_snacks/research/collected.jsonl: 2 row(s) naming 'Swoveralls' removed (line 2, line 3); 2 other row(s) kept unchanged (0 touched)" in out
    assert "36 exact row(s) removed by approved remove" in out                    # 2 + 16 for each brand
    for s, n_aged in (("defi_snacks", 30), ("duderobe", 49)):
        old_lines = before[s]["c"].split("\n")
        new_lines = (wb / s / "research" / "collected.jsonl").read_text().split("\n")
        assert new_lines == [old_lines[0], old_lines[3], ""]                     # lines 2 and 3 (the copied Swoveralls search) gone; lines 1 and 4 exactly as they were
        old_doc = json.loads(before[s]["a"])
        keep = [e for e in old_doc["items"] if "swoveralls" not in json.dumps(e).lower()]
        assert len(keep) == n_aged - 16
        assert (wb / s / "extras" / "observatory_aged_out.json").read_text() == _dump({**old_doc, "items": keep}, False)          # the same writer format as the store: every other entry byte-for-byte
        assert (tmp_path / "backups" / s / "research" / "collected.jsonl.before-brand-fix").read_text() == before[s]["c"]
        assert (tmp_path / "backups" / s / "extras" / "observatory_aged_out.json.before-brand-fix").read_text() == before[s]["a"]
        assert {r["decision"] for r in _props(wb, s)["proposals"]} == {"removed"} and {r["removed_rows"] for r in _props(wb, s)["proposals"]} == {2, 16}
    # a second run changes nothing and the removed rows stay on record
    capsys.readouterr()
    assert BG.main(["--apply-approved", "--propose", str(wb), str(BRANDS)]) == 0
    assert {r["decision"] for r in _props(wb, "duderobe")["proposals"]} == {"removed"} and not (tmp_path / "note.txt").exists()
    assert "no proposal is set to remove" in capsys.readouterr().out


def test_a3_remove_refuses_and_changes_nothing_when_the_rows_differ_from_what_was_approved(wb, capsys):
    from contentintel import brand_guard as BG
    _record_rows(wb)
    _set(wb, "defi_snacks", "remove")
    _set(wb, "duderobe", "remove")
    f = wb / "defi_snacks" / "research" / "collected.jsonl"
    f.write_text(f.read_text() + json.dumps({"at": "x", "items": [{"title": "Swoveralls new row"}]}) + "\n")      # a third row appeared after the approval
    a = wb / "duderobe" / "extras" / "observatory_aged_out.json"                                                    # and in DudeRobe one recorded row was edited after the approval
    doc = json.loads(a.read_text())
    doc["items"][3]["reason"] = "edited"
    a.write_text(json.dumps(doc, ensure_ascii=False, sort_keys=True, indent=1))
    snap_a = a.read_text()
    snap = f.read_text()
    out = BG.remove_approved(str(wb), str(BRANDS))
    assert any("collected.jsonl: REFUSED remove: 3 row(s) name 'Swoveralls' now, the proposal recorded 2" in ln for ln in out)
    assert f.read_text() == snap and {r["decision"] for r in _props(wb, "defi_snacks")["proposals"] if r["file"].endswith("collected.jsonl")} == {"remove"}
    assert any("duderobe/extras/observatory_aged_out.json: REFUSED remove: 16 row(s) name 'Swoveralls' now, the proposal recorded 16 (or a recorded row changed)" in ln for ln in out) and a.read_text() == snap_a
    assert sum(ln.startswith("brand-fix REMOVED:") for ln in out) == 2          # the two untouched approvals (DeFi's aged-out list, DudeRobe's collected lines) still go: each proposal is checked on its own


def test_a3_remove_refuses_without_recorded_rows_and_when_the_name_is_also_outside_the_rows(wb, tmp_path):
    from contentintel import brand_guard as BG
    _set(wb, "duderobe", "remove")                                    # the real proposals as they are today: no rows recorded yet
    snap = (wb / "duderobe" / "research" / "collected.jsonl").read_text()
    out = BG.remove_approved(str(wb), str(BRANDS))
    assert sum("REFUSED remove: the proposal records no exact rows" in ln for ln in out) == 2 and (wb / "duderobe" / "research" / "collected.jsonl").read_text() == snap
    # a name ALSO outside the list entries (here in the note) cannot be cleaned by removing rows: refused
    a = wb / "duderobe" / "extras" / "observatory_aged_out.json"
    doc = json.loads(a.read_text())
    doc["note"] = "Swoveralls note"
    a.write_text(json.dumps(doc, ensure_ascii=False, sort_keys=True, indent=1))
    rec = BG._row_record(a, "Swoveralls")
    assert rec["rows"] == 0 and "also named outside the list entries" in rec["rows_note"]


def test_a3_apply_is_refused_by_default_treated_as_pending_and_changes_nothing(wb):
    from contentintel import brand_guard as BG
    _set(wb, "defi_snacks", "apply")
    snap = (wb / "defi_snacks" / "research" / "collected.jsonl").read_text()
    out = BG.apply_approved(str(wb), str(BRANDS))
    assert len(out) == 2 and all(ln.startswith("brand-fix REFUSED: defi_snacks:") and "WHOLE file" in ln and "Treated as pending; nothing changed" in ln for ln in out)
    assert (wb / "defi_snacks" / "research" / "collected.jsonl").read_text() == snap and {r["decision"] for r in _props(wb, "defi_snacks")["proposals"]} == {"apply"}
    assert BG._pending(str(wb)) == 4                                  # the 2 refused applies still count as waiting
    assert any("decision apply (refused: whole-file apply is off)" in ln for ln in BG.pending_lines(str(wb)))


def test_a3_an_approved_removal_is_never_widened_by_a_later_write_proposals(wb):
    from contentintel import brand_guard as BG
    _record_rows(wb)
    _set(wb, "duderobe", "remove")
    ids = {r["file"]: r["row_ids"] for r in _props(wb, "duderobe")["proposals"]}
    f = wb / "duderobe" / "research" / "collected.jsonl"
    f.write_text(f.read_text() + json.dumps({"items": [{"title": "Swoveralls later row"}]}) + "\n")
    BG.run(str(wb), str(BRANDS), write=True)
    assert {r["file"]: r["row_ids"] for r in _props(wb, "duderobe")["proposals"]} == ids


def test_a3_brand_fix_workflow_runs_remove_on_its_apply_approved_path_and_keeps_whole_file_apply_off_by_default():
    import yaml
    wf = yaml.safe_load((ROOT / ".github" / "workflows" / "brand-fix.yml").read_text())
    on = wf.get("on", wf.get(True))
    assert on["workflow_dispatch"]["inputs"]["apply_approved"]["default"] is True
    step = next(s for s in wf["jobs"]["fix"]["steps"] if s.get("name", "").startswith("Fix the wrong-brand data"))
    assert step["env"]["BRAND_FIX_ALLOW_WHOLE_FILE_APPLY"] == "${{ vars.BRAND_FIX_ALLOW_WHOLE_FILE_APPLY || 'false' }}"
    assert 'flag="--apply-approved"' in step["run"]
    src = (ROOT / "contentintel" / "brand_guard.py").read_text()
    assert "lines_out += remove_approved(data_dir, brands_dir)" in src


# ---- ITEM 10: removed products get a catalogue status, never a delete ---------------------------------------------------------------------------------------

T0, T1, T2, T3 = "2026-12-20T08:00:00Z", "2026-12-21T08:00:00Z", "2026-12-22T08:00:00Z", "2026-12-23T08:00:00Z"


def _baselined(tmp_path):
    from conftest import raw_products
    from contentintel.brands import load_brand
    from contentintel.store import Store
    from contentintel.sync import confirm_baseline, run_sync
    swov = load_brand("swoveralls", str(BRANDS))
    store = Store(tmp_path / "data")
    run_sync(swov, store, raw_products=raw_products("swoveralls_full_72.json"), now=T0)
    confirm_baseline("swoveralls", store, 72, "tester", T0)
    return swov, store


def _without(handles):
    from conftest import raw_products
    return [p for p in raw_products("swoveralls_full_72.json") if p["handle"] not in handles]


def _pid(store, handle):
    return next(pid for pid, e in store.load_registry("swoveralls").items() if e["handle"] == handle)


def test_a10_status_available_out_of_stock_dormant_and_a_page_that_still_opens_stays_missing_from_feed():
    from contentintel import sync as S
    reg = {"1": {"presence": "present", "title": "A", "handle": "a"}, "2": {"presence": "present", "title": "B", "handle": "b"},
           "3": {"presence": "suspected_removed", "title": "Gone", "handle": "gone"},
           "7215056781423": {"presence": "suspected_removed", "title": "Swoveralls - Dino Navy - Coming Soon!", "handle": "swoveralls-dino-print"},
           "5": {"presence": "suspected_removed", "title": "Unread", "handle": "unread"}}
    recs = {"1": {"in_stock": True}, "2": {"in_stock": False}}
    probes = {"3": ("gone from the store", 404), "7215056781423": ("still served by the store (only missing from the feed)", 200), "5": ("unknown", 0)}
    ch = S.update_catalogue_status(reg, recs, probes, T1)
    assert {k: v.get("catalogue_status") for k, v in reg.items()} == {"1": None, "2": None, "3": "dormant", "7215056781423": "missing from feed", "5": "missing from feed"}          # a product that never left the feed is read from the feed, not written (a quiet sync writes nothing)
    assert [S.catalogue_status_of(reg[k], recs.get(k)) for k in ("1", "2", "3")] == ["available", "out of stock", "dormant"]
    assert reg["3"]["dormant_since"] == T1 and reg["3"]["status_history"] == [{"status": "dormant", "at": T1, "why": "gone from the store's feed and the store's own page answers 404"}]
    assert "dormant_since" not in reg["7215056781423"] and "still opens (200): not dormant" in ch["7215056781423"][2]
    # a later sync whose page check fails never flips a dormant product back; a second identical sync changes nothing
    assert S.update_catalogue_status(reg, recs, {"3": ("unknown", 0)}, T2) == {}
    assert reg["3"]["catalogue_status"] == "dormant" and reg["3"]["status_since"] == T1
    # it returns: restored automatically, history kept
    reg["3"]["presence"] = "present"
    S.update_catalogue_status(reg, {**recs, "3": {"in_stock": True}}, {}, T3)
    assert reg["3"]["catalogue_status"] == "available" and reg["3"]["restored_at"] == T3 and [h["status"] for h in reg["3"]["status_history"]] == ["dormant", "available"]
    assert reg["3"]["dormant_since"] == T1 and "restored automatically" in reg["3"]["status_history"][-1]["why"]


def test_a10_the_sync_command_records_dormant_keeps_every_product_and_stops_listing_dormant_ones(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("CATALOGUE_AUTO_ARCHIVE", "off")          # ANSWERS I8: the switched-off path (removals wait for a person), as before
    from contentintel import cli, research_tools
    swov, store = _baselined(tmp_path)
    navy, dino = _pid(store, "swoveralls-navy"), _pid(store, "swoveralls-midnight-black")
    feed = tmp_path / "feed.json"
    feed.write_text(json.dumps({"products": _without({"swoveralls-navy", "swoveralls-midnight-black"})}))
    asked = []

    def fake_get(url, headers=None, timeout=None):
        asked.append(url)
        return (404, "") if "swoveralls-navy" in url else (200, "{}")
    monkeypatch.setattr(research_tools, "default_get", fake_get)
    argv = ["sync", "--brand", "swoveralls", "--from-file", str(feed), "--data-dir", str(tmp_path / "data"), "--brands-dir", str(BRANDS)]
    cli._main(argv)
    out = capsys.readouterr().out
    reg = store.load_registry("swoveralls")
    assert len(reg) == 72 and reg[navy]["catalogue_status"] == "dormant" and reg[dino]["catalogue_status"] == "missing from feed"
    assert reg[navy]["presence"] == "suspected_removed"                                     # still a suspected removal: Catalogue admin's confirm-removed keeps working
    assert "catalogue status: swoveralls: 65 available, 5 out of stock, 1 dormant, 1 missing from feed; 2 changed this sync" in out
    assert f"  status: Swoveralls - Navy (id {navy}): unset -> dormant: gone from the store's feed and the store's own page answers 404" in out
    assert "Dormant products: 1 (gone from the store's feed" in out
    listed = out.split("Suspected removals awaiting confirmation:")[1]
    assert "Swoveralls - Midnight Black" in listed and "Swoveralls - Navy (id" not in listed
    # the next sync lists the dormant one again only as a count
    capsys.readouterr()
    cli._main(argv)
    out2 = capsys.readouterr().out
    assert "0 changed this sync" in out2 and "Swoveralls - Navy (id" not in out2 and "Dormant products: 1" in out2
    # confirm-removed and reset-baseline still work
    from contentintel.sync import confirm_removed, reset_baseline
    assert confirm_removed("swoveralls", store, navy, "Harish", T2)["presence"] == "confirmed_removed"
    assert reset_baseline("swoveralls", store, "Harish", T2)["count"] == 72
    # the product comes back: restored automatically
    feed.write_text(json.dumps({"products": _without(set())}))
    from contentintel.sync import confirm_baseline, run_sync
    from conftest import raw_products
    run_sync(swov, store, raw_products=raw_products("swoveralls_full_72.json"), now=T3)
    confirm_baseline("swoveralls", store, 72, "tester", T3)
    capsys.readouterr()
    cli._main(argv)
    reg = store.load_registry("swoveralls")
    assert reg[navy]["catalogue_status"] == "available" and reg[navy].get("restored_at") and [h["status"] for h in reg[navy]["status_history"]][-2:] == ["dormant", "available"]


def test_a10_a_blocked_sync_or_the_owner_switch_off_changes_no_status(tmp_path, monkeypatch):
    from contentintel import sync as S
    swov, store = _baselined(tmp_path)
    before = store.load_registry("swoveralls")
    blocked = S.SyncResult(brand="swoveralls", state="blocked", gate=None, count=0)
    assert "not updated: this sync was blocked" in S.record_catalogue_status(store, "swoveralls", blocked, {}, T1)[0]
    monkeypatch.setenv("CATALOGUE_STATUS", "off")
    ok = S.SyncResult(brand="swoveralls", state="ok", gate=None, count=72)
    assert "OFF by the owner" in S.record_catalogue_status(store, "swoveralls", ok, {}, T1)[0]
    assert store.load_registry("swoveralls") == before
    monkeypatch.delenv("CATALOGUE_STATUS")
    assert "67 available, 5 out of stock, 0 dormant, 0 missing from feed; 0 changed" in S.record_catalogue_status(store, "swoveralls", ok, {}, T1)[0]
    assert store.load_registry("swoveralls") == before                                             # nothing left the feed: the registry is not rewritten


def test_a10_the_products_tab_shows_the_status_and_the_status_tab_counts_dormant_instead_of_repeating_the_list(tmp_path, monkeypatch):
    monkeypatch.setenv("CATALOGUE_AUTO_ARCHIVE", "off")          # ANSWERS I8: the switched-off path (removals wait for a person), as before
    from fake_sheets import FakeClient, read
    from contentintel import sheets
    from contentintel import sync as S
    from contentintel.sync import run_sync
    swov, store = _baselined(tmp_path)
    client = FakeClient()
    sheets.run_sheets([swov], store, key_json="{}", share_emails=["me@kelson.agency"], config={}, now=T1, dry_run=False, folder_id=None, connect_fn=lambda key: (client, "bot@x"))
    navy, black = _pid(store, "swoveralls-navy"), _pid(store, "swoveralls-midnight-black")
    res = run_sync(swov, store, raw_products=_without({"swoveralls-navy", "swoveralls-midnight-black"}), now=T2)
    S.record_catalogue_status(store, "swoveralls", res, {navy: ("gone from the store", 404), black: ("still served", 200)}, T2)
    sheets.run_sheets([swov], store, key_json="{}", share_emails=["me@kelson.agency"], config={}, now=T3, dry_run=False, folder_id=None, connect_fn=lambda key: (client, "bot@x"))
    sp = client.created[0]
    t = {w.title: w for w in sp.worksheets()}
    header, rows = read(t["Products"])
    by = {r["product_id"]: r for r in rows}
    assert "catalogue_status" in header and len(rows) == 72
    assert by[navy]["catalogue_status"] == "dormant" and by[navy]["status_since"] == T2 and by[navy]["status"] == "suspected_removed"
    assert by[black]["catalogue_status"] == "missing from feed" and next(r for r in rows if r["handle"] == "swoveralls-cat")["catalogue_status"] in ("available", "out of stock")
    status = {r[0]: r[1] for r in t["Status"].get_all_values()}
    assert status["Suspected removals"] == "1: Swoveralls - Midnight Black"
    assert status["Dormant products"].startswith("1 (gone from the store")


# ---- ITEM 11: wrong benchmark pages: skip honoured everywhere (N7) and the automated checker -----------------------------------------------------------

def _bstate(*rows):
    from contentintel import benchmarks as bench
    return {"version": 1, "items": {bench.norm_name(n): {"name": n, "kind": k, "status": "resolved", "page_id": pid, "page_name": pn or n} for n, k, pid, pn in rows}}


def test_a11_defi_snacks_research_yaml_skips_bitsmith_agency_by_the_documented_route():
    from contentintel import research as R
    from contentintel.brands import load_brand
    b = load_brand("defi_snacks", str(BRANDS))
    assert R.load_brand_research(b, root=str(BRANDS))["collect"]["ads"]["benchmark_pages"] == {"Bitsmith Agency, LLC": "skip"}


def test_a11_n7_facebook_page_posts_honour_skip_like_the_ad_library(tmp_path, capsys):
    """Collect #125 read Cotopaxi, Dollar Shave Club and Liquid Death for Swoveralls though they are set to skip: the Page-posts part followed every resolved benchmark."""
    from types import SimpleNamespace
    from contentintel import facebook_posts as FP
    from contentintel.store import Store
    store = Store(tmp_path / "data")
    store.write_benchmarks("swoveralls", _bstate(("Cotopaxi", "benchmark", "111111", None), ("Dollar Shave Club", "benchmark", "222222", None), ("Liquid Death", "benchmark", "333333", None),
                                                 ("Gymshark", "benchmark", "444444", None), ("Swoveralls", "own", "555555", None)))
    cfg = {"ads": {"pages": [], "benchmark_pages": {"Cotopaxi": "skip", "Dollar Shave Club": "skip", "Liquid Death": "skip"}}, "facebook": {"pages": []}}
    pages = FP.pages_for(cfg, store.read_benchmarks("swoveralls"))
    assert [p["name"] for p in pages] == ["Gymshark", "Swoveralls"]
    assert sorted(FP.SKIPPED) == ["Cotopaxi", "Dollar Shave Club", "Liquid Death"]
    # the whole command, with the real Swoveralls research.yaml (its four owner skips)
    args = SimpleNamespace(brand="swoveralls", brands_dir=str(BRANDS), backend="apify", per_page=12, data_dir=str(tmp_path / "data"))
    FP.run_facebook(args, store, "2026-12-22T10:00:00Z", environ={})
    out = capsys.readouterr().out
    assert "facebook: swoveralls: skipped (set to skip in research.yaml or by the benchmark checker): Cotopaxi, Dollar Shave Club, Liquid Death" in out


def test_a11_facebook_page_posts_honour_the_checkers_auto_skip_and_the_owner_switch(tmp_path, capsys, monkeypatch):
    from types import SimpleNamespace
    from contentintel import benchmark_check as BC
    from contentintel import facebook_posts as FP
    from contentintel.store import Store
    store = Store(tmp_path / "data")
    store.write_benchmarks("defi_snacks", _bstate(("Meta for Business", "benchmark", "74100576336", None), ("KIND Snacks", "benchmark", "100064818367636", None)))
    BC.save_checks(store.data_dir, "defi_snacks", {"version": 1, "items": {"metaforbusiness": {"name": "Meta for Business", "verdict": "skip", "reason": "an ad platform's own page", "page_id": "74100576336"}}})
    args = SimpleNamespace(brand="defi_snacks", brands_dir=str(BRANDS), backend="apify", per_page=12, data_dir=str(tmp_path / "data"), research_config=str(ROOT / "research.yaml"))
    FP.run_facebook(args, store, "2026-12-22T10:00:00Z", environ={})
    assert "skipped (set to skip in research.yaml or by the benchmark checker): Meta for Business" in capsys.readouterr().out
    off = tmp_path / "research_off.yaml"
    off.write_text("collectors:\n  benchmarks:\n    check_fit: false\n")
    args.research_config = str(off)
    FP.run_facebook(args, store, "2026-12-22T10:00:00Z", environ={})
    assert "skipped (set to skip" not in capsys.readouterr().out                                  # switch off: the checker's verdict is not applied (the owner's own skips still are)
    assert BC.check_fit_on(str(off)) is False and BC.check_fit_on(str(ROOT / "research.yaml")) is True


def test_a11_rules_skip_an_agency_and_an_ad_platform_page_keep_a_catalogue_rival_and_leave_another_industry_to_the_ai():
    from contentintel import benchmark_check as BC
    words = {"snack", "bite", "chocolate", "superfood", "shake"}
    assert BC.rule_check("Bitsmith Agency, LLC", "Bitsmith Agency, LLC | Atlanta GA", words)[0] == "skip"
    assert BC.rule_check("Meta for Business", "Meta for Business", words)[:2] == ("skip", "agency_or_service")
    assert BC.rule_check("Facebook Ads", "", words)[:2] == ("skip", "ad_platform")
    assert BC.rule_check("KIND Snacks", "KIND Snacks | New York NY", words)[:2] == ("keep", "direct")
    for name in ("Nike", "Apple", "Whirlpool", "Liquid Death"):
        assert BC.rule_check(name, name, words)[0] == "ai"


class _Judge:
    def __init__(self, answer):
        self.answer, self.asked = answer, []

    def json_task(self, system, user, max_tokens=None):
        self.asked.append(user)
        if isinstance(self.answer, Exception):
            raise self.answer
        return self.answer


def test_a11_the_checker_auto_skips_wrong_pages_flags_doubt_and_never_skips_a_cross_industry_benchmark(tmp_path):
    from types import SimpleNamespace
    from contentintel import benchmark_check as BC
    from contentintel.store import Store
    store = Store(tmp_path / "data")
    brand = SimpleNamespace(slug="defi_snacks", name="Defi Snacks")
    state = _bstate(("Meta for Business", "benchmark", "74100576336", None), ("Bitsmith Agency, LLC", "benchmark", "100071792161224", None), ("KIND Snacks", "benchmark", "1", None),
                    ("Nike", "benchmark", "15087023444", None), ("Whirlpool", "benchmark", "152290218141343", None), ("Weekend Tips", "benchmark", "9", "Growth Page"),
                    ("Odd Page", "benchmark", "8", None), ("Defi Snacks", "own", "7", None))
    # the AI pool says Nike is skip (another industry) and Whirlpool is uncertain: neither may be skipped; Growth Page is an ad platform's own page with high confidence: skipped
    judge = _Judge({"p1": {"verdict": "skip", "kind": "cross_industry", "confidence": 0.95, "reason": "not a snack brand"},
                    "p2": {"verdict": "skip", "kind": "not_a_brand", "confidence": 0.5, "reason": "maybe a fan page"},
                    "p3": {"verdict": "skip", "kind": "ad_platform", "confidence": 0.9, "reason": "an ads tutorial page"},
                    "p4": {"verdict": "uncertain", "kind": "unknown", "confidence": 0.2, "reason": "cannot tell"}})
    checks, lines = BC.run_check(brand, store, state, {"Bitsmith Agency, LLC": "skip"}, judge, T1, cat_words={"snack", "bite", "chocolate"})
    v = {k: e["verdict"] for k, e in checks["items"].items()}
    assert v == {"metaforbusiness": "skip", "kindsnacks": "keep", "nike": "review", "oddpage": "review", "weekendtips": "skip", "whirlpool": "review"}          # Bitsmith (owner skip) and the own page are never checked
    assert len(judge.asked) == 1 and "Nike" in judge.asked[0] and "Meta for Business" not in judge.asked[0] and "Bitsmith" not in judge.asked[0]
    assert checks["items"]["metaforbusiness"]["by"] == "rules" and checks["items"]["nike"]["by"].startswith("ai:")
    assert any(ln.startswith("  AUTO-SKIPPED Meta for Business:") for ln in lines) and any(ln.startswith("  NEEDS YOU   Nike:") for ln in lines)
    assert json.loads((tmp_path / "data" / "defi_snacks" / "research" / "benchmark_checks.json").read_text())["items"]["metaforbusiness"]["verdict"] == "skip"
    assert BC.skip_keys({"Bitsmith Agency, LLC": "skip"}, checks) == {"bitsmithagency", "metaforbusiness", "weekendtips"}
    # a fresh verdict is not asked again; a broken answer changes nothing
    again = _Judge(RuntimeError("pool down"))
    BC.run_check(brand, store, state, {"Bitsmith Agency, LLC": "skip"}, again, T2, cat_words={"snack"})
    assert again.asked == []
    state2 = _bstate(("Graza", "benchmark", "5", None))
    c2, l2 = BC.run_check(SimpleNamespace(slug="b2", name="B2"), store, state2, {}, _Judge(RuntimeError("pool down")), T1, cat_words=set())
    assert c2["items"] == {} and any("could not answer" in ln for ln in l2)


def test_a11_the_checker_runs_inside_collect_before_pages_are_followed_and_its_skip_stops_the_follow(tmp_path, swov):
    """A real Collect run (the Ad Library pretended): a page the look-up resolves this run is checked before it is followed in the same run."""
    from test_autoseeds import SEEDS, claude_with, seeded
    from test_follow_plan_run import meta_world, run, page_url, P_GYM
    from contentintel import browser as B
    from contentintel import collectors as C
    cfg = B.load_browser_settings(str(ROOT / "browser.yaml"))
    settings = C.load_collector_settings("does-not-exist.yaml")
    assert settings.benchmark_check_fit is True
    store = seeded(tmp_path, swov)
    f = meta_world(cfg)
    claude = claude_with(SEEDS)
    claude.json_answers = [{"p1": {"verdict": "skip", "kind": "agency_or_service", "confidence": 0.95, "reason": "a fitness agency page"}}]          # p1 = Gymshark (resolved this run), p2 = Oodie (ambiguous): no answer, stays
    result = run(store, tmp_path, swov, cfg, settings, f, claude)
    checks = json.loads((tmp_path / "data" / "swoveralls" / "research" / "benchmark_checks.json").read_text())
    assert checks["items"]["gymshark"]["verdict"] == "skip"
    assert page_url(P_GYM) not in f.browsers["meta_ads"].opened                         # resolved this run, checked, auto-skipped: never followed
    assert any("AUTO-SKIPPED Gymshark" in n for n in result.notes) and "Gymshark" in claude.json_calls[0][1] and claude.json_calls[0][0] == C.__dict__.get("_BC_SYSTEM", __import__("contentintel.benchmark_check", fromlist=["x"]).SYSTEM)


def test_a11_the_benchmark_check_lane_is_ranked_free_pool_first_with_a_probe():
    import yaml
    from contentintel import services
    from contentintel.ai import ranking
    from contentintel import benchmark_check as BC
    lanes = yaml.safe_load((ROOT / "ai_lanes.yaml").read_text())["lanes"]
    lane = lanes["benchmark_check_json"]
    assert services.JOB_LANES["benchmark_check"] == "benchmark_check_json" and "benchmark_check_json" in ranking.JOBS
    assert lane["chain"] and all(r["provider"] != "anthropic" for r in lane["chain"]) and lane["claude_fallback"] is False
    assert "benchmark_check_json" in ranking.probes()
    good = {"p1": {"verdict": "keep", "kind": "direct", "confidence": 0.9, "reason": ""}, "p2": {"verdict": "skip", "kind": "agency_or_service", "confidence": 0.9, "reason": ""},
            "p3": {"verdict": "skip", "kind": "ad_platform", "confidence": 0.9, "reason": ""}, "p4": {"verdict": "keep", "kind": "cross_industry", "confidence": 0.9, "reason": ""}}
    assert BC.probe_score(good) == 1.0 and BC.probe_score({**good, "p4": {**good["p4"], "verdict": "skip"}}) == 0.75 and BC.probe_score({}) == 0.0


def test_a11_the_benchmarks_tab_shows_the_checkers_verdict_and_the_owners_decision(tmp_path):
    from fake_sheets import FakeClient, read
    from contentintel import benchmark_check as BC
    from contentintel import sheets
    from contentintel.brands import load_brand
    swov, store = _baselined(tmp_path)
    store.write_benchmarks("swoveralls", _bstate(("Cotopaxi", "benchmark", "111111", None), ("Some Agency", "benchmark", "222222", None), ("Gymshark", "benchmark", "333333", None)))
    BC.save_checks(store.data_dir, "swoveralls", {"version": 1, "items": {"someagency": {"name": "Some Agency", "verdict": "skip", "reason": "the page name says 'Agency'"},
                                                                         "gymshark": {"name": "Gymshark", "verdict": "review", "reason": "cannot tell"}}})
    client = FakeClient()
    sheets.run_sheets([load_brand("swoveralls", str(BRANDS))], store, key_json="{}", share_emails=["me@kelson.agency"], config={}, now=T1, dry_run=False, folder_id=None, connect_fn=lambda key: (client, "bot@x"))
    header, rows = read({w.title: w for w in client.created[0].worksheets()}["Benchmarks"])
    by = {r["name"]: r["fit_check"] for r in rows}
    assert by == {"Cotopaxi": "decided by you in research.yaml", "Some Agency": "AUTO-SKIPPED: the page name says 'Agency'", "Gymshark": "NEEDS YOU: cannot tell"}
    assert header[-1] == "Review"


def test_a11_competitor_discovery_and_research_peers_leave_out_skipped_and_cross_industry_pages(tmp_path):
    from types import SimpleNamespace
    from contentintel import benchmark_check as BC
    from contentintel import research_tools as RT
    from contentintel.brands import load_brand
    from contentintel.observatory import discovery as D
    from contentintel.store import Store
    store = Store(tmp_path / "data")
    brand = load_brand("swoveralls", str(BRANDS))
    store.write_benchmarks("swoveralls", _bstate(("Cotopaxi", "benchmark", "111111", None), ("Some Agency", "benchmark", "222222", None), ("Nike", "benchmark", "333333", None), ("Madepants", "benchmark", "444444", None)))
    BC.save_checks(store.data_dir, "swoveralls", {"version": 1, "items": {"someagency": {"name": "Some Agency", "verdict": "skip"}, "nike": {"name": "Nike", "verdict": "keep", "kind": "cross_industry"}}})
    assert D._benchmark_not_rivals(store, brand, str(BRANDS)) >= {"cotopaxi", "someagency", "nike"} and "madepants" not in D._benchmark_not_rivals(store, brand, str(BRANDS))
    ents = D.extract_entities(store, brand, T1)                                                       # the live discovery step: only Madepants carries the benchmark signal
    assert "benchmarks" in ents["madepants"]["sources"] and ents["madepants"]["signals"]["benchmark"] == 1
    assert not any("benchmarks" in ents[k]["sources"] for k in ("cotopaxi", "someagency", "nike") if k in ents)
    skipped = RT._skipped_names(SimpleNamespace(brands_dir=str(BRANDS), data_dir=str(tmp_path / "data")), "swoveralls")
    assert "someagency" in skipped and "cotopaxi" in skipped and "nike" not in skipped


# ---- ITEM 20: empty sitemap: the cause is said, it is never evidence, and the product sitemap is what is read ---------------------------------------------

SM = FIX / "sitemap"


def _sm_get(index="index_agentic_first.xml", products="products_1.xml", seen=None):
    def get_text(url):
        if seen is not None:
            seen.append(url)
        if url.endswith("/sitemap.xml"):
            return (SM / index).read_text()
        if "sitemap_products" in url:
            return (SM / products).read_text()
        if "agentic" in url:
            return (SM / "agentic.xml").read_text()
        raise AssertionError(f"a non-product sitemap was read: {url}")
    return get_text


def test_a20_the_catalogue_cross_check_reads_only_product_sitemaps_with_shopifys_new_agentic_file_first():
    from contentintel import shopify_fetch as SF
    seen = []
    assert SF.fetch_sitemap_handles("shop.test", _sm_get(seen=seen)) == ["alpha-bite", "beta-shake", "gamma-bar"]
    assert seen == ["https://shop.test/sitemap.xml", "https://shop.test/sitemap_products_1.xml?from=1001&to=9009"]
    assert SF.LAST_SITEMAP["product_files"] == 1 and SF.LAST_SITEMAP["handles"] == 3 and "sitemap_agentic_discovery.xml" in SF.LAST_SITEMAP["other_children"]


def test_a20_an_empty_sitemap_says_its_cause_store_side(monkeypatch):
    from contentintel import cli
    from contentintel import shopify_fetch as SF
    assert SF.fetch_sitemap_handles("shop.test", _sm_get(products="products_empty.xml")) == []
    line = cli._sitemap_line("defi_snacks", "shop.test", [])
    assert line.startswith("Sitemap cross-check: defi_snacks: EMPTY: shop.test's sitemap listed no product (the product sitemap file(s) list no /products/ address: store-side")
    assert "NOT used as evidence: no drop is accepted and no product is marked removed because of it" in line
    assert SF.fetch_sitemap_handles("shop.test", _sm_get(index="index_no_products.xml")) == []
    assert "the sitemap index lists no product sitemap (sitemap_products_*.xml): store-side" in cli._sitemap_line("x", "shop.test", [])
    SF.fetch_sitemap_handles("shop.test", _sm_get())
    assert cli._sitemap_line("defi_snacks", "shop.test", ["a", "b", "c"]) == "Sitemap cross-check: defi_snacks: 3 product address(es) read from 1 product sitemap file(s) of shop.test; compared with the feed by the gate"


def test_a20_the_sync_prints_the_sitemap_result_every_run_and_an_empty_one_never_marks_a_removal(tmp_path, monkeypatch, capsys):
    from test_pipeline import Site
    from contentintel import cli
    from contentintel import shopify_fetch as SF
    from contentintel import sync as sync_mod
    site = Site("swoveralls_full_72.json")
    monkeypatch.setattr(sync_mod, "fetch_products", site.fetch)
    listed = {"value": [p["handle"] for p in site.products]}

    def fake_sitemap(domain):
        SF.LAST_SITEMAP.clear()
        SF.LAST_SITEMAP.update(domain=domain, product_files=1, handles=len(listed["value"]), empty_why="" if listed["value"] else "the product sitemap file(s) list no /products/ address: store-side (the store's product sitemap is empty)")
        return list(listed["value"])
    monkeypatch.setattr(cli, "fetch_sitemap_handles", fake_sitemap)
    argv = ["sync", "--brand", "swoveralls", "--sitemap", "--data-dir", str(tmp_path / "data"), "--brands-dir", str(BRANDS)]
    cli._main(argv)
    cli._main(["confirm-baseline", "--brand", "swoveralls", "--count", "72", "--by", "tester", "--data-dir", str(tmp_path / "data"), "--brands-dir", str(BRANDS)])
    capsys.readouterr()
    cli._main(argv)
    assert "Sitemap cross-check: swoveralls: 72 product address(es) read from 1 product sitemap file(s) of swoveralls.com" in capsys.readouterr().out
    # the store's sitemap comes back empty while the feed is unchanged: said, warned, nothing marked removed
    listed["value"] = []
    cli._main(argv)
    out = capsys.readouterr().out
    assert "Sitemap cross-check: swoveralls: EMPTY: swoveralls.com's sitemap listed no product" in out and "[warn] The sitemap listed no products" in out
    from contentintel.store import Store
    reg = Store(tmp_path / "data").load_registry("swoveralls")
    assert not any(e["presence"] != "present" for e in reg.values())
    # a REAL drop of 30 products with an empty sitemap is never missed: the sync is blocked and says the drop (the owner's rule: an empty sitemap is not evidence to accept it)
    site.products = site.products[:42]
    cli._main(argv)
    out = capsys.readouterr().out
    assert "Gate: fail" in out and "Product count fell from 72 to 42" in out and "Generation blocked" in out
    assert not any(e["presence"] != "present" for e in Store(tmp_path / "data").load_registry("swoveralls").values())


def test_a20_the_weekly_proof_reads_the_product_sitemap_first_not_shopifys_one_address_agentic_file():
    from contentintel.observatory import acceptance_checks as AC
    from contentintel.observatory import config as OC

    class Resp:
        def __init__(self, body):
            self.body, self.headers = body.encode(), {}

    class Client:
        def __init__(self):
            self.urls = []

        def sitemaps_from_robots(self, base):
            return []

        def get(self, url, accept=None, max_bytes=None):
            self.urls.append(url)
            if url.endswith("/sitemap.xml"):
                return Resp((SM / "index_agentic_first.xml").read_text())
            return Resp((SM / ("agentic.xml" if "agentic" in url else "products_1.xml")).read_text())
    c = Client()
    checks = AC.make_checks("shop.test", OC.load_settings(), "ops@example.com", "2026-12-22T10:00:00Z", client=c)
    items, said = checks[("competitor_stores", "sitemap")]()
    assert items == 4 and said == "read 4 address(es) from 2 sitemap file(s) of shop.test"            # before: "read 1 address(es) from 2 sitemap file(s)" (the agentic file)
    assert c.urls == ["https://shop.test/sitemap.xml", "https://shop.test/sitemap_products_1.xml?from=1001&to=9009"]


def test_a11_the_idea_bank_and_request_runs_tidy_the_checkers_auto_skips_too(tmp_path, monkeypatch):
    """cli._skipped_brands feeds skip_brands of the Idea Bank and request runs (ideabank.tidy_skipped_brands): the owner's skips plus the checker's auto-skips while check_fit is on."""
    from contentintel import benchmark_check as BC
    from contentintel import cli
    from contentintel.brands import load_brand
    monkeypatch.setitem(cli._RUN, "data_dir", str(tmp_path / "data"))
    monkeypatch.setitem(cli._RUN, "research_config", str(ROOT / "research.yaml"))
    BC.save_checks(str(tmp_path / "data"), "defi_snacks", {"version": 1, "items": {"metaforbusiness": {"name": "Meta for Business", "verdict": "skip", "reason": "ad platform"}}})
    b = load_brand("defi_snacks", str(BRANDS))
    assert cli._skipped_brands(b, str(BRANDS)) == ["Bitsmith Agency, LLC", "Meta for Business"]
    off = tmp_path / "off.yaml"
    off.write_text("collectors:\n  benchmarks:\n    check_fit: false\n")
    monkeypatch.setitem(cli._RUN, "research_config", str(off))
    assert cli._skipped_brands(b, str(BRANDS)) == ["Bitsmith Agency, LLC"]


def test_a10_the_catalogue_sync_workflow_passes_the_owner_switch_on_by_default():
    import yaml
    wf = yaml.safe_load((ROOT / ".github" / "workflows" / "sync.yml").read_text())
    step = next(s for job in wf["jobs"].values() for s in job["steps"] if s.get("name") == "Sync catalogues")
    assert step["env"]["CATALOGUE_STATUS"] == "${{ vars.CATALOGUE_STATUS || 'on' }}" and "--sitemap" in step["run"]
