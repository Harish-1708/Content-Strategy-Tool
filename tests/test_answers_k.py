"""ANSWERS K (31 Dec 2026): the fixes from the runs after the Answers J upload (Sessions #62, Acceptance #70 and #71, Collect #137, Brief #79, Provider health #51 and #52,
Pool retest #20, Catalogue sync #201 and #202), the owner's claim rule of 31 Dec 2026, and the three test-only definitions wired to live paths. Every test calls the code and reads its result.
All names in these tests are made up (dummy_profile.1, other_profile_2, other_profile_3)."""
import json
import sys
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from contentintel import brief as BR                                                                 # noqa: E402
from contentintel import debug_scrub as DS                                                           # noqa: E402
from contentintel.ai import provider_health as PH                                                    # noqa: E402

FIX = ROOT / "tests" / "fixtures" / "answers_k"


# ---- K1: every account a saved page shows by name is redacted, not only the logged-in one ----------------------------------------------------------------------------------

def test_k1_a_suggested_account_s_user_name_and_full_name_are_redacted_everywhere_on_the_page():
    page = (FIX / "instagram_suggested.html").read_text(encoding="utf-8")
    counts = {}
    out = DS.scrub_text(page, environ={}, counts=counts)
    for name in ("other_profile_2", "Other Person Two", "other_profile_3", "dummy_profile.1"):
        assert name not in out, name                                                                 # the JSON value, the link, the span and the picture's alt text
    assert counts.get("account_names", 0) >= 8
    assert "public_creator_one" in out and "Overalls video, 12 likes" in out                        # the post the page was reading stays, so the page still diagnoses


def test_k1_only_suggested_accounts_are_taken_from_the_page_data():
    page = (FIX / "instagram_suggested.html").read_text(encoding="utf-8")
    assert set(DS.shown_accounts(page)) == {"other_profile_2", "Other Person Two", "other_profile_3"}          # not the creator of the post, not the viewer (found by the older rule)
    assert DS.shown_accounts('{"user":{"username":"public_creator_one"},"caption":"x"}') == []
    assert DS.shown_accounts('{"user":{"username":"null","full_name":"[ACCOUNT NAME REDACTED]"},"social_context":"Suggested for you"}') == []


def test_k1_the_owner_switch_off_leaves_other_accounts_as_they_are():
    page = (FIX / "instagram_suggested.html").read_text(encoding="utf-8")
    out = DS.scrub_text(page, environ={}, counts={}, settings={**DS.PICTURE_DEFAULTS, "redact_account_names": False})
    assert "other_profile_2" in out and "Other Person Two" in out


# ---- K3: a model an earlier health run found stays on the list while it only rests ------------------------------------------------------------------------------------------

def test_k3_an_earlier_found_model_resting_on_a_429_stays_and_a_dead_one_drops():
    earlier = SimpleNamespace(id="Vision-72B", note=PH.DISCOVERED_NOTE + " 2026-12-29")
    reg = SimpleNamespace(providers={"ovh": SimpleNamespace(models=(earlier,))})
    probes = {("ovh", "Vision-72B"): {"ok": False, "class": "rate_limited", "error": "429 Too Many Requests"}}
    assert PH.found_and_passing(reg, {}, probes) == {"ovh": ["Vision-72B"]}                          # Provider health #51 dropped it here
    probes[("ovh", "Vision-72B")] = {"ok": False, "class": "dead", "error": "404 model not found"}
    assert PH.found_and_passing(reg, {}, probes).get("ovh", []) == []
    assert PH.found_and_passing(reg, {"ovh": ["New-9B"]}, {("ovh", "New-9B"): {"ok": False, "class": "rate_limited"}}) == {"ovh": ["New-9B"]}


# ---- K4: too many requests at once is resting, not out of credit --------------------------------------------------------------------------------------------------------------

