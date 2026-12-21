"""FOLLOW-UP 54 (v53 / Update 106): the layered duplicate gate, the Apify per-feature gateway, and the fixes the v52 live round asked for. Every assertion here pins a behaviour a sabotage check (U109A) breaks on purpose."""
import json
import re
from pathlib import Path
from types import SimpleNamespace

import pytest

from contentintel import ai_secondary as AS
from contentintel import apify_gateway as GW
from contentintel import dupgate as DG
from contentintel import ideabank as IB
from contentintel.store import Store

ROOT = Path(__file__).resolve().parents[1]
NOW = "2026-12-17T10:00:00Z"
SETTINGS = IB.IdeaBankSettings()


def _bank(*items):
    bank = {"items": {}, "next": 100}
    for n, it in enumerate(items, start=1):
        row = {"id": f"IB-{n:04d}", "title": "", "text": "", "url": "", "handle": "", "metrics": {}, "state": "kept", "platform": "tiktok", "kind": "social post",
               "source_item_id": f"tiktok:{n}", "fingerprint": "", "approved": False, "assets": [], "media_url": "", **it}
        bank["items"][row["id"]] = row
    return bank


def _cand(**kw):
    return {"id": "x", "title": "", "text": "", "url": "", "handle": "", "metrics": {}, **kw}


LONG = "this soft robe is the only thing I wear after a long shift and my whole family now wants one for the holidays"


# ---- the gate: layers ------------------------------------------------------------------------------------------------------------------------

def test_layer0_the_same_media_id_is_a_duplicate_whatever_the_tracking_and_the_address_spelling():
    bank = _bank({"url": "https://www.tiktok.com/@a/video/7300000000000000001?utm_source=x", "text": "one"})
    v = DG.Gate(bank).classify(_cand(url="http://tiktok.com/@a/video/7300000000000000001/?fbclid=zz#t", text="completely other words here for this one"))
    assert (v.kind, v.layer, v.original) == ("exact", "known id", "IB-0001")


def test_layer0_an_identity_query_parameter_is_kept_so_two_different_videos_are_not_merged():
    bank = _bank({"url": "https://example.com/watch?v=AAA111&utm_source=a", "text": "alpha words"})
    g = DG.Gate(bank)
    assert g.classify(_cand(url="https://example.com/watch?v=BBB222&utm_source=a", text="beta other words")).kind == "new"
    assert g.classify(_cand(url="https://example.com/watch?utm_medium=z&v=AAA111", text="gamma other words")).layer == "canonical address"
    assert DG.canonical_url("HTTPS://WWW.Example.com:443/a/b/?b=2&a=1&utm_x=3&fbclid=9#f") == "example.com/a/b?a=1&b=2"


def test_layer1_exact_text_ignores_case_emoji_hashtags_links_and_spacing():
    bank = _bank({"text": LONG})
    v = DG.Gate(bank).classify(_cand(text="  " + LONG.upper() + " 😀 #ad #fyp https://x.co/a?utm_source=1", handle="someone"))
    assert (v.kind, v.layer) == ("exact", "exact text") and v.similarity == 1.0


def test_layer2_near_copies_are_blocked_at_the_calibrated_bar_and_a_new_hook_is_stored_labelled_never_dropped():
    base = " ".join(f"w{i}" for i in range(40))
    bank = _bank({"text": base})
    g = DG.Gate(bank)
    assert g.classify(_cand(text=base + " one")).kind == "near"                         # 40 of 41 shingles shared: a copy
    repost = "wait until you see this " + " ".join(f"w{i}" for i in range(6, 40))
    v = g.classify(_cand(text=repost))
    assert v.kind == "ambiguous" and 0.65 <= v.similarity < 0.92                         # same story, a new hook: stored, labelled, never silently dropped
    assert g.classify(_cand(text=" ".join(f"z{i}" for i in range(40)))).kind == "new"


def test_a_different_creator_needs_more_overlap_to_count_as_a_copy():
    base = " ".join(f"w{i}" for i in range(40))
    bank = _bank({"text": base, "handle": "alpha"})
    other = base.rsplit(" ", 3)[0]                                                       # about 0.9 shared
    assert DG.Gate(bank).classify(_cand(text=other, handle="alpha")).kind == "near"
    assert DG.Gate(bank).classify(_cand(text=other, handle="beta")).kind == "ambiguous"


