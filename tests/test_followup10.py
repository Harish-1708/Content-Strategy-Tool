"""Update 73 v8 (follow-up 10): a store's product count goes up and down, so the catalogue gate accepts a real change by itself; the review readers are chosen by what the page names; and the other fixes of the v7 round."""
import json

import pytest

from contentintel.gate import ACCEPTABLE_DROP_CODES, STABLE_SYNCS_TO_ACCEPT, check_completeness
from contentintel.store import Store
from contentintel.sync import confirm_baseline, run_sync

from conftest import raw_products

CFG = {"fail_drop": 0.30, "warn_change": 0.10, "warn_growth": 0.50, "min_abs_change": 3, "baseline_floor": 0.70, "sitemap_fail_missing": 0.20, "sitemap_warn_missing": 0.05}
SOUND = {"source": "live", "terminal_empty_page": True, "duplicate_ids": [], "loop_detected": False, "max_pages_hit": False}
FEED = [f"p{n}" for n in range(18)]
GONE = ["best-seat-in-the-house-tee", "just-chillin-tee", "usa-duderobe"]


def gate(count=18, meta=SOUND, feed=FEED, sitemap=FEED, **kw):
    return check_completeness(count, meta, cfg=CFG, reference_count=31, baseline_count=31, feed_handles=feed, sitemap_handles=sitemap, removed_handles=GONE, **kw)


def test_a_fall_in_the_product_count_is_accepted_by_itself_when_the_fetch_is_sound_and_the_stores_sitemap_agrees():
    g = gate()
    assert g.status == "warn" and g.can_generate and g.accepted_drop
    assert [r["code"] for r in g.reasons if r["level"] == "warn"] == ["drop_accepted", "below_baseline_accepted"] and not g.codes("fail")
    text = g.reasons[0]["message"]
    assert "Product count fell from 31 to 18 (42% drop). Accepted automatically: the fetch reached its end and the store's own sitemap lists the same products as the feed, so this is a real change in the store, not a partial fetch." in text
    assert "Removed since the last good catalogue: best-seat-in-the-house-tee, just-chillin-tee, usa-duderobe." in text and ACCEPTABLE_DROP_CODES == ("drop_vs_last_run", "below_baseline_floor")


def test_with_no_sitemap_the_same_count_on_two_syncs_in_a_row_is_accepted_and_one_is_not():
    assert gate(sitemap=None, stable_syncs=STABLE_SYNCS_TO_ACCEPT).accepted_drop and gate(sitemap=None, stable_syncs=STABLE_SYNCS_TO_ACCEPT).status == "warn"
    one = gate(sitemap=None, stable_syncs=1)
    assert one.status == "fail" and not one.accepted_drop and one.codes("fail") == ["drop_vs_last_run", "below_baseline_floor"]
    assert gate(sitemap=[], stable_syncs=5).status == "fail"                                                                                       # an empty sitemap says nothing: not evidence


@pytest.mark.parametrize("meta,feed,sitemap,why", [
    ({**SOUND, "terminal_empty_page": None}, FEED, FEED, "no empty final page proved the end"),
    ({**SOUND, "terminal_empty_page": False}, FEED, FEED, "the end was not reached"),
    ({**SOUND, "loop_detected": True}, FEED, FEED, "paging looped"),
    ({**SOUND, "max_pages_hit": True}, FEED, FEED, "the page limit was hit"),
    ({**SOUND, "duplicate_ids": ["x"]}, FEED, FEED, "the same product came back twice"),
    (SOUND, FEED, FEED + [f"extra{n}" for n in range(6)], "the sitemap lists products the feed lacks"),
])
def test_a_fall_is_still_refused_when_anything_about_the_fetch_is_unsound_or_the_sitemap_disagrees(meta, feed, sitemap, why):
    g = gate(meta=meta, feed=feed, sitemap=sitemap)
    assert g.status == "fail" and not g.can_generate and not g.accepted_drop, why
    assert "drop_vs_last_run" in g.codes("fail")


def test_an_empty_or_unreadable_catalogue_is_never_accepted_as_a_drop():
    assert gate(count=0, feed=[], sitemap=FEED).status == "fail" and "empty_catalogue" in gate(count=0, feed=[], sitemap=FEED).codes("fail")
    bad = check_completeness(18, SOUND, cfg=CFG, reference_count=31, baseline_count=31, feed_handles=FEED, sitemap_handles=FEED, problems=[{"product_id": "7", "why": "x"}])
    assert bad.status == "fail" and "malformed_products" in bad.codes("fail") and not bad.accepted_drop
    ordinary = check_completeness(30, SOUND, cfg=CFG, reference_count=31, baseline_count=31, feed_handles=FEED, sitemap_handles=FEED)
    assert ordinary.status == "pass" and not ordinary.accepted_drop                                                                                # a small change needs no acceptance


def sync_world(tmp_path, swov, keep):
    store = Store(tmp_path / "data")
    run_sync(swov, store, raw_products=raw_products("swoveralls_full_72.json"), now="2026-10-19T08:00:00Z")
    confirm_baseline(swov.slug, store, 72, "Harish", "2026-10-19T08:00:00Z")
    raw = raw_products("swoveralls_full_72.json")
    return store, raw[:keep], [p["handle"] for p in raw[:keep]]