def test_k4_a_concurrency_limit_is_rate_limited_and_real_credit_answers_are_still_credits():
    assert PH.classify("[429]: Your organization reached its limit of concurrent requests (credits: 0.00)") == "rate_limited"
    assert PH.classify("too many concurrent requests") == "rate_limited"
    assert PH.classify("402 Payment Required: insufficient credits") == "credits"
    assert PH.classify("404 model not found") == "dead"
    assert PH.state_of({"ok": False, "class": PH.classify("limit of concurrent requests")}) == "paused"


# ---- K5: one pool client for the whole brief, and the pool is up before its time is counted ---------------------------------------------------------------------------------

def test_k5_the_same_model_gets_the_same_client_all_through_one_brief():
    made = []

    def factory(model):
        made.append(model)
        return SimpleNamespace(model=model)
    shared = BR.one_client_per_model(factory)
    a, b, c = shared("m1"), shared("m1"), shared("m2")
    assert a is b and a is not c and made == ["m1", "m2"]
    assert BR.one_client_per_model(shared) is shared                                                 # wrapping twice changes nothing


class _Budget:
    cap = 300

    def take(self):
        return True

    def give_back(self):
        pass


class _SlowStartPool:
    """A routed client whose gateway comes up on the first _router() call (Brief #79: the hook repair's own client started its gateway INSIDE the call, after the pool's time was counted)."""
    def __init__(self):
        self.up, self.allow_claude, self.last_route, self.notes, self.set_when = False, True, "", [], []
        self._stop = None

    @property
    def pool_stop_at(self):
        return self._stop

    @pool_stop_at.setter
    def pool_stop_at(self, value):
        if value is not None:
            self.set_when.append(self.up)                                                            # was the gateway already up when the pool's time started?
        self._stop = value

    def _router(self):
        self.up = True
        return [object()]

    def json_task(self, system, user, max_tokens=None):
        self._router()
        self.last_route = "groq/m"
        return {"hooks": []}


def test_k5_the_pool_is_started_before_its_share_of_the_call_is_counted(monkeypatch):
    monkeypatch.setitem(BR._CLOCK, "deadline", None)
    monkeypatch.setitem(BR._CLOCK, "step", "hook repair")
    monkeypatch.setitem(BR._CLOCK, "repair", True)
    monkeypatch.setitem(BR._CLOCK, "routes", [])
    pool = _SlowStartPool()
    BR.counted_json(pool, _Budget(), "s", "u", 50, per_call=240)
    assert pool.set_when == [True]                                                                   # the pool's clock starts only once its gateway is up
    assert BR._CLOCK["routes"][-1] == ("hook repair", "groq/m") and pool.pool_stop_at is None


def test_k5_the_pool_s_reason_is_kept_in_the_notes_of_a_step_that_fell_back_to_claude():
    client = SimpleNamespace(notes=["old note"])
    client.notes.append("AI Gateway had no answer for brief (no route produced a usable answer); Claude was used")
    assert BR.pool_notes_since(client, 1) == ["AI Gateway had no answer for brief (no route produced a usable answer); Claude was used"]
    assert BR.pool_notes_since(SimpleNamespace(), 0) == []


# ---- K6: the hooks carry the occasion the ask names --------------------------------------------------------------------------------------------------------------------------

def test_k6_the_occasion_comes_from_the_ask_only():
    assert BR.ask_occasion("A New Year comfort push for first-time buyers") == "New Year"
    assert BR.ask_occasion("Father's Day gifts for dads who nap") == "Father's Day"
    assert BR.ask_occasion("new audience video brief") == ""
    assert BR.occasion_note("new audience video brief") == ""