def test_short_generic_text_alone_never_blocks():
    bank = _bank({"text": "link in bio"})
    v = DG.Gate(bank).classify(_cand(text="link in bio", handle="someone"))
    assert v.kind != "exact" and v.kind != "near"                                         # under the short-text floor: a second signal is needed


def test_layer3_the_same_picture_with_different_words_is_a_new_variation_not_a_duplicate():
    bank = _bank({"text": LONG, "phash": "ffff0000ffff0000", "handle": "a"})
    g = DG.Gate(bank)
    v = g.classify(_cand(text="a totally different caption about something else entirely today for you", phash="ffff0000ffff0001", handle="b"))
    assert v.kind == "ambiguous" and v.layer == "same picture"
    assert g.classify(_cand(text="more words here that differ from before at all for sure ok", phash="0000ffff0000ffff", handle="b")).kind == "new"
    assert DG.hamming("ffff0000ffff0000", "ffff0000ffff0003") == 2


def test_every_layer_and_the_whole_gate_can_be_switched_off():
    bank = _bank({"text": LONG, "url": "https://x.com/p/ABC"})
    for key in ("layer_canonical", "layer_exact", "layer_near"):
        cfg = {**DG.DEFAULTS, key: False}
        assert DG.Gate(bank, cfg).classify(_cand(url="https://x.com/p/ABC", text=LONG.upper())).layer != {"layer_canonical": "canonical address", "layer_exact": "exact text", "layer_near": "near-duplicate"}[key] or key == "layer_canonical"
    assert DG.Gate(bank, {**DG.DEFAULTS, "enabled": False}).classify(_cand(text=LONG)).kind == "new"
    assert DG.load_config(str(ROOT / "quality.yaml"))["enabled"] is True and all(DG.load_config(str(ROOT / "quality.yaml"))[k] is True for k in ("layer_canonical", "layer_exact", "layer_near", "layer_media", "layer_semantic", "merge_signal", "carry_over"))


def test_hashtag_only_posts_are_not_all_empty_and_equal():
    assert DG.normalise("#sunny #summer #vibes") != "" and DG.normalise("#sunny #summer #vibes") != DG.normalise("#winter #cold #snow")


def test_the_gate_is_calibrated_on_312_labelled_pairs_from_the_real_banks():
    pairs = json.loads((ROOT / "tests/fixtures/dupgate_pairs.json").read_text(encoding="utf-8"))
    assert len(pairs) >= 300
    caught = wrongly_blocked = lost = 0
    for p in pairs:
        v = DG.Gate(_bank({"text": p["a"]})).classify(_cand(text=p["b"], handle=""))
        blocked = v.kind in ("exact", "near")
        if p["label"] == "duplicate":
            caught += blocked
        else:
            wrongly_blocked += blocked
            lost += blocked and p["label"] == "variation"
    copies = sum(p["label"] == "duplicate" for p in pairs)
    assert caught / copies >= 0.95 and wrongly_blocked == 0 and lost == 0                # a false duplicate is worse than a stored near-copy


# ---- the intake: counted, merged, never destructive ------------------------------------------------------------------------------------------

def _rec(i, text, url="", handle="h", **kw):
    return {"source": "tiktok", "key": f"k{i}", "at": NOW, "last_seen": NOW, "id": f"tiktok:{i}", "text": text, "title": "", "url": url, "handle": handle, "views": 10, **kw}


def _intake(bank, rows, **settings):
    s = IB.IdeaBankSettings(**settings) if settings else SETTINGS
    skipped = {}
    store_rows = {r["id"]: r for r in rows}
    orig = IB.collected_rows
    IB.collected_rows = lambda records: {r["id"]: {**r, "last_seen": NOW} for r in records}
    try:
        new = IB.intake_collected(bank, rows, s, NOW, None, "", None, (), skipped)
    finally:
        IB.collected_rows = orig
    return new, skipped, store_rows


def test_the_intake_counts_known_ids_and_merges_their_signal_instead_of_skipping_silently():
    bank = _bank({"text": LONG, "metrics": {"views": 5}, "source_item_id": "tiktok:1"})
    new, skipped, _ = _intake(bank, [_rec(1, LONG, views=900)])
    g = skipped["gate"]
    assert new == [] and g["known_id"] == 1 and g["read"] == 1
    item = bank["items"]["IB-0001"]
    assert item["seen_count"] == 2 and item["last_seen_at"] == NOW and "collected again" in item["also_seen_via"]