def test_a_real_fall_in_a_live_sync_is_accepted_the_catalogue_follows_and_the_baseline_moves_to_the_new_count(swov, tmp_path):
    store, kept, handles = sync_world(tmp_path, swov, 40)                                                                                         # 72 -> 40 products (a 44% drop)
    blocked = run_sync(swov, store, raw_products=kept, now="2026-10-20T08:00:00Z")
    assert blocked.state == "blocked" and store.load_latest("swoveralls")["count"] == 72                                                           # a file with no proof of its end: still refused
    result = run_sync(swov, store, raw_products=kept, fetch_meta=SOUND, sitemap_handles=handles, now="2026-10-21T08:00:00Z")
    assert result.state == "warn" and result.generation_allowed and "baseline" in result.wrote and result.gate.accepted_drop
    assert store.load_latest("swoveralls")["count"] == 40
    base = store.load_baseline("swoveralls")
    assert base["count"] == 40 and base["previous_count"] == 72 and base["confirmed_by"].startswith("automatic") and base["confirmed_at"] == "2026-10-21T08:00:00Z"
    again = run_sync(swov, store, raw_products=kept, fetch_meta=SOUND, sitemap_handles=handles, now="2026-10-21T14:00:00Z")
    assert again.state == "ok" and not again.gate.accepted_drop and "baseline" not in again.wrote                                                  # the next sync is an ordinary pass: nobody had to confirm anything


def test_a_live_sync_whose_sitemap_lists_more_products_than_it_fetched_is_still_blocked(swov, tmp_path):
    store, kept, handles = sync_world(tmp_path, swov, 40)
    all_handles = [p["handle"] for p in raw_products("swoveralls_full_72.json")]
    result = run_sync(swov, store, raw_products=kept, fetch_meta=SOUND, sitemap_handles=all_handles, now="2026-10-21T08:00:00Z")
    assert result.state == "blocked" and store.load_latest("swoveralls")["count"] == 72 and store.load_baseline("swoveralls")["count"] == 72
    assert "sitemap_mismatch" in result.gate.codes("fail")


# ---- review readers are chosen by what the page names, tried in turn, with no page limit --------------------------------------------------------------------------------------------------------------

from contentintel import reviews as R
from contentintel import reviews_cli
from test_reviews import NOW as RNOW, Args, collect_args, make_reviews, store_with_products

SHOP = '<script>Shopify.shop = "s.myshopify.com"; ShopifyAnalytics.meta = {"page":{},"product":{"id":4455667788,"gid":"g"}};</script>'
OKENDO = '<script src="https://cdn.okendo.io/x.js"></script><script>window.okeCfg = {"subscriberId":"11111111-2222-3333-4444-555555555555"};</script><div data-oke-widget data-oke-reviews-product-id="shopify-4455667788"></div>'
YOTPO = '<script src="//staticw2.yotpo.com/AbCdEfGhIjKlMnOpQrStUvWxYz0123456789/widget.js"></script><div class="yotpo-widget-instance" data-yotpo-product-id="4455667788"></div>'
JUDGE = '<div class="jdgm-widget jdgm-review-widget" data-id="4455667788"></div>'


def test_a_judge_me_reader_is_offered_only_when_the_page_names_judge_me_and_the_readers_come_in_the_order_the_page_names_the_apps():
    only_okendo = SHOP + OKENDO
    readers, apps = R.readers_for(only_okendo, "h", "u", 10)
    assert apps == ["Okendo"] and [r["app"] for r in readers] == ["Okendo"]                                                                            # a Shopify page always carries its own product number: that alone no longer makes a Judge.me reader
    both, names = R.readers_for(SHOP + OKENDO + YOTPO + JUDGE, "h", "u", 10)
    assert names == ["Judge.me", "Okendo", "Yotpo"] and [r["app"] for r in both] == ["Judge.me", "Okendo", "Yotpo", "Yotpo (new widget)"]
    assert R.readers_for(SHOP + "<div class='stamped-main-widget'></div>", "h", "u", 10) == ([], ["Stamped"]) and R.readers_for("<html></html>", "h", "u", 10) == ([], [])
    okendo_from_page_number = R.readers_for(SHOP.replace('"gid":"g"', '"gid":"g"') + '<script src="https://cdn.okendo.io/x.js"></script><script>var c = {"subscriberId":"11111111-2222-3333-4444-555555555555"};</script>', "h", "u", 10)[0]
    assert okendo_from_page_number[0]["product"] == "shopify-4455667788" and "/products/shopify-4455667788/reviews" in okendo_from_page_number[0]["first"]            # the product comes from the page's own number when the widget does not name it


class Shops:
    """Product pages that name several review apps, and each app's public address: Judge.me refuses, Okendo answers (or not), Yotpo answers."""

    def __init__(self, products, judge=404, okendo="reviews", yotpo="reviews"):
        self.products, self.judge, self.okendo, self.yotpo, self.asked = products, judge, okendo, yotpo, []

    def get(self, url):
        self.asked.append(url)
        if url.startswith("https://judge.me/"):
            return self.judge, ""
        if url.startswith("https://api.okendo.io/"):
            if self.okendo != "reviews":
                return 200, json.dumps({"reviews": []})
            handle = self.handle_of(url, "shopify-")
            rows = self.products[handle]
            return 200, json.dumps({"reviews": [{"reviewId": r["n"], "title": "", "body": r["body"], "rating": 5, "dateCreated": r["date"] + "T00:00:00Z", "reviewer": {"displayName": r["who"]}} for r in rows]})
        if url.startswith("https://api-cdn.yotpo.com/"):
            page = int(url.rsplit("page=", 1)[1])
            rows = self.products[self.handle_of(url, "products/")][(page - 1) * 10: page * 10]
            return 200, json.dumps({"response": {"reviews": [{"id": r["n"], "title": "", "content": r["body"], "score": 5, "created_at": r["date"], "user": {"display_name": r["who"]}} for r in rows]}})
        handle = url.rsplit("/products/", 1)[1]
        return (200, self.page(handle)) if handle in self.products else (404, "")

    def handle_of(self, url, marker):
        return next(h for h in self.products if self.ids[h] in url)

    ids = {}

    def page(self, handle):
        return "<html>" + SHOP.replace("4455667788", self.ids[handle]) + OKENDO.replace("4455667788", self.ids[handle]) + YOTPO.replace("4455667788", self.ids[handle]) + JUDGE.replace("4455667788", self.ids[handle]) + "</html>"