def test_k6_a_concept_whose_hooks_never_name_the_occasion_gets_a_warning_and_one_that_does_does_not():
    brief = {"kind": "video", "concepts": [
        {"name": "Swap", "hook": "Swap sweatpants for overalls", "alt_hook": "Ditch the sweatpants"},
        {"name": "Fresh", "hook": "New year, comfiest outfit yet", "alt_hook": "Comfort first"},
        {"name": "Plan", "hook": "Your fresh start outfit", "alt_hook": ""}]}
    found = BR.occasion_findings(brief, "A New Year comfort push for first-time buyers")
    assert [f["where"] for f in found] == ["concept 1 (Swap)"] and found[0]["severity"] == "warning" and found[0]["rule"] == "ask_occasion"
    assert BR.occasion_findings(brief, "new audience video brief") == []
    assert '"violations": won["violations"] + occasion_findings(won["brief"], ask)' in Path(BR.__file__).read_text(encoding="utf-8")          # each automatic revision is given them
    assert BR.revision_problems({"violations": found})[0].startswith("concept 1 (Swap): the ask is for New Year")


def test_k6_the_writer_prompt_carries_the_occasion_rule_only_when_the_ask_names_one(monkeypatch):
    monkeypatch.setattr(BR, "claim_lines", lambda *a, **k: "")
    monkeypatch.setattr(BR, "_rules_text", lambda r: "")
    brand = SimpleNamespace(name="Brandx", domain="brandx.example")
    assert "every hook and alt_hook must name New Year" in BR.build_prompt(brand, "A New Year comfort push", [], {}, None, 3)
    assert "every hook and alt_hook must name" not in BR.build_prompt(brand, "new audience video brief", [], {}, None, 3)


class _Lib:
    def classify(self, text, platform):
        return {"name": "The Callout"} if "you" in text.lower() else None

    def examples(self):
        return [("instagram", 1, "The Callout", "Hey you, ...")]


def test_k6_a_hook_rewrite_that_drops_the_occasion_is_not_used(monkeypatch):
    brief = {"concepts": [{"name": "A", "hook": "New year comfort starts here", "alt_hook": "", "script": "x"}]}
    monkeypatch.setattr(BR, "counted_json", lambda *a, **k: {"hooks": [{"id": "c1.hook", "hook": "Hey you, comfort starts here"}]})
    monkeypatch.setattr(BR.rules_mod, "check_text", lambda *a, **k: [])
    changed, kept = BR._hook_round(brief, _Lib(), None, None, _Budget(), [("c1.hook", 1, "hook", "New year comfort starts here")], {}, [], ask="A New Year comfort push")
    assert changed == [] and kept == {"c1.hook": "the rewrite dropped the ask's occasion (New Year)"} and brief["concepts"][0]["hook"] == "New year comfort starts here"
    monkeypatch.setattr(BR, "counted_json", lambda *a, **k: {"hooks": [{"id": "c1.hook", "hook": "Hey you, new year comfort starts here"}]})
    changed, kept = BR._hook_round(brief, _Lib(), None, None, _Budget(), [("c1.hook", 1, "hook", "New year comfort starts here")], {}, [], ask="A New Year comfort push")
    assert changed and brief["concepts"][0]["hook"] == "Hey you, new year comfort starts here"


# ---- K7: at most one run's worth of pending references is resumed -----------------------------------------------------------------------------------------------------------

def test_k7_the_resumed_backlog_is_capped_and_the_rest_waits_in_the_pending_list():
    from contentintel import inspiration as INS
    cfg = dict(INS.DEFAULTS, max_judged=3)

    class Client:
        def json_task(self, system, user, n):
            raise RuntimeError("stop")
    mech = {"format": "f", "hook": "h", "why": "w", "fit": 0.9, "mechanism": "m"}
    refs = [{"id": f"r{i}", "source": "web", "title": f"t{i}", "text": "x", "url": f"https://e.example/{i}"} for i in range(8)]
    rec, lines = INS.run(cfg, Client(), [], [], "2026-12-31T00:00:00Z", previous={"pending": [{"ref": r, "mech": mech} for r in refs]})
    assert any("3 reference(s) judged kept on mechanism by an earlier run are resumed" in ln for ln in lines)
    assert any("5 more pending reference(s) wait for the next run(s): at most 3 are resumed a run" in ln for ln in lines)
    carried = {q["ref"]["id"] for q in rec["pending"]}
    assert {f"r{i}" for i in range(3, 8)} <= carried                                                   # nothing is lost
    cfg["resume_per_run"] = 10
    rec, lines = INS.run(cfg, Client(), [], [], "2026-12-31T00:00:00Z", previous={"pending": [{"ref": r, "mech": mech} for r in refs]})
    assert any("8 reference(s) judged kept on mechanism by an earlier run are resumed" in ln for ln in lines) and not any("wait for the next run" in ln for ln in lines)