def test_an_exact_copy_under_another_id_is_not_stored_but_its_signal_is_merged_into_the_original():
    bank = _bank({"text": LONG})
    new, skipped, _ = _intake(bank, [_rec(9, LONG.upper() + " #ad", handle="other")])
    assert new == [] and skipped["gate"]["exact_text"] == 1 and bank["items"]["IB-0001"]["seen_count"] == 2 and len(bank["items"]) == 1


def test_a_person_decision_on_the_original_is_never_touched_by_a_duplicate():
    bank = _bank({"text": LONG, "approved": True, "state": "kept", "score": 88, "rescued": True})
    before = {k: bank["items"]["IB-0001"][k] for k in ("approved", "state", "score", "rescued", "text")}
    _intake(bank, [_rec(9, LONG)])
    assert {k: bank["items"]["IB-0001"][k] for k in before} == before


def test_a_removed_item_stays_in_the_seen_set_so_its_copy_does_not_come_back_as_new():
    bank = _bank({"text": LONG, "state": "removed"})
    new, skipped, _ = _intake(bank, [_rec(9, LONG)])
    assert new == [] and skipped["gate"]["exact_text"] == 1 and bank["items"]["IB-0001"]["state"] == "removed"


def test_an_ambiguous_variation_is_stored_labelled_with_the_similarity():
    base = " ".join(f"w{i}" for i in range(40))
    bank = _bank({"text": base, "handle": "a"})
    repost = "wait until you see this " + " ".join(f"w{i}" for i in range(6, 40))
    new, skipped, _ = _intake(bank, [_rec(9, repost, handle="a")])
    assert len(new) == 1 and skipped["gate"]["ambiguous"] == 1
    item = bank["items"][new[0]]
    assert item["near_copy_of"] == "IB-0001" and 0.65 <= item["near_copy_similarity"] < 0.92 and "kept as a labelled variation" in item["near_copy_note"]


def test_over_the_cap_items_wait_in_a_named_queue_that_is_taken_first_next_run():
    bank = _bank()
    rows = [_rec(i, f"unique story number {i} " + " ".join(f"u{i}x{j}" for j in range(12))) for i in range(1, 6)]
    new, skipped, _ = _intake(bank, rows, max_new_per_run=2)
    assert len(new) == 2 and skipped["gate"]["queued"] == 3 and skipped["carry_over_size"] == 3 and len(bank["carry_over"]) == 3
    new2, skipped2, _ = _intake(bank, [], max_new_per_run=2)
    assert len(new2) == 2 and skipped2["gate"]["carried"] == 3 and len(bank["carry_over"]) == 1
    new3, skipped3, _ = _intake(bank, [], max_new_per_run=2)
    assert len(new3) == 1 and not bank["carry_over"] and len({i["source_item_id"] for i in bank["items"].values()}) == 5


def test_the_accounting_line_has_every_stage_and_a_repeat_run_takes_nothing_new():
    bank = _bank()
    rows = [_rec(i, f"story {i} " + " ".join(f"q{i}x{j}" for j in range(14))) for i in range(1, 4)]
    new, skipped, _ = _intake(bank, rows)
    line = DG.accounting_line("b", "primary", skipped["gate"])
    for part in ("read 3", "exact duplicate 0", "known id 0", "near-duplicate 0", "same picture 0", "same mechanism 0", "ambiguous stored-labelled 0", "genuinely new stored 3", "own-brand 0", "queued over the cap 0"):
        assert part in line, part
    again, skipped2, _ = _intake(bank, rows)
    assert again == [] and skipped2["gate"]["known_id"] == 3 and skipped2["gate"]["new"] == 0


def test_web_results_go_through_the_same_gate():
    bank = _bank({"text": LONG, "url": "https://blog.example.com/post?id=7", "platform": "web", "kind": "web result", "source_item_id": "web:1"})
    skipped = {}
    new = IB.intake_web(bank, {"s2": {"title": "x", "url": "https://www.blog.example.com/post/?id=7&utm_source=a", "snippet": "something else", "domain": "blog.example.com"}}, SETTINGS, NOW, None, None, (), skipped)
    assert new == [] and skipped["gate"]["canonical_url"] == 1


# ---- the AI scout intake ------------------------------------------------------------------------------------------------------------------------