def shops(handles, **kw):
    products = {h: make_reviews(h.replace("-", ""), 12) for h in handles}
    s = Shops(products, **kw)
    s.ids = {h: str(4455667788 + 11 * n) for n, h in enumerate(handles)}
    return s


def test_when_judge_me_refuses_and_okendo_holds_the_reviews_okendo_is_used_and_judge_me_is_given_up_on_after_three_refusals(tmp_path, capsys):
    server = shops([f"p{n}" for n in range(5)])
    store = store_with_products(tmp_path, [f"p{n}" for n in range(5)])
    assert reviews_cli.run_reviews(collect_args(), store, RNOW, get=server.get, sleep=lambda s: None) == 0
    out = capsys.readouterr().out
    data = R.load(store, "duderobe")
    assert data["count"] == 60 and all(e["complete"] and e["app"] == "Okendo" for e in data["collect"].values())                                        # every product read through Okendo although Judge.me came first
    assert "app(s) that gave the reviews: Okendo" in out and "review app(s) named by the product pages: Judge.me 5, Okendo 5, Yotpo 5" in out
    assert "Judge.me's page address refused 3 products in a row without answering one, so it is not asked again in this run" in out
    assert len([u for u in server.asked if u.startswith("https://judge.me/")]) == 3                                                                    # tried on three products, then left alone


def test_an_app_whose_first_page_holds_no_reviews_is_passed_over_for_the_next_app_the_page_names(tmp_path, capsys):
    server = shops(["a", "b"], okendo="empty")
    store = store_with_products(tmp_path, ["a", "b"])
    reviews_cli.run_reviews(collect_args(), store, RNOW, get=server.get, sleep=lambda s: None)
    out = capsys.readouterr().out
    data = R.load(store, "duderobe")
    assert data["count"] == 24 and data["collect"]["a"]["app"] == "Yotpo" and "app(s) that gave the reviews: Yotpo" in out
    nothing = shops(["c"], okendo="empty", yotpo="empty")
    nothing.yotpo = "empty"
    store2 = store_with_products(tmp_path / "two", ["c"])
    original = nothing.get
    nothing.get = lambda url: (200, json.dumps({"response": {"reviews": []}})) if url.startswith("https://api-cdn.yotpo.com/") else original(url)
    reviews_cli.run_reviews(collect_args(), store2, RNOW, get=nothing.get, sleep=lambda s: None)
    capsys.readouterr()
    entry = R.load(store2, "duderobe")["collect"]["c"]
    assert entry["complete"] is False and entry["note"].startswith("Judge.me's page address answered 404 on page 1; Okendo: its first page holds no reviews for this product; Yotpo: its first page holds no reviews for this product")


def test_there_is_no_page_limit_a_product_is_read_until_the_data_ends(tmp_path, capsys):
    assert not hasattr(reviews_cli, "MAX_PAGES") and "MAX_PAGES" not in open("contentintel/reviews_cli.py", encoding="utf-8").read()
    server = shops(["big"], okendo="empty")
    server.products["big"] = make_reviews("big", 6500)                                                                                                  # 650 pages of 10: more than the old limit of 600
    store = store_with_products(tmp_path, ["big"])
    reviews_cli.run_reviews(collect_args(time_budget=10_000), store, RNOW, get=server.get, sleep=lambda s: None)
    capsys.readouterr()
    entry = R.load(store, "duderobe")["collect"]["big"]
    assert entry["complete"] is True and entry["pages"] == 650 and R.load(store, "duderobe")["count"] == 6500 and entry["app"] == "Yotpo"


def test_a_manual_reviews_run_rereads_every_product_and_the_scheduled_run_keeps_the_28_day_rule():
    import yaml
    from pathlib import Path
    wf = yaml.safe_load(Path(".github/workflows/reviews.yml").read_text(encoding="utf-8"))
    force = wf[True]["workflow_dispatch"]["inputs"]["force"]
    assert force["default"] is True and "A run you start by hand re-reads everything" in force["description"] and "the scheduled Sunday run keeps the 28 day rule" in force["description"]
    run = next(s for s in wf["jobs"]["reviews"]["steps"] if s.get("name") == "Run it")
    assert run["env"]["FORCE"] == "${{ inputs.force }}" and wf[True]["schedule"] == [{"cron": "30 6 * * 0"}]                                           # a scheduled run has no inputs: FORCE is empty there, so the 28 day rule applies
    assert '[ "$FORCE" = "true" ]' in run["run"] and Args is not None


# ---- sabotage: batches, a result per slice, and a key-less check that needs no gateway -------------------------------------------------------------------------------------------------------------

import os
import subprocess
import sys
import textwrap


def plan_script():
    import yaml
    from pathlib import Path
    wf = yaml.safe_load(Path(".github/workflows/tests.yml").read_text(encoding="utf-8"))
    step = next(s for s in wf["jobs"]["sabotage-plan"]["steps"] if s.get("id") == "plan")
    return wf, textwrap.dedent(step["run"])


def run_plan(tmp_path, chunks):
    _wf, script = plan_script()
    out = tmp_path / f"out-{abs(hash(chunks))}.txt"
    done = subprocess.run(["bash", "-e", "-c", script], capture_output=True, text=True, env={**os.environ, "CHUNKS": chunks, "GITHUB_OUTPUT": str(out)})
    return done, (out.read_text(encoding="utf-8").strip() if out.exists() else "")