# ---- K9 and K10: the catalogue line says what it counts, and latest.json's gate is today's --------------------------------------------------------------------------------------

def _store(tmp_path):
    from contentintel.store import Store
    return Store(tmp_path / "data")


def test_k10_a_clean_sync_after_a_warning_refreshes_the_gate_in_latest(swov, tmp_path, monkeypatch):
    from conftest import raw_products
    from contentintel.sync import confirm_baseline, run_sync
    monkeypatch.setenv("CATALOGUE_AUTO_ARCHIVE", "on")
    store = _store(tmp_path)
    raw = raw_products("swoveralls_full_72.json")
    run_sync(swov, store, raw_products=raw, now="2026-10-19T08:00:00Z")
    confirm_baseline("swoveralls", store, 72, "Owner", "2026-10-19T08:00:00Z")
    smaller = raw[8:]
    first = run_sync(swov, store, raw_products=smaller, now="2026-10-20T08:00:00Z")
    assert first.state == "warn" and store.load_latest("swoveralls")["gate"]["status"] == "warn"
    again = run_sync(swov, store, raw_products=smaller, now="2026-10-21T08:00:00Z")
    latest = store.load_latest("swoveralls")
    assert again.gate.status == "pass" and latest["gate"] == {"status": "pass", "reasons": []}       # DeFi still said "fell from 17 to 15" two syncs later
    assert latest["count"] == 64 and latest["gate_checked_at"] == "2026-10-21T08:00:00Z" and "latest (gate refreshed)" in again.wrote
    third = run_sync(swov, store, raw_products=smaller, now="2026-10-22T08:00:00Z")
    assert not any(w.startswith("latest") for w in third.wrote)                                       # nothing new: nothing written


def test_k9_the_catalogue_line_counts_new_products_beside_status_changes(swov, tmp_path):
    from conftest import raw_products
    from contentintel import sync as SY
    store = _store(tmp_path)
    raw = raw_products("swoveralls_full_72.json")
    SY.run_sync(swov, store, raw_products=raw[:70], now="2026-10-19T08:00:00Z")
    SY.confirm_baseline("swoveralls", store, 70, "Owner", "2026-10-19T08:00:00Z")
    res = SY.run_sync(swov, store, raw_products=raw, now="2026-10-20T08:00:00Z")
    out = SY.record_catalogue_status(store, "swoveralls", res, {}, "2026-10-20T08:00:00Z")
    assert "0 changed this sync (archive status: dormant, missing or restored); 2 new to the catalogue this sync" in out[0]


# ---- the owner's claim rule (31 Dec 2026): flag rating, price and social proof; never block a true store fact ------------------------------------------------------------------

PRODUCTS = {"overalls-navy": {"title": "Brandx - Navy", "product_type": "Overalls", "body_text": "Six pockets, adjustable straps. Rated 4.8 out of 5.", "tags": [],
                              "variants": [{"options": [{"name": "Color", "value": "Navy"}], "price": 79.0}]}}


class _UnverifiedReg:
    def __init__(self, sentences):
        self.sentences = sentences

    def gate(self, text):
        return {"findings": [{"result": "NEEDS_REVIEW", "sentence": s, "claim": "cl-9", "why": "the ledger says unverified"} for s in self.sentences if s in text]}