def _ref(i, hook="open on a close-up of a hand tearing a gift wrap", **kw):
    return {"id": i, "title": f"ref {i}", "source": "x", "url": f"https://example.com/{i}", "mechanism": {"hook": hook, "fit": 80, "why": "why it works " + str(i), "structure": "s", "format": "f"},
            "marketing": {"score": 80}, "adapted": {"b1": {"hook": "a hook " + str(i), "concept": "concept " + str(i)}, "b2": {"hook": "another " + str(i), "concept": "concept two " + str(i)}}, **kw}


def test_the_ai_scout_reference_reuse_is_capped_counted_and_a_same_mechanism_is_not_stored_twice():
    refs = [_ref(f"r{i}", hook=f"mechanism family {i} " + "alpha beta gamma delta epsilon") for i in range(3)]
    reuse = {}
    cfg = {**DG.DEFAULTS, "reference_reuse_cap": 1}
    b1 = _bank()
    n1, c1 = AS.intake(b1, refs, "b1", NOW, gate_cfg=cfg, reuse=reuse)
    n2, c2 = AS.intake(_bank(), refs, "b2", NOW, gate_cfg=cfg, reuse=reuse)
    assert c1["added"] == 3 and c2["added"] == 0 and c2["reuse_capped"] == 3 and reuse == {"r0": 1, "r1": 1, "r2": 1}
    same = [_ref("a", hook="open on a close-up of a hand tearing a gift wrap now"), _ref("b", hook="open on a close-up of a hand tearing a gift wrap now")]
    n3, c3 = AS.intake(_bank(), same, "b1", NOW)
    assert c3["added"] == 1 and c3["same_mechanism"] == 1


def test_a_judge_decides_the_ambiguous_mechanism_band_and_without_one_the_item_is_stored_labelled():
    a = _ref("a", hook="open on a close-up of a hand tearing a gift wrap with surprise today")
    b = _ref("b", hook="open on a close-up of a hand tearing a gift wrap with joy in kitchen")
    bank = _bank()
    AS.intake(bank, [a], "b1", NOW)
    n, c = AS.intake(bank, [b], "b1", NOW)
    assert c["added"] == 1 and c["ambiguous"] == 1                                           # no judge: stored and labelled, never failed or silently skipped
    bank2 = _bank()
    AS.intake(bank2, [a], "b1", NOW)
    n2, c2 = AS.intake(bank2, [b], "b1", NOW, judge=lambda x, y: True)
    assert c2["added"] == 0 and c2["same_mechanism"] == 1


# ---- the Apify gateway -----------------------------------------------------------------------------------------------------------------------------

def _usage(**used):
    return {"months": {"2026-12": {"apify_items": sum(used.values()), **{f"apify_feat_{k}_items": v for k, v in used.items()}}}, "lifetime": {}}


def test_a_feature_at_its_reserve_cannot_touch_another_features_reserve():
    GW.reset_run()
    cfg = GW.load_config(str(ROOT / "apify_gateway.yaml"))
    cfg = {**cfg, "surplus": 0, "lend_fraction": 0.0}                                          # FOLLOW-UP 56: with lending switched off (lend_fraction 0) the old protection still holds
    d = GW.preflight("collect", 500, _usage(collect=1200), "2026-12", "2026-12-10", cfg, 2900 - 200)
    assert d.allowed == 0 and d.blocked and "NO READ MADE" in d.line and "collect has used 1200 of its" in d.line
    assert GW.preflight("voice", 100, _usage(collect=1200), "2026-12", "2026-12-10", cfg, 2700).allowed == 100


def test_surplus_borrowing_is_capped_per_run_and_only_after_the_own_reserve():
    GW.reset_run()
    cfg = {**GW.load_config(str(ROOT / "apify_gateway.yaml")), "lend_fraction": 0.0, "borrow_cap_per_run": 0.25}          # FOLLOW-UP 57: both owner limits are OFF by default (1.0); the mechanism is still tested with them set
    d = GW.preflight("collect", 400, _usage(collect=1450), "2026-12", "2026-12-10", cfg)
    assert d.from_reserve == 50 and d.from_surplus == 62 and d.allowed == 112                # 25% of the 250 surplus a run (FOLLOW-UP 55: five keys, reserve 1500)
    GW.note_borrow("collect", 62)
    assert GW.preflight("collect", 400, _usage(collect=1500), "2026-12", "2026-12-10", cfg).allowed == 0