def test_the_sabotage_run_can_be_started_for_a_batch_of_slices_and_blank_means_all_twelve(tmp_path):
    wf, _ = plan_script()
    inputs = wf[True]["workflow_dispatch"]["inputs"]
    assert inputs["chunks"]["type"] == "string" and inputs["chunks"]["default"] == "" and "1/12,2/12,3/12,4/12" in inputs["chunks"]["description"]
    assert wf["jobs"]["sabotage-updated"]["needs"] == "sabotage-plan" and wf["jobs"]["sabotage-updated"]["strategy"]["matrix"]["chunk"] == "${{ fromJSON(needs.sabotage-plan.outputs.chunks) }}"
    assert wf["jobs"]["sabotage-plan"]["outputs"]["chunks"] == "${{ steps.plan.outputs.chunks }}" and wf["jobs"]["sabotage-updated"]["timeout-minutes"] == 330
    done, out = run_plan(tmp_path, "")
    assert done.returncode == 0 and json.loads(out.split("=", 1)[1]) == [f"{n}/12" for n in range(1, 13)]
    done, out = run_plan(tmp_path, "1/12,2/12,3/12,4/12")
    assert done.returncode == 0 and json.loads(out.split("=", 1)[1]) == ["1/12", "2/12", "3/12", "4/12"]
    done, out = run_plan(tmp_path, " 12/12 , 3/12,3/12 ,  10/12 ")
    assert json.loads(out.split("=", 1)[1]) == ["3/12", "10/12", "12/12"]                                                                                 # spaces and repeats are tidied, the order is the slices' own
    for bad in ("13/12", "0/12", "1/6", "one", "1/12,x/12"):
        done, out = run_plan(tmp_path, bad)
        assert done.returncode == 1 and "::error::not a slice of the 12" in done.stdout and out == "", bad