def test_claim_rule_an_unverified_line_the_store_shows_is_kept_and_one_it_does_not_is_held():
    brief = {"key_message": "Brandx have 6 pockets. Brandx have 9 zips.", "concepts": []}
    notes = BR.hold_unverified_claims(brief, _UnverifiedReg(["Brandx have 6 pockets.", "Brandx have 9 zips."]), products=PRODUCTS, brand_words=["Brandx"])
    assert "6 pockets" in brief["key_message"] and "9 zips" not in brief["key_message"]
    assert [h["sentence"] for h in brief["held_claims"]] == ["Brandx have 9 zips."]
    assert any("never block a true store fact" in n for n in notes)


def test_claim_rule_rating_price_and_social_proof_lines_are_listed_and_nothing_is_removed():
    brief = {"key_message": "Comfy all day.", "concepts": [{"name": "A", "hook": "Rated 4.8 out of 5 by real people", "script": "Now $79. Thousands of happy customers.", "cta": "Shop now"}],
             "dos": ["Say it is a bestseller"]}
    before = json.dumps(brief, sort_keys=True)
    notes = BR.review_flags(brief, PRODUCTS, ["Brandx"])
    flags = brief.pop("review_flags")
    assert json.dumps(brief, sort_keys=True) == before                                                 # nothing taken out
    kinds = {f["sentence"]: f["kinds"] for f in flags}
    assert kinds["Rated 4.8 out of 5 by real people"] == ["rating"] and kinds["Now $79."] == ["price"]
    assert kinds["Thousands of happy customers."] == ["social proof"] and kinds["Say it is a bestseller"] == ["social proof"]
    assert next(f for f in flags if f["sentence"] == "Now $79.")["store_shows_it"] is True
    assert notes[0].startswith("for your review: 4 rating, price or social-proof line(s)")
    assert BR.review_flags({"concepts": [{"name": "B", "hook": "Comfy all day"}]}) == ["for your review: no rating, price or social-proof line in the creator text"]


# ---- wiring: the three test-only definitions now run on live paths ---------------------------------------------------------------------------------------------------------

def test_wired_the_stored_session_guard_refuses_a_user_name_in_the_address():
    from contentintel import session_live as L
    assert L._host_ok("instagram", "https://evil.test\\@www.instagram.com/x") is False             # a browser sends this to evil.test
    assert L._host_ok("x", "https://user:pw@x.com/home") is False
    assert L._host_ok("instagram", "ftp://www.instagram.com/") is False
    assert L._host_ok("x", "www.x.com/home") is True and L._host_ok("x", "https://X.com./home") is True
    assert L._host_ok("instagram", "https://www.instagram.com/brand/") is True


def test_wired_the_ai_smoke_command_calls_run_smoke_through_the_module(tmp_path, monkeypatch, capsys):
    from contentintel.ai import commands as AC, smoke as SM, gateway as GW
    called = []
    monkeypatch.setattr(SM, "run_smoke", lambda *a, **k: called.append(a) or ([("a chat call is routed to the expected provider", True, "")], {}))
    monkeypatch.setattr(GW, "load_lock", lambda: {})
    monkeypatch.setattr(GW, "baseline_from_inventory", lambda: [])
    monkeypatch.setattr(AC, "load_all", lambda args: (SimpleNamespace(), None))
    (tmp_path / "server" / "dist").mkdir(parents=True)
    (tmp_path / "server" / "dist" / "index.js").write_text("", encoding="utf-8")
    args = SimpleNamespace(action="smoke", gateway_dir=str(tmp_path), workdir=str(tmp_path / "w"))
    rc = AC.run_ai(args, None, None, "2026-12-31T00:00:00Z")
    out = capsys.readouterr().out
    assert rc == 0 and called and "1 passed, 0 failed" in out


