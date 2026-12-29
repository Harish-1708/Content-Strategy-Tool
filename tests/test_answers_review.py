"""REVIEW OF THE ANSWERS UPDATE (23 Dec 2026): four behaviours of the Answers update that the update's own tests did not pin (a deliberate break of each left every test green).
They are proved here, each with a deliberate break in tests/sabotage/update70_mutations.py (list U131A, ids u131-*):
  - brand_guard.remove_approved puts the original back when the file read back differs from what was approved,
  - a Serper key past its own lifetime cap is never asked,
  - a 410 from the store's own page makes a product dormant (like a 404),
  - Pool retest's workflow really passes a measuring budget that ends before the step's and the job's limits."""
from __future__ import annotations

import json
import re
import shutil
from pathlib import Path
from types import SimpleNamespace

import pytest

from conftest import ROOT

FIX = ROOT / "tests" / "fixtures" / "answers_a"
BRANDS = ROOT / "brands"
T0, T2 = "2026-12-20T08:00:00Z", "2026-12-22T08:00:00Z"


@pytest.fixture
def wb(tmp_path, monkeypatch):
    data = tmp_path / "data"
    shutil.copytree(FIX / "wrong_brand" / "store", data)
    monkeypatch.setenv("BRAND_FIX_BACKUP_DIR", str(tmp_path / "backups"))
    monkeypatch.delenv("BRAND_FIX_ALLOW_WHOLE_FILE_APPLY", raising=False)
    monkeypatch.delenv("BRAND_GUARD_NEW_ONLY", raising=False)
    return data


def test_remove_puts_the_original_back_when_the_file_read_back_is_not_what_was_approved(wb, monkeypatch):
    from contentintel import brand_guard as BG
    BG.run(str(wb), str(BRANDS), write=True)                                    # records rows / row_ids
    for slug in ("defi_snacks", "duderobe"):
        p = wb / slug / "wrong_brand_proposals.json"
        doc = json.loads(p.read_text())
        for r in doc["proposals"]:
            r["decision"] = "remove"
        p.write_text(json.dumps(doc, indent=2))
    f = wb / "defi_snacks" / "research" / "collected.jsonl"
    snap = f.read_text()
    real, calls = BG._matches, {"n": 0}

    def flaky(path, term, text=None):
        calls["n"] += 1
        got = real(path, term, text)
        if text is None and Path(path) == f:                                    # the READ-BACK call (after the write) still finds a row naming the term
            return got[0], got[1], [(1, "x")], got[3]
        return got
    monkeypatch.setattr(BG, "_matches", flaky)
    out = BG.remove_approved(str(wb), str(BRANDS))
    assert f.read_text() == snap, "the original must be put back"
    assert any("collected.jsonl: REFUSED remove: the read-back did not match" in ln and "the original was put back" in ln for ln in out)
    assert {r["decision"] for r in json.loads((wb / "defi_snacks" / "wrong_brand_proposals.json").read_text())["proposals"] if r["file"].endswith("collected.jsonl")} == {"remove"}


def test_a_serper_key_past_its_own_lifetime_cap_is_never_asked_even_when_borrowing():
    from contentintel import providers as P
    pool = P.build_serper({"SERPER_API_KEY": "val-one", "SERPER_API_KEY_2": "val-two"}, http=lambda *a, **k: (200, {}, None), sleep=lambda s: None)
    month = "2026-12"
    usage = {"months": {month: {"serper_dev": 500}}, "lifetime": {"serper_dev": 2400},
             "serper_keys": {"SERPER_API_KEY_2": {"months": {month: 0}, "lifetime": 0}}}          # key 1 holds all 2,400 lifetime credits and the whole month; key 2 holds none
    pool.usage_fn = lambda: usage
    pool.month = month
    pool.key_caps = SimpleNamespace(monthly_cap=250, lifetime_cap=2400)
    order = [n for n, _k in pool._order()]
    assert order == ["SERPER_API_KEY_2"], "key 1 is at its lifetime cap: it must not be asked, not even as a lender"


def test_a_410_from_the_stores_own_page_makes_a_product_dormant_like_a_404(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("CATALOGUE_AUTO_ARCHIVE", "off")          # ANSWERS I8: the store's-own-page check of a suspected removal, the path kept for when the owner switches the automatic archive off
    from conftest import raw_products
    from contentintel import cli, research_tools
    from contentintel.brands import load_brand
    from contentintel.store import Store
    from contentintel.sync import confirm_baseline, run_sync
    swov = load_brand("swoveralls", str(BRANDS))
    store = Store(tmp_path / "data")
    run_sync(swov, store, raw_products=raw_products("swoveralls_full_72.json"), now=T0)
    confirm_baseline("swoveralls", store, 72, "tester", T0)
    feed = tmp_path / "feed.json"
    feed.write_text(json.dumps({"products": [p for p in raw_products("swoveralls_full_72.json") if p["handle"] != "swoveralls-navy"]}))
    monkeypatch.setattr(research_tools, "default_get", lambda url, headers=None, timeout=None: (410, "") if "swoveralls-navy" in url else (200, "{}"))
    cli._main(["sync", "--brand", "swoveralls", "--from-file", str(feed), "--data-dir", str(tmp_path / "data"), "--brands-dir", str(BRANDS)])
    capsys.readouterr()
    reg = store.load_registry("swoveralls")
    states = {v.get("catalogue_status") for v in reg.values() if v.get("presence") == "suspected_removed"}
    assert states == {"dormant"}, "a 410 (gone) must read as dormant, not as 'missing from feed'"


def test_pool_retest_workflow_passes_a_measuring_budget_that_ends_before_the_step_and_the_job_limits():
    text = (ROOT / ".github" / "workflows" / "pool-retest.yml").read_text()
    budget = [int(x) for x in re.findall(r"--budget-minutes\s+(\d+)", text)]
    limits = sorted(int(x) for x in re.findall(r"timeout-minutes:\s*(\d+)", text))
    assert budget and all(b > 0 for b in budget), "no measuring budget is passed: a long run would be cancelled and save nothing"
    step, job = [x for x in limits if x >= 300][:2]
    assert budget[0] < step < job, (budget, step, job)