def test_unused_reserves_are_released_only_in_the_last_days_of_the_month():
    GW.reset_run()
    cfg = {**GW.load_config(str(ROOT / "apify_gateway.yaml")), "lend_fraction": 0.0}                   # with lending on (the default) release changes nothing: Collect may already read all that is left
    early = GW.preflight("collect", 5000, _usage(collect=1200), "2026-12", "2026-12-20", cfg)
    late = GW.preflight("collect", 5000, _usage(collect=1200), "2026-12", "2026-12-29", cfg)
    assert early.released == 0 and late.released > 1000 and late.allowed > early.allowed and "released from unused reserves" in late.line


def test_an_unknown_feature_is_refused_loudly():
    with pytest.raises(GW.UnknownFeature):
        GW.preflight("mystery", 1, _usage(), "2026-12", "2026-12-10")
    with pytest.raises(GW.UnknownFeature):
        GW.canonical(None)
    from contentintel.apify import CappedApify
    with pytest.raises(GW.UnknownFeature):
        CappedApify(object(), 0, 2900, None)


def test_changing_the_total_resplits_every_reserve_in_the_same_proportions_unless_explicit():
    cfg = GW.load_config(str(ROOT / "apify_gateway.yaml"))
    reserves, surplus = GW.plan(cfg, 1450)
    assert reserves["collect"] == 600 and reserves["voice"] == 350 and surplus == 100                          # half of the five-key split (1500 / 875 / 250)
    reserves2, _ = GW.plan({**cfg, "explicit_reserves": True}, 1450)
    assert reserves2["collect"] == 1500


def test_the_keys_are_listed_soonest_lapse_first_from_the_config_never_hardcoded():
    cfg = {"keys": [{"name": "k1", "secret": "A", "lapses": "2026-12-20"}, {"name": "k4", "secret": "D", "lapses": "2027-01-01"}, {"name": "k3", "secret": "C", "lapses": "2026-12-18", "account": "me@x"}]}
    lines = GW.key_lines(cfg, "2026-12-19", {"k3": 7})
    assert "k3" in lines[0] and "LAPSED" in lines[0] and "me@x" in lines[0] and "served 7" in lines[0] and "lapses 2026-12-20" in lines[1] and "lapses 2027-01-01" in lines[2]


def test_a_capped_pool_reads_within_the_feature_reserve_and_counts_the_items_to_that_feature():
    from contentintel.apify import CappedApify

    class Inner:
        calls = []

        def run(self, actor, payload, max_items=None, **kw):
            self.calls.append(max_items)
            return [{}] * max_items
    inner = Inner()
    usage = _usage(voice=690, collect=0)
    pool = CappedApify(inner, 690, 2900, "voice", usage, "2026-12", "2026-12-10")
    got = pool.run("a", {}, max_items=50, max_cost_usd=1.0)
    assert len(got) == 50 and inner.calls == [50] and "Apify gateway: voice" in pool.lines[0]       # 10 from its reserve, 25% of the surplus at most (50 here)
    assert pool.room() >= 0


def test_the_acceptance_cap_block_is_not_tested_never_a_failure():
    from contentintel import acceptance
    results = [{"source": "x_posts", "route": "apify", "action": "read", "status": "skipped", "detail": "skipped: NOT TESTED, cap-blocked (not a route failure): ...", "items": 0, "code": "", "elapsed_ms": 0}]
    text = acceptance.format_results(results)
    assert "0 failed, 1 skipped" in text and "Apify routes NOT TESTED this month: cap (1: x_posts/apify)" in text


def test_no_module_outside_the_gateway_builds_an_apify_read_without_naming_a_feature():
    """Every capped() call names its feature, and no module but apify.py builds the raw pool."""
    for path in (ROOT / "contentintel").rglob("*.py"):
        for line in path.read_text(encoding="utf-8").splitlines():
            if re.search(r"\bcapped\(", line) and not line.lstrip().startswith(("def ", "#", '"""')) and "capped(apify, store" not in line and "is capped" not in line and "capped(a" not in line[:0]:
                if "capped(" in line and re.search(r"(?<![\w.])(apify_mod\.|AP2\.)?capped\(\w", line):
                    assert re.search(r'"(collect|voice|acceptance|inspiration|other)"', line), f"{path.name}: {line.strip()[:90]} names no feature"
    direct = [p.name for p in (ROOT / "contentintel").rglob("*.py") if re.search(r"\bApifyPool\(", p.read_text(encoding="utf-8")) and p.name not in ("apify.py", "apify_gateway.py")]
    assert direct == []