def test_wired_a_medical_disclosure_in_the_story_bank_never_reaches_a_prompt(tmp_path):
    from contentintel import foundation as FD, scout as SC
    folder = tmp_path / "brands" / "brandx"
    folder.mkdir(parents=True)
    (folder / "story_bank_material.md").write_text('- Cy: "I was diagnosed with fibromyalgia and seams hurt."\n- Ed: "Great for lounging."\n', encoding="utf-8")
    report = []
    _brand, story = FD.brand_material(tmp_path / "brands", "brandx", report=report)
    assert "Great for lounging" in story and "fibromyalgia" not in story
    assert report == ["story bank: 2 line(s) read, 1 held back (medical disclosure guard)"]
    evidence = SC.brand_evidence("brandx", tmp_path / "data", tmp_path / "brands", "2026-12-31T00:00:00Z", {"name": "Brandx"})
    assert "Great for lounging" in str(evidence) and "fibromyalgia" not in str(evidence)


def test_wired_the_audit_no_longer_lists_the_three():
    from contentintel import wiring_audit as WA
    entries = WA._function_entries()
    assert not {"canon.is_medical_disclosure", "safety.host_matches", "ai.smoke.run_smoke"} & set(entries)
    dead = {f"{m}.{n}" if not isinstance(n, str) or "." not in n else n for m, n in [(x[0], x[1]) for x in WA.dead_functions()]} if callable(getattr(WA, "dead_functions", None)) else set()
    assert not any(d.endswith(("is_medical_disclosure", "host_matches", "run_smoke")) for d in dead)


# ---- ANSWERS K FINAL (31 Dec 2026): the 25 definitions nothing live called are deleted (Harish approved deleting the ones the check confirmed) -----------

REMOVED_31_DEC = (("sync", "SyncResult.generation_allowed"), ("sessions", "Session.playwright_cookies"), ("sessions", "Session.cookie_header"), ("sessions", "Session.netscape_text"),
                  ("sessions", "Session.write_private"), ("sessions", "refresh_session"), ("brands", "load_all"), ("ideabank", "fetch_media"), ("apify_budget", "reset_live_pool"),
                  ("reviews", "clean"), ("reviews", "reader_for"), ("collectors", "extract_items"), ("brief", "relevant_open_questions"), ("services", "unregister_purpose"),
                  ("services", "unregister_service"), ("story_refresh", "compare"), ("route_ladder", "reset_provenance"), ("gate", "GateResult.can_generate"),
                  ("apify_gateway", "reset_live"), ("safety", "private_temp_dir"), ("mediacheck", "MediaCheck.ok"), ("observatory.discovery", "rows_for_sheet"),
                  ("observatory.report", "repair_discovery"), ("observatory.config", "unregister_purpose"), ("observatory.polite", "PoliteClient.delay_for"))
HOLDS_31_DEC = {"contract.validate_envelope", "motion_style.distance", "gate.GateResult.codes", "safety.load_json_file", "agent_reach_catalog.action_rows", "health.HealthLedger.scoring_ready",
                "store.Store.read_research_runs", "store.Store.read_acceptance", "observatory.corpus.evidence_for_video", "ai.omniroute.OmniRouteSidecar.add_custom_node", "ai.data_class.highest"}


def test_the_25_confirmed_definitions_are_gone_and_only_the_holds_stay_on_the_allow_list():
    import importlib
    from contentintel import wiring_audit as WA
    assert len(REMOVED_31_DEC) == 25
    for mod, qual in REMOVED_31_DEC:
        obj = importlib.import_module(f"contentintel.{mod}")
        for part in qual.split("."):
            obj = getattr(obj, part, None)
        assert obj is None, f"{mod}.{qual}"
    assert set(WA._function_entries()) == HOLDS_31_DEC                                     # safety.UnsafeFile, the 12th hold, is covered by the decision on load_json_file
    dead = {f"{d[0]}.{d[1]}" for d in WA.dead_functions()}
    assert dead == HOLDS_31_DEC | {"safety.UnsafeFile"} and WA.allow_list_problems(WA.dead_functions()) == []