def test_each_sabotage_slice_writes_its_caught_count_and_every_check_it_missed_into_the_run_summary(tmp_path, monkeypatch):
    import importlib.util
    sys.path.insert(0, "tests/sabotage")
    spec = importlib.util.spec_from_file_location("sabotage_runner2", "tests/sabotage/run_observatory_sabotage.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    results = [("d", "BAD", "t", "the text to break was found 0 times"), ("a", "CAUGHT", "", "x"), ("b", "SURVIVED", "t", "the tests no longer catch it"), ("c", "CAUGHT", "", "y")]       # finishing order is not name order
    bad = [r for r in results if r[1] != "CAUGHT"]
    text = mod.summary_text(results, bad, "1/12")
    assert text == "### Sabotage slice 1/12: 2 of 4 caught\n- **SURVIVED** `b`: the tests no longer catch it\n- **BAD** `d`: the text to break was found 0 times\n"
    assert mod.summary_text(results[:1], [], "") == "### Sabotage run: 1 of 1 caught (all)\n"
    target = tmp_path / "summary.md"
    monkeypatch.setenv("GITHUB_STEP_SUMMARY", str(target))
    monkeypatch.setenv("SABOTAGE_CHUNK", "2/12")
    mod.write_summary(results, bad)
    mod.write_summary(results[:1], [])
    assert target.read_text(encoding="utf-8").startswith("### Sabotage slice 2/12: 2 of 4 caught") and target.read_text(encoding="utf-8").endswith("### Sabotage slice 2/12: 1 of 1 caught (all)\n")
    monkeypatch.delenv("GITHUB_STEP_SUMMARY")
    mod.write_summary(results, bad)                                                                                                                      # no summary file: nothing is written, nothing fails


def test_the_keyless_check_result_is_passed_on_exactly_as_the_check_gave_it_without_needing_the_gateway(monkeypatch):
    from contentintel.ai import smoke
    monkeypatch.setattr(smoke, "keyless_check", lambda rows, registry: (False, "forced"))
    assert smoke.keyless_result([], None) == ("a key-less provider has the gateway's stored no-key row", False, "forced") and smoke.KEYLESS_CHECK == "a key-less provider has the gateway's stored no-key row"
    monkeypatch.setattr(smoke, "keyless_check", lambda rows, registry: (True, "1 key-less model(s) have their stored row"))
    assert smoke.keyless_result([], None) == (smoke.KEYLESS_CHECK, True, "1 key-less model(s) have their stored row")
    assert "check(*keyless_result(rows, registry))" in open("contentintel/ai/smoke.py", encoding="utf-8").read()


# ---- Reddit through Apify and YouTube: what a failure says --------------------------------------------------------------------------------------------------------------------------------------

from contentintel import apify as AP
from contentintel import voice as V
from contentintel.providers import ProviderError
from test_followup9 import BrokenReddit
from test_apify_budget import lane


def test_a_failed_reddit_ask_still_prints_a_quality_line_with_what_was_asked_read_and_spent():
    lv = lane(BrokenReddit())
    _items, notes = lv.run("overalls", reddit_backup=True)
    line = next(n for n in notes if n.startswith("apify reddit quality for 'overalls': "))
    assert line == "apify reddit quality for 'overalls': asked for 25, 0 read, 0 usable, $0.00 spent (ceiling $0.25 a call, 2 calls made, none charged); 0 post(s)"
    assert sum(1 for n in notes if n.startswith("apify reddit quality for")) == 1                                                                         # one line for the ask, failure or not


def failing_run_http(message, log):
    seen = []

    def http(method, url, *, params=None, json_body=None, headers=None, timeout=None):
        seen.append((method, url))
        if method == "POST":
            return 201, {"data": {"id": "RUN1234567890", "status": "RUNNING"}}, None
        if url.endswith("/log"):
            return (200, log, None) if log is not None else (500, "", None)
        return 200, {"data": {"id": "RUN1234567890", "status": "FAILED", "statusMessage": message}}, None
    return http, seen


def test_a_failed_apify_run_says_what_the_actor_said_and_the_last_error_in_its_log():
    http, seen = failing_run_http("Reddit blocked the request", "2026-12-01 10:00:00 INFO Starting\n2026-12-01 10:00:02 ERROR Request blocked - status code 403\n2026-12-01 10:00:03 INFO Done\n")
    with pytest.raises(ProviderError) as e:
        AP.Apify("tok", http=http, sleep=lambda s: None).run("trudax/reddit-scraper-lite", {"searches": ["x"]}, max_items=5, max_cost_usd=0.25, mode="async")
    assert str(e.value) == "Apify: the actor run RUN1234567890 ended FAILED: the actor said: Reddit blocked the request (last error in its log: ERROR Request blocked - status code 403)"
    assert any(u.endswith("/actor-runs/RUN1234567890/log") for _m, u in seen)
    http2, _ = failing_run_http("", None)
    with pytest.raises(ProviderError) as e2:
        AP.Apify("tok", http=http2, sleep=lambda s: None).run("a/b", {}, max_items=1, max_cost_usd=0.1, mode="async")
    assert str(e2.value) == "Apify: the actor run RUN1234567890 ended FAILED (it gave no reason)"
    http3, _ = failing_run_http("", "line one\nline two\n")
    with pytest.raises(ProviderError) as e3:
        AP.Apify("tok", http=http3, sleep=lambda s: None).run("a/b", {}, max_items=1, max_cost_usd=0.1, mode="async")
    assert str(e3.value) == "Apify: the actor run RUN1234567890 ended FAILED (last error in its log: line two)"


def test_youtubes_status_word_agrees_with_its_explanation():
    bot = "youtube: ERROR: Sign in to confirm you're not a bot"
    assert V.relabel_youtube({"youtube": "rate-limited", "reddit": "ok"}, bot) == {"youtube": "bot-check", "reddit": "ok"} and "bot-check" in V.FAILED
    assert V.relabel_youtube({"youtube": "rate-limited"}, "youtube returned HTTP 429") == {"youtube": "rate-limited"}                                   # a real rate limit keeps its word
    assert V.relabel_youtube({"youtube": "ok"}, bot) == {"youtube": "ok"} and V.relabel_youtube({"reddit": "rate-limited"}, bot) == {"reddit": "rate-limited"}


# ---- Acceptance: the second capture really reaches the collectors, both captures are named, and nothing is cut mid-sentence ----------------------------------------------------------------------------

import pytest as _pytest
import yaml as _yaml
from pathlib import Path as _Path
from contentintel import collectors as C
from contentintel import read_gate as RG
from contentintel.browser import LoginWall


@_pytest.mark.parametrize("name", ["acceptance", "collect", "request", "research-tools"])
def test_every_step_that_hands_the_collectors_their_cookies_also_hands_them_the_stored_session_capture(name):
    wf = _yaml.safe_load(_Path(f".github/workflows/{name}.yml").read_text(encoding="utf-8"))
    seen = 0
    for job in wf["jobs"].values():
        for step in job.get("steps", []):
            env = step.get("env") or {}
            for platform in ("INSTAGRAM", "TIKTOK"):
                if f"{platform}_COOKIES" in env:
                    seen += 1
                    assert env.get(f"{platform}_SESSION_B64") == f"${{{{ secrets.{platform}_SESSION_B64 }}}}", f"{name}: {step.get('name')} lacks {platform}_SESSION_B64"          # without it the fallback to the other capture could never happen
    assert seen >= 2


def test_a_long_outcome_detail_is_cut_at_the_end_of_a_clause_and_the_whole_reuse_message_is_saved_by_acceptance():
    assert RG._tidy("short text", 50) == "short text" and RG._tidy("  spaced   out  ", 50) == "spaced out"
    long = "login ok; 3 items (3 from the site's data, 0 only from page links) - stealth: 1 page(s) read as tiktok; not logged in as anything else; and a final clause that should not appear in full here"
    cut = RG._tidy(long, 120)
    assert cut == "login ok; 3 items (3 from the site's data, 0 only from page links) - stealth: 1 page(s) read as tiktok ..." and not cut.endswith("not ")
    assert RG._tidy("x" * 500, 100).endswith("...") and len(RG._tidy("word " * 100, 60)) <= 64
    log = {}
    RG.record(log, "tiktok", "2026-12-01T18:19:00Z", by="acceptance", state=RG.OK, pages=1, detail=long * 2)
    row = RG.reuse_row("tiktok", "reuse", log["outcomes"]["tiktok"], {"min_hours_between_runs": 12}, "2026-12-01T18:43:00Z")
    assert row["detail"].startswith("proven by acceptance's read at 18:19 UTC (0.4 h ago): login ok;") and row["detail"].endswith("not read again (inside the 12 hour gap)") and 300 < len(row["detail"]) < 700
    assert "_clause_cut(scrub(message, 5000), 700)" in _Path("contentintel/acceptance.py").read_text(encoding="utf-8")                                                            # it used to keep only 300 characters


class OneCaptureBrowser:
    identity = {"allow_login": False}

    def open(self, url): pass
    def wait(self, s): pass
    def screenshot(self, n): pass
    def click(self, s): return False


def test_a_login_wall_with_only_one_capture_available_says_so_and_with_two_says_both_were_tried(monkeypatch):
    cfg = _yaml.safe_load(_Path("browser.yaml").read_text(encoding="utf-8"))["sites"]["instagram"]
    monkeypatch.setattr(C, "session_state", lambda b, c: "login_wall")
    monkeypatch.setattr(C, "check_warning", lambda *a, **k: None)
    with _pytest.raises(LoginWall) as e:
        C.ensure_session(OneCaptureBrowser(), "instagram", cfg, {"cookies": "[]", "cookies_from": "INSTAGRAM_COOKIES"})
    assert "Only one capture was tried (INSTAGRAM_COOKIES): no second capture was set in this step, so there was nothing to fall back to." in str(e.value)
    with _pytest.raises(LoginWall) as e2:
        C.ensure_session(OneCaptureBrowser(), "gemini", {**cfg, "secrets": {"cookies": "GEMINI_COOKIES"}}, {"cookies": "[]"})
    assert "Only one capture was tried" not in str(e2.value)                                                                                              # only Instagram and TikTok have two captures


# ---- footage: finding a brand's own accounts on pages that write their links differently ---------------------------------------------------------------------------------------------------------------

from types import SimpleNamespace
from contentintel import footage_fetch as FF
from test_footage import UploadDrive, fetch_world


@_pytest.mark.parametrize("html", [
    '<a href="//www.instagram.com/duderobe/">IG</a>',
    '<script type="application/ld+json">{"sameAs":["https:\\/\\/www.instagram.com\\/duderobe\\/","https:\\/\\/www.tiktok.com\\/@duderobe"]}</script>',
    '<a href="https://m.instagram.com/duderobe?hl=en">IG</a>',
    "<a href='instagram.com/duderobe'>IG</a>",
    '<a href="https://www.instagram.com/duderobe/&amp;x=1">IG</a>',
    '<li>https://www.instagram.com/duderobe</li>',
])
def test_a_social_link_is_found_however_the_page_writes_it(html):
    found = FF.discover_accounts(html)
    assert found and found[0]["platform"] == "instagram" and found[0]["name"] == "duderobe" and found[0]["url"] == "https://www.instagram.com/duderobe/"


def test_a_look_alike_address_is_not_an_account_and_the_json_ld_gives_two_platforms():
    assert FF.discover_accounts('<a href="https://notinstagram.com/duderobe/">x</a> <a href="https://www.instagram.com/p/ABC/">post</a>') == []
    ld = FF.discover_accounts('{"sameAs":["https:\\/\\/www.instagram.com\\/duderobe\\/","https:\\/\\/www.tiktok.com\\/@duderobe"]}')
    assert [(a["platform"], a["name"]) for a in ld] == [("instagram", "duderobe"), ("tiktok", "duderobe")]


def test_when_the_home_page_names_no_account_other_pages_are_tried_and_the_message_says_which_were_looked_at_and_what_to_add(tmp_path):
    from contentintel.brands import load_brand
    brand = load_brand("swoveralls", "brands")
    asked = []
    store, drive, _dl, deps = fetch_world(tmp_path, ["a1"])

    def get(url):
        asked.append(url)
        return (200, '<a href="https://www.instagram.com/swoveralls_/">IG</a>') if url.endswith("/pages/contact") else (200, "<html>nothing here</html>")
    lines, brought = FF.fetch_brand(brand, {}, store, drive, "2026-12-01T00:00:00Z", **{**deps, "get": get})
    assert asked[:2] == ["https://swoveralls.com/", "https://swoveralls.com/pages/contact"] and "found in the social links of the brand's page /pages/contact" in "\n".join(lines) and brought >= 1
    store2, drive2, _dl2, deps2 = fetch_world(tmp_path / "two", ["a1"])
    lines2, none = FF.fetch_brand(brand, {}, store2, drive2, "2026-12-01T00:00:00Z", **{**deps2, "get": lambda url: (403, "")})
    text = "\n".join(lines2)
    assert none == 0 and "none are listed as own_accounts in brands/swoveralls/brand.yaml and no social link was found on / (403), /pages/contact (403), /pages/contact-us (403), /pages/about-us (403), /pages/about (403), /pages/faq (403)." in text
    assert 'own_accounts: ["https://www.tiktok.com/@swoveralls", "https://www.instagram.com/swoveralls/"]' in text and SimpleNamespace is not None and UploadDrive is not None


# ---- a brand's own accounts are FOUND by search and CONFIRMED by a reviewer when its pages name none -------------------------------------------------------------------------------------------------

from contentintel import account_find as AF
from contentintel import cli as _cli

DUDE = SimpleNamespace(slug="duderobe", name="DudeRobe", domain="duderobe.com")


def results(*rows):
    return [{"url": u, "title": t, "snippet": s} for u, t, s in rows]


TT = results(("https://www.tiktok.com/@duderobe", "DudeRobe (@duderobe) Official | TikTok", "The official DudeRobe account. duderobe.com"),
             ("https://www.tiktok.com/@duderobe/video/123", "a video", "x"), ("https://www.tiktok.com/@robefans99", "Robe fans (@robefans99)", "We love robes"),
             ("https://www.tiktok.com/@duderobefanpage", "DudeRobe fan page", "unofficial, not affiliated"), ("https://www.tiktok.com/discover/robes", "robes", "tag page"))


def search_for(platform_results):
    def search(query):
        return platform_results.get(next(p for p in ("tiktok", "instagram", "youtube") if p in query.lower()), [])
    return search


def reviewer(official):
    def review(brand, candidates):
        return {"verdicts": [{"url": c["url"], "official": c["url"] in official, "reason": f"verdict for {c['name']}"} for c in candidates]}
    return review


def test_only_account_profiles_are_candidates_a_post_and_a_tag_page_are_not():
    cands = AF.candidates_from(TT, "tiktok")
    assert [c["name"] for c in cands] == ["duderobe", "robefans99", "duderobefanpage"] and cands[0]["title"].startswith("DudeRobe (@duderobe) Official") and AF.candidates_from(TT, "instagram") == []


def test_a_confirmed_account_must_also_pass_the_plain_check_that_its_handle_or_result_names_the_brand():
    ok = {"name": "duderobe", "title": "", "snippet": ""}
    assert AF.plausible(DUDE, ok) == (True, "") and AF.plausible(DUDE, {"name": "theduderobeofficial", "title": "", "snippet": ""})[0] and AF.plausible(DUDE, {"name": "dude", "title": "", "snippet": ""})[0] is False
    stranger = {"name": "bathrobes4u", "title": "Great robes", "snippet": "cheap robes"}
    assert AF.plausible(DUDE, stranger) == (False, "its handle (bathrobes4u) shares nothing with the brand's name or website and the result never names duderobe.com")
    assert AF.plausible(DUDE, {**stranger, "snippet": "official store of duderobe.com"}) == (True, "")                                                 # the result itself names the website


def test_the_search_finds_candidates_the_reviewer_confirms_one_and_every_rejection_is_reported_with_its_reason():
    found = AF.find_accounts(DUDE, search_for({"tiktok": TT}), reviewer({"https://www.tiktok.com/@duderobe", "https://www.tiktok.com/@robefans99"}))
    assert [(a["platform"], a["name"], a["reason"]) for a in found["accounts"]] == [("tiktok", "duderobe", "verdict for duderobe")]
    why = {r["name"]: r["why"] for r in found["rejected"]}
    assert why["robefans99"].startswith("its handle (robefans99) shares nothing with the brand's name or website") and why["duderobefanpage"] == "verdict for duderobefanpage"[:0] or why["duderobefanpage"] == "verdict for duderobefanpage"
    assert found["searches"] == 6 and found["errors"] == []
    text = "\n".join(AF.describe(found))
    assert "confirmed as the brand's own tiktok account: https://www.tiktok.com/@duderobe (verdict for duderobe)" in text and "rejected tiktok https://www.tiktok.com/@robefans99: its handle" in text


def test_a_reviewer_that_does_not_answer_or_a_search_that_fails_confirms_nothing_and_says_so():
    def silent(brand, candidates):
        return {"verdicts": []}
    none = AF.find_accounts(DUDE, search_for({"tiktok": TT}), silent)
    assert none["accounts"] == [] and {r["why"] for r in none["rejected"]} == {"the reviewer gave no verdict for it"}
    def broken(brand, candidates):
        raise RuntimeError("the pool had no answer")
    err = AF.find_accounts(DUDE, search_for({"tiktok": TT}), broken)
    assert err["accounts"] == [] and any(e.startswith("tiktok confirmation: RuntimeError: the pool had no answer") for e in err["errors"])
    def no_search(query):
        raise OSError("down")
    dead = AF.find_accounts(DUDE, no_search, silent)
    assert dead["accounts"] == [] and len(dead["errors"]) == 6 and dead["searches"] == 6
    assert AF.parse("junk", []) == {} and AF.parse({"verdicts": [{"url": "https://x", "official": True}, "junk"]}, [{"url": "https://www.tiktok.com/@a"}]) == {}                 # an address that was not a candidate confirms nothing


def fetch_deps_for(tmp_path, finder, **kw):
    store, drive, asked, deps = fetch_world(tmp_path, ["z1"])
    return store, drive, asked, {**deps, "get": lambda url: (200, "<html>no links</html>"), "find_accounts": finder, **kw}


def test_when_the_pages_name_no_account_the_brand_is_searched_for_the_account_is_confirmed_used_and_remembered_for_30_days(tmp_path):
    calls = []

    def finder(brand):
        calls.append(brand.slug)
        return AF.find_accounts(brand, search_for({"tiktok": TT}), reviewer({"https://www.tiktok.com/@duderobe"}))
    store, drive, asked, deps = fetch_deps_for(tmp_path, finder)
    lines, brought = FF.fetch_brand(DUDE, {}, store, drive, "2026-12-02T00:00:00Z", **deps)
    text = "\n".join(lines)
    assert brought == 1 and calls == ["duderobe"] and "own accounts found by searching for the brand (6 search(es)) and confirmed one by one by a reviewer: tiktok duderobe" in text
    assert "confirmed as the brand's own tiktok account: https://www.tiktok.com/@duderobe" in text and "rejected tiktok https://www.tiktok.com/@robefans99" in text and asked == ["https://www.tiktok.com/x/z1"]
    ledger = FF.load(store, "duderobe")
    assert ledger["found_accounts"]["at"] == "2026-12-02T00:00:00Z" and ledger["found_accounts"]["accounts"][0] == {"platform": "tiktok", "name": "duderobe", "url": "https://www.tiktok.com/@duderobe", "reason": "verdict for duderobe"}
    again, _n = FF.fetch_brand(DUDE, {}, store, drive, "2026-12-20T00:00:00Z", **deps)
    assert calls == ["duderobe"] and "confirmed by a reviewer on 2026-12-02 (remembered)" in "\n".join(again)                                                # no second search inside 30 days
    FF.fetch_brand(DUDE, {}, store, drive, "2027-01-05T00:00:00Z", **deps)
    assert calls == ["duderobe", "duderobe"]                                                                                                            # after 30 days it is searched and confirmed again
    store.write_extra("duderobe", "footage_fetch", {**FF.load(store, "duderobe"), "found_accounts": {"at": "2026-12-01T00:00:00Z", "accounts": [{"platform": "tiktok", "name": "x"}]}}) if False else None


def test_when_nothing_is_confirmed_the_run_says_what_it_found_and_why_it_was_rejected_and_gives_the_own_accounts_line(tmp_path):
    calls = []

    def finder(brand):
        calls.append(1)
        return AF.find_accounts(brand, search_for({"tiktok": TT}), reviewer(set()))
    store, drive, asked, deps = fetch_deps_for(tmp_path, finder)
    lines, brought = FF.fetch_brand(DUDE, {}, store, drive, "2026-12-02T00:00:00Z", **deps)
    text = "\n".join(lines)
    assert brought == 0 and asked == [] and drive.uploads == []
    assert "no own accounts to fetch from: none are listed as own_accounts in brands/duderobe/brand.yaml and no social link was found on / (200)" in text
    assert "rejected tiktok https://www.tiktok.com/@duderobe: verdict for duderobe" in text and "rejected tiktok https://www.tiktok.com/@robefans99" in text
    assert "nothing verified as the brand's own account, so none is used." in text and 'own_accounts: ["https://www.tiktok.com/@duderobe", "https://www.instagram.com/duderobe/"]' in text
    ledger = FF.load(store, "duderobe")
    assert ledger["found_accounts"]["accounts"] == [] and len(ledger["found_accounts"]["rejected"]) == 3
    FF.fetch_brand(DUDE, {}, store, drive, "2026-12-05T00:00:00Z", **deps)
    assert calls == [1]                                                                                                                                 # a failed search is not repeated for a week
    lines3, _ = FF.fetch_brand(DUDE, {}, store, drive, "2026-12-10T00:00:00Z", **deps)
    assert calls == [1, 1] and "nothing verified" in "\n".join(lines3)


def test_with_no_search_or_reviewer_the_run_says_why_nothing_was_searched(tmp_path):
    store, drive, asked, deps = fetch_deps_for(tmp_path, None, no_search_why="no Serper search is available to this run (SERPER_API_KEY is not set in this workflow)")
    lines, brought = FF.fetch_brand(DUDE, {}, store, drive, "2026-12-02T00:00:00Z", **deps)
    assert brought == 0 and "no search was made: no Serper search is available to this run (SERPER_API_KEY is not set in this workflow)" in "\n".join(lines)
    assert "found_accounts" not in FF.load(store, "duderobe")                                                                                           # nothing was searched, so nothing is remembered


class FakeSerper:
    def __init__(self):
        self.asked = []

    def search(self, query, num=10):
        self.asked.append(query)
        return [SimpleNamespace(url=r["url"], title=r["title"], snippet=r["snippet"]) for r in (TT if "tiktok" in query.lower() else [])]


class RoutedClient:
    def for_job(self, job):
        assert job == "account_verify"
        return SimpleNamespace(json_task=lambda system, user, max_tokens=None: {"verdicts": [{"url": "https://www.tiktok.com/@duderobe", "official": True, "reason": "names duderobe.com"}]} if "Brand: DudeRobe\nWebsite: duderobe.com" in user and system == AF.VERIFY_SYSTEM else {})


def test_the_footage_command_builds_the_finder_from_serper_and_the_jobs_own_routed_lane(monkeypatch):
    args = SimpleNamespace(data_dir="data", research_config="research.yaml")
    monkeypatch.setattr(_cli, "_search_providers", lambda a, purpose: {})
    finder, why = _cli._account_finder(args, None)
    assert finder is None and why.startswith("no Serper search is available to this run")
    serper = FakeSerper()
    monkeypatch.setattr(_cli, "_search_providers", lambda a, purpose: {"serper_dev": serper} if purpose == "discovery" else {})
    monkeypatch.setattr(_cli, "_routed", lambda claude, purpose, a, s: RoutedClient() if purpose == "idea_bank" else None)
    finder, why = _cli._account_finder(args, None)
    found = finder(DUDE)
    assert why == "" and [(a["platform"], a["name"]) for a in found["accounts"]] == [("tiktok", "duderobe")] and "site:tiktok.com \"DudeRobe\"" in serper.asked
    monkeypatch.setattr(_cli, "_routed", lambda claude, purpose, a, s: None)
    assert _cli._account_finder(args, None)[0] is None and "no AI reviewer is available" in _cli._account_finder(args, None)[1]
    monkeypatch.setattr(_cli, "_routed", lambda claude, purpose, a, s: (_ for _ in ()).throw(RuntimeError("boom")))
    assert "could not be set up (RuntimeError: boom)" in _cli._account_finder(args, None)[1]


def test_the_account_check_is_its_own_ranked_pool_job_with_claude_last_and_the_footage_run_has_the_pool_and_the_search_key():
    from contentintel import services
    from contentintel.ai import lanes as L, registry as R
    import yaml
    assert services.JOB_LANES["account_verify"] == "account_verify_json"
    lanes = yaml.safe_load(_Path("ai_lanes.yaml").read_text(encoding="utf-8"))["lanes"]
    lane = lanes["account_verify_json"]
    assert lane["claude_fallback"] is True and lane["max_tokens"] == 900 and len(lane["chain"]) == len(lanes["seed_judge_json"]["chain"]) and lane["chain"] == lanes["seed_judge_json"]["chain"]
    wf = _yaml.safe_load(_Path(".github/workflows/footage.yml").read_text(encoding="utf-8"))
    steps = wf["jobs"]["footage"]["steps"]
    run = next(s for s in steps if s.get("name") == "Run it")
    assert any(s.get("uses") == "./.github/actions/ai-pool" for s in steps) and run["env"]["SERPER_API_KEY"] == "${{ secrets.SERPER_API_KEY }}" and run["env"]["ANTHROPIC_API_KEY"] == "${{ secrets.ANTHROPIC_API_KEY }}"
    assert L is not None and R is not None


def test_a_count_that_came_back_different_in_between_is_not_counted_as_stable(tmp_path):
    from contentintel.sync import _stable_syncs
    store = Store(tmp_path / "data")
    for count in (19, 18, 19, 18, 18):
        store.log_failed("duderobe", {"at": "2026-12-01T00:00:00Z", "count": count, "status": "failed"})
    assert _stable_syncs(store, "duderobe", 18) == 2 and _stable_syncs(store, "duderobe", 19) == 0 and _stable_syncs(store, "duderobe", 7) == 0
    store.log_failed("duderobe", {"at": "2026-12-02T00:00:00Z", "status": "baseline_reset", "by": "x"})
    assert _stable_syncs(store, "duderobe", 18) == 2                                                                                                       # a reset is not a sync: it neither breaks nor adds to a run
    assert _stable_syncs(Store(tmp_path / "other"), "nobody", 18) == 0


def test_only_the_first_confirmed_account_of_a_platform_is_used_and_the_others_say_why_they_were_not():
    both = results(("https://www.tiktok.com/@duderobe", "DudeRobe Official", "duderobe.com"), ("https://www.tiktok.com/@duderobe_uk", "DudeRobe UK Official", "duderobe.com"))
    found = AF.find_accounts(DUDE, search_for({"tiktok": both}), reviewer({"https://www.tiktok.com/@duderobe", "https://www.tiktok.com/@duderobe_uk"}))
    assert [a["name"] for a in found["accounts"]] == ["duderobe"]
    assert {"platform": "tiktok", "name": "duderobe_uk", "url": "https://www.tiktok.com/@duderobe_uk", "why": "another account on this platform was confirmed first"} in found["rejected"]