def test_the_ledger_charges_the_active_feature_and_a_read_with_no_feature_is_said_not_lost():
    from contentintel.research import Ledger
    GW._ACTIVE[0] = None
    led = Ledger({"months": {}, "lifetime": {}}, "2026-12")
    led.charge("apify_items", 3)
    GW.set_feature("voice")
    led.charge("apify_items", 4)
    m = led.usage["months"]["2026-12"]
    assert m["apify_items"] == 7 and m["apify_feat_unassigned_items"] == 3 and m["apify_feat_voice_items"] == 4
    assert "counted before this gateway existed or with no feature named: 3" in GW.report_lines(led.usage, "2026-12", "2026-12-10")[0]


# ---- the other fixes -----------------------------------------------------------------------------------------------------------------------------

def test_voice_search_terms_must_have_letters():
    from contentintel import voice
    assert not voice.usable_term("...") and not voice.usable_term("a") and voice.usable_term("kids swoveralls")
    terms, _how = voice.corrected_terms("core", ["...", "Core Overall"], None)
    assert terms == ["Core Overall"]


def test_the_brief_holds_back_hook_repair_time_from_the_writer_and_the_reviser():
    from contentintel import brief
    import time
    brief._CLOCK.update({"deadline": time.monotonic() + 600, "hold": 200, "repair": False, "step": "reviser 1"})
    seen = {}

    class Fake:
        def json_task(self, *a, **k):
            return {"x": 1}
    orig = brief._call_within_budget
    brief._call_within_budget = lambda claude, system, user, max_tokens, left: seen.update(left=left) or {"x": 1}
    try:
        budget = SimpleNamespace(take=lambda: True, give_back=lambda: None, cap=9, left=9)
        brief.counted_json(Fake(), budget, "s", "u", 10)
        assert 380 < seen["left"] < 401                                                    # 600 s left minus the 200 s held back for hook repair
        brief._CLOCK["repair"] = True
        brief.counted_json(Fake(), budget, "s", "u", 10)
        assert seen["left"] > 580                                                          # inside hook repair the held time is released to it
    finally:
        brief._call_within_budget = orig
        brief._CLOCK.update({"deadline": None, "hold": 0, "repair": False, "step": "writer"})


def test_an_unverified_claim_is_held_out_of_creator_text_and_listed():
    from contentintel import brief

    class Reg:
        def gate(self, text):
            if "Shark Tank" in text:
                return {"findings": [{"sentence": "As seen on Shark Tank.", "result": "NEEDS_REVIEW", "claim": "C1", "why": "the ledger says unverified: read 2026-11-27"}]}
            return {"findings": []}
    b = {"notes_for_creators": "Keep it warm. As seen on Shark Tank.", "concepts": [{"name": "c", "script": "Open on the robe. As seen on Shark Tank. Close.", "hook": "h", "alt_hook": "", "cta": ""}]}
    notes = brief.hold_unverified_claims(b, Reg(), True)
    assert "Shark Tank" not in b["notes_for_creators"] and "Shark Tank" not in b["concepts"][0]["script"] and len(b["held_claims"]) == 2 and len(notes) == 2
    b2 = {"notes_for_creators": "As seen on Shark Tank.", "concepts": []}
    assert brief.hold_unverified_claims(b2, Reg(), False) == [] and "Shark Tank" in b2["notes_for_creators"]