def test_the_helpers_moved_into_the_tests_still_clear_what_they_cleared():
    import conftest as T
    from contentintel import apify_budget as AB, apify_gateway as GW, route_ladder as RL, services as SV
    from contentintel.observatory import config as OC
    AB._LIVE_POOL.update({"keys": 5, "usd": 9.0})
    AB._FALLBACK["x"] = "fallback used"
    T.reset_live_pool()
    assert AB._LIVE_POOL == {"keys": None, "usd": None} and not AB._FALLBACK
    GW._LIVE.update({"done": True, "keys": 3})
    T.reset_live()
    assert GW._LIVE == {"done": False, "left_usd": None, "keys": 0, "ended": 0, "used0": 0}
    RL.PROV["k"] = "actor"
    T.reset_provenance()
    assert RL.PROV == {}
    SV.register_purpose("temp_k_final")
    SV.register_service("temp_k_final_service")
    assert "temp_k_final" in OC.PURPOSES and any(c["key"].startswith("services.temp_k_final_service.") for c in SV.CONTROLS)
    T.unregister_service("temp_k_final_service")
    T.unregister_purpose("temp_k_final")
    assert "temp_k_final" not in OC.PURPOSES and not any("temp_k_final" in c["key"] for c in SV.CONTROLS) and "temp_k_final_service" not in OC.SERVICE_REGISTRY


# ---- K14: a lane stops taking items at its share of the surfaced set while another lane has items (DudeRobe, 31 Dec 2026: creator posts 19 of 30) ----

def _k14_bank(posts, others):
    from test_followup53 import _item
    words = ["amber", "birch", "cedar", "dune", "ember", "fjord", "glade", "harbor", "island", "jungle", "kelp", "lagoon", "meadow", "nectar", "orchid", "prairie", "quarry", "reef",
             "savanna", "tundra", "upland", "valley", "willow", "xylem", "yarrow", "zephyr", "acorn", "bramble", "canyon", "delta", "estuary", "fern", "grove", "heath", "inlet", "juniper"]
    items = [_item(n, f"creator{n}", f"{words[n]} {words[-1 - n]} post", score=95 - n * 0.5, lane_platform="tiktok") for n in range(posts)]
    items += [_item(100 + n, f"brand{n}", f"{words[n]} {words[(n + 7) % len(words)]} ad", score=70 - n * 0.5, lane_platform="meta_ads") for n in range(others)]
    return {"next": 999, "items": {i["id"]: i for i in items}}


def test_k14_a_lane_stops_at_its_share_while_another_lane_has_items_and_the_warning_goes():
    from contentintel import quality as Q
    from test_followup53 import NOW, _cfg
    bank = _k14_bank(posts=30, others=12)
    lines, warns = Q.run(bank, "b", "Brand", "2026-12-17T00:00:00Z", NOW, _cfg(surface_n=30, explore_share=0, wildcard_share=0, max_per_creator=3, duplicate_similarity=1.1, diversity_lambda=1.0))   # pure score order: every post outranks every ad
    surfaced = [i for i in bank["items"].values() if i.get("surface_rank")]
    posts = sum(1 for i in surfaced if i["lane"] == "creator post")
    assert len(surfaced) == 30 and posts == 18 and not [w for w in warns if "one lane dominates" in w], (posts, warns)          # 60% of 30; the stronger posts would have taken all 30
    assert all(i["state"] == "kept" for i in bank["items"].values())                                                              # ranking only: nothing is removed


def test_k14_when_only_one_lane_has_items_the_set_is_still_filled_and_the_warning_still_prints():
    from contentintel import quality as Q
    from test_followup53 import NOW, _cfg
    bank = _k14_bank(posts=30, others=4)
    _, warns = Q.run(bank, "b", "Brand", "2026-12-17T00:00:00Z", NOW, _cfg(surface_n=30, explore_share=0, wildcard_share=0, duplicate_similarity=1.1, diversity_lambda=1.0))
    surfaced = [i for i in bank["items"].values() if i.get("surface_rank")]
    assert len(surfaced) == 30 and sum(1 for i in surfaced if i["lane"] == "competitor ad") == 4                                  # every other-lane item is in, the rest are posts
    assert [w for w in warns if "one lane dominates" in w and "26 of 30" in w]