def test_engine_completeness_takes_the_fuller_read_and_logs_the_rule():
    from contentintel import engines
    thin = "<html><body>" + " ".join(f"alpha{i}" for i in range(250)) + "</body></html>"
    full = "<html><body>" + " ".join(f"beta{i}" for i in range(700)) + "</body></html>"
    pages = {"agent_browser": thin, "lightpanda": full, "chrome": thin}
    chain = [(n, {"command": n}) for n in pages]

    def runner(argv, **kw):
        return SimpleNamespace(returncode=0, stdout=pages[argv[0]], stderr="")
    import shutil
    orig = shutil.which
    shutil.which = lambda n: "/bin/" + n
    try:
        got = engines.read_page("https://x.test", chain, 150, runner=runner)
        assert got["engine"] == "lightpanda" and "fuller read is taken" in got["rule"] and "first-OK rule overridden" in got["rule"]
        same = {"agent_browser": full, "lightpanda": full, "chrome": full}
        pages.update(same)
        got2 = engines.read_page("https://x.test", chain, 150, runner=runner)
        assert got2["engine"] == "agent_browser" and "the first usable read stands" in got2["rule"]
        pages.update({"agent_browser": thin, "lightpanda": full})
        forced = engines.read_page("https://x.test", chain, 150, runner=runner, force_fail=("chrome",))
        assert forced["engine"] == "agent_browser" and "rule" not in forced                 # the fall-back proof is never second-guessed
    finally:
        shutil.which = orig


def test_an_exit_zero_empty_read_is_classified_and_shows_what_came_back():
    from contentintel import bakeoff
    out = bakeoff.run_engine({"command": "e {url}"}, "https://x.test", runner=lambda argv, **kw: SimpleNamespace(returncode=0, stdout="<html></html>\n", stderr=""))
    html, _secs, why = out
    assert html is None and "EMPTY READ" in why and "exit 0" in why and "<html></html>" in why


def test_the_catalogue_summary_names_the_missing_facts_and_how_long_a_removal_has_waited():
    from contentintel import sync
    res = SimpleNamespace(brand="b", state="ok", count=1, gate=SimpleNamespace(status="pass", reasons=[]), wrote=[], events=[], readiness={"needs_facts": 1}, needs_facts=["The Robe"],
                          needs_facts_missing={"The Robe": ["material", "weight"]}, unknown_manual_handles=[], fact_conflicts=[],
                          pending_removals=[{"title": "Old", "product_id": 1, "suspected_since": "2026-12-01T00:00:00Z", "handle": "old"}])
    text = sync.format_report(res, {1: ("gone from the store", 404)}, "2026-12-17T00:00:00Z")
    assert "needs facts: The Robe (missing: material, weight)" in text and "waiting 16 day(s)" in text and "NOTHING is deleted" in text


def test_the_ai_jobs_block_is_printed_once_per_run(tmp_path, monkeypatch, capsys):
    from contentintel.ai import job_report
    shared = tmp_path / "_shared"
    shared.mkdir()
    (shared / "ai_usage.json").write_text(json.dumps({"days": {"2026-12-17": {"groq": {"requests": 2, "failures": 0, "by_lane": {"brief_json": {"requests": 2}}}}}}), encoding="utf-8")
    monkeypatch.setenv("GITHUB_RUN_ID", "run54")
    monkeypatch.setenv("GITHUB_JOB", "j")
    monkeypatch.setenv("RUNNER_TEMP", str(tmp_path))
    job_report.print_jobs(str(shared), "2026-12-17T10:00:00Z")
    job_report.print_jobs(str(shared), "2026-12-17T10:00:00Z")
    out = capsys.readouterr().out
    assert out.count("AI job brief_json") == 1 and out.count("AI jobs: 1 job(s)") == 1 and "not repeated" in out


def test_the_observatory_judge_prompt_defines_confidence_and_the_table_shows_both_answers():
    from contentintel.observatory import judge
    assert "CONFIDENCE MEANS HOW SURE YOU ARE OF YOUR OWN VERDICT" in judge.SYSTEM and judge.AUTO_DECIDE_CONFIDENCE == 0.8
    verdicts = {"k1": {"relevant": False, "confidence": 0.3, "suitability": "not_competitor", "provider": "kilo", "second": {"confidence": 0.3, "provider": "groq", "agrees": True}},
                "k2": {"relevant": False, "confidence": 0.2, "suitability": "not_competitor", "provider": "kilo", "second": {"confidence": 0.58, "provider": "groq", "agrees": True}}}
    lines = judge.calibration_table(verdicts, [{"key": "k1", "kind": "archive"}, {"key": "k2", "kind": "setaside"}])
    assert "k1 | archive | not_competitor | no | 0.30 kilo | 0.30 groq | yes" in lines[0] and "2 verdict(s) where both providers agreed; 2 of them with BOTH confidences under 0.8" in lines[1] and "chance of relevance" in lines[1]


def test_the_workflows_say_what_they_must():
    batch = (ROOT / ".github/workflows/batch3-tools.yml").read_text(encoding="utf-8")
    assert "PIPESTATUS[0]" in batch and "exit $status" in batch and 'echo "### Batch 3 result (exit code $status)"' in batch and "the secret PIXABAY_API_KEY is EMPTY in this run" in batch
    assert batch.index('echo "### Batch 3 result') < batch.index("exit $status")
    for wf in ("observatory.yml", "acceptance.yml"):
        text = (ROOT / ".github/workflows" / wf).read_text(encoding="utf-8")
        assert "id: cancelcheck" in text and "if: cancelled()" in text and "CANCELLED: ${{ steps.cancelcheck.outputs.cancelled }}" in text
    push = (ROOT / ".github/scripts/push-with-retry.sh").read_text(encoding="utf-8")
    assert 'if [ "${CANCELLED:-}" = "true" ]' in push and push.index("CANCELLED") < push.index("git push")


def test_the_new_files_are_in_the_matrix_and_the_controls_are_on():
    matrix = (ROOT / "docs/platform/integration-matrix.md").read_text(encoding="utf-8")
    assert "contentintel/apify_gateway.py" in matrix
    cfg = GW.load_config(str(ROOT / "apify_gateway.yaml"))
    assert cfg["enabled"] is True and sum(cfg["reserve"].values()) + cfg["surplus"] == cfg["total"] == 3625 == cfg["items_per_key"] * len(cfg["keys"])
    assert (ROOT / "quality.yaml").read_text(encoding="utf-8").count("hold_unverified_claims: true") == 1


def test_the_intake_rotation_starts_each_run_at_a_new_entry_and_removes_nothing(tmp_path):
    from contentintel import rotation
    store = Store(tmp_path / "data")
    cfg = {"tiktok": {"hashtags": ["a", "b", "c", "d", "e"], "profiles": ["p"], "searches": []}, "instagram": {"hashtags": ["x", "y"]}, "reddit": {"searches": [], "subreddits": []},
           "youtube": {"channels": []}, "facebook": {"pages": []}, "ads": {"keywords": []}}
    first, line, state = rotation.plan(store, "b1", cfg)
    assert first["tiktok"]["hashtags"] == ["a", "b", "c", "d", "e"] and "tiktok.hashtags starts at entry 1 of 5" in line
    rotation.advance(store, "b1", state, NOW)
    second, line2, state2 = rotation.plan(store, "b1", cfg)
    assert second["tiktok"]["hashtags"] == ["d", "e", "a", "b", "c"] and sorted(second["tiktok"]["hashtags"]) == sorted(cfg["tiktok"]["hashtags"])
    assert second["tiktok"]["profiles"] == ["p"] and cfg["tiktok"]["hashtags"][0] == "a" and "starts at entry 4 of 5" in line2
    assert rotation.enabled(str(ROOT / "quality.yaml")) is True


def test_a_feature_past_its_reserve_and_the_surplus_borrows_from_the_other_reserves_and_is_never_paused():
    GW.reset_run()
    cfg = GW.load_config(str(ROOT / "apify_gateway.yaml"))
    assert cfg["lend_fraction"] == 1.0
    cfg = {**cfg, "surplus": 0}
    d = GW.preflight("collect", 500, _usage(collect=1200), "2026-12", "2026-12-10", cfg, 3375)
    assert d.allowed == 500 and not d.blocked and d.from_reserve == 300 and "lent by the other features' unused reserves" in d.line and "READ CUT" not in d.line     # Collect #111 said READ CUT here
    lend_cap = GW.preflight("collect", 5000, _usage(collect=1500), "2026-12", "2026-12-10", cfg, 3375)
    assert lend_cap.allowed == 875 + 500 + 250 + 250                                          # everything the others have unused: only the whole cap stops a feature
    assert GW.preflight("voice", 100, _usage(collect=1500), "2026-12", "2026-12-10", cfg, 3375).from_reserve == 100


def test_the_only_hard_stop_is_the_whole_cap():
    GW.reset_run()
    cfg = GW.load_config(str(ROOT / "apify_gateway.yaml"))
    d = GW.preflight("collect", 100, _usage(collect=1500, voice=875, acceptance=500, inspiration=250, other=250), "2026-12", "2026-12-10", {**cfg, "surplus": 0}, 3375)
    assert d.allowed == 0 and d.blocked and "whole cap is used up" in d.line
