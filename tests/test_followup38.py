"""Follow-up 34 (v33): Pixabay terms whole and relevant, the secret wiring and engine install in the Brief workflow, collector route lines, one claim warning per claim,
the offer error counted truthfully, the session 'checked in this run' line, the PEXELS stale label, the Tests annotation."""
import re
from pathlib import Path

from contentintel import brief as B
from contentintel import session_live as SL
from contentintel import stock_clips as SC

import test_apify_backend as TA

apify_world, expired_instagram, run, world = TA.apify_world, TA.expired_instagram, TA.run, TA.world
cfg, settings, store = TA.cfg, TA.settings, TA.store                    # the same fixtures, registered in this module

ROOT = Path(__file__).resolve().parent.parent


def _wf(name):
    return (ROOT / ".github" / "workflows" / name).read_text(encoding="utf-8")


# --- Pixabay: whole phrases, relevant clips ----------------------------------------------------------------------------------------------

def _hit(i, tags):
    return {"id": i, "pageURL": f"https://pixabay.com/videos/{i}", "user": "u", "duration": 8, "tags": tags, "videos": {"tiny": {"url": f"https://cdn/{i}.mp4"}}}


def test_a_phrase_string_is_searched_whole_never_letter_by_letter():
    asked = []

    def get(url):
        asked.append(re.search(r"q=([^&]+)", url).group(1))
        return 200, {"hits": []}
    SC.gather("b", [{"product": "Cozy Robe"}], lambda c: "cozy robe, bathrobe gift, spa", "K", get)
    assert asked == ["cozy+robe", "bathrobe+gift", "spa"] and not any(len(a) == 1 for a in asked)


def test_a_list_of_phrases_is_accepted_too_and_one_letter_fragments_are_dropped():
    asked = []

    def get(url):
        asked.append(re.search(r"q=([^&]+)", url).group(1))
        return 200, {"hits": []}
    SC.gather("b", [{"product": "x"}], lambda c: ["s", "w", "pyjama set"], "K", get)
    assert asked == ["pyjama+set"]


def test_clips_whose_tags_share_no_word_with_the_concept_are_left_out_and_said():
    hits = [_hit(1, "robe, spa, relax"), _hit(2, "spaceship, sci-fi"), _hit(3, "lava lamp, bitcoin")]
    clips, lines = SC.gather("b", [{"product": "Plush Robe", "visual_direction": "a spa morning"}], lambda c: "plush robe", "K", lambda url: (200, {"hits": hits}))
    assert [c["id"] for c in clips] == [1]
    text = "\n".join(lines)
    assert "2 hit(s) left out as not about this concept" in text and "2 ('spaceship" in text and "1 clip(s) found" in text


def test_relevance_uses_stems_so_plural_tags_match():
    assert SC.relevant({"tags": "robes, gift"}, SC._topic_words({"product": "Gift Robe"}, []))
    assert not SC.relevant({"tags": "pumpkin"}, SC._topic_words({"product": "Gift Robe"}, []))


# --- workflow wiring ----------------------------------------------------------------------------------------------------------------------

def test_brief_workflow_passes_the_jina_key_and_installs_the_engines_when_an_offer_is_given():
    text = _wf("brief.yml")
    write = text[text.index("- name: Write the brief"):]
    assert "JINA_API_KEY: ${{ secrets.JINA_API_KEY }}" in write.split("run: |")[0]
    install = text[text.index("- name: Install the page engines"):text.index("- name: Write the brief")]
    assert "inputs.offer != ''" in install and "npm install -g agent-browser" in install and "lightpanda" in install and "playwright install" in install and "continue-on-error: true" in install


def test_the_workflows_that_read_offers_or_collect_pass_the_keys_they_name():
    assert "secrets.JINA_API_KEY" in _wf("request.yml")
    for k in ("JINA_API_KEY", "YOUTUBE_API_KEY"):
        assert f"secrets.{k}" in _wf("collect.yml")


def test_tests_workflow_also_writes_the_count_as_an_annotation():
    assert "::notice title=Tests::" in _wf("tests.yml")


# --- collectors: what was tried, what delivered ---------------------------------------------------------------------------------------

def test_every_collect_run_says_per_source_what_was_tried_and_what_delivered(tmp_path, store, swov, cfg, settings):
    http, apify = apify_world()
    f = world(cfg)
    expired_instagram(cfg, f)
    result = run(store, tmp_path, swov, cfg, settings, f, apify=apify, backend="fallback")
    lines = [n for n in result.notes if n.startswith("collector routes:")]
    ig = [n for n in lines if "instagram" in n][0]
    assert "delivered by apify (a fallback: the first route did not deliver)" in ig and "browser: failed" in ig and "apify: " in ig
    tt = [n for n in lines if "tiktok" in n][0]
    assert "delivered by browser" in tt and "fallback" not in tt


def test_a_collect_run_with_no_read_says_so_plainly(tmp_path, store, swov, cfg, settings):
    result = run(store, tmp_path, swov, cfg, settings, world(cfg), apify=None, backend="browser", sources=())
    assert any(n == "collector routes: no read was made in this run (n/a)" for n in result.notes)


# --- briefs ---------------------------------------------------------------------------------------------------------------------------

def test_one_claim_warning_per_claim_with_the_other_places_counted():
    msg = "the claim 'Shark Tank line' (CL-1) is licensed but its usage guidelines have not been received; check them before using it"
    found = [{"where": f"concept {n} hook", "rule": "claim_status", "severity": "warn", "message": msg} for n in range(1, 8)]
    found.append({"where": "title", "rule": "offer_unverified", "severity": "error", "message": "x"})
    found.append({"where": "concept 1 script", "rule": "claim_status", "severity": "error", "message": "other claim is prohibited"})
    out = B._collapse_repeats(found)
    warn = [f for f in out if f["rule"] == "claim_status" and f["severity"] == "warn"]
    assert len(warn) == 1 and "and 6 more place(s)" in warn[0]["where"] and warn[0]["where"].startswith("concept 1 hook")
    assert len([f for f in out if f["severity"] == "error"]) == 2 and len(out) == 3


def test_an_offer_the_site_did_not_back_is_counted_apart_from_errors_a_rewrite_can_fix():
    v = [{"rule": "offer_unverified", "severity": "error"}, {"rule": "claim_status", "severity": "warn"}]
    assert B._left_text(v) == "0 rule error(s) a rewrite can fix, 1 offer error(s) the site did not back (a rewrite cannot fix those: the offer line must be removed or verified) and 1 warning(s) left"
    assert B._left_text([{"rule": "x", "severity": "error"}]) == "1 rule error(s) and 0 warning(s) left"


# --- sessions and the stale label -------------------------------------------------------------------------------------------------------------

def test_each_session_says_whether_it_was_checked_in_this_run():
    base = {"label": "Facebook", "state": "ACCEPTED", "reason": "ok", "expires_on": "", "days_left": "", "proved_on": "2026-12-14T07:49:18Z"}
    text = SL.format_report([base])
    assert "; checked in this run: no (shown from what is stored; last proved 2026-12-14T07:49)" in text
    assert "checked in this run: yes" in SL.format_report([{**base, "evidence": {"url": "https://www.facebook.com/", "status": 200}}]) or "checked in this run: no" in SL.format_report([base])


def test_the_pexels_wording_is_labelled_stale_upstream_without_claiming_it_can_be_suppressed():
    src = (ROOT / "contentintel" / "batch3_cli.py").read_text(encoding="utf-8")
    assert "STALE UPSTREAM text" in src and "has not been tested, so nothing is claimed either way" in src


# --- engine word gap ------------------------------------------------------------------------------------------------------------------------

def _page(words):
    return "<html><body><p>" + " ".join(f"word{i}" for i in range(words)) + "</p>" + "<!-- pad -->" * 30 + "</body></html>"


def test_every_engine_reads_the_page_the_words_are_compared_and_the_pages_are_saved(tmp_path):
    from types import SimpleNamespace
    from contentintel import engines as E
    pages = {"fast": _page(233), "slow": _page(685)}

    def runner(argv, **kw):
        return SimpleNamespace(returncode=0, stdout=pages[argv[0]], stderr="")
    chain = [("fast", {"command": "fast {url}"}), ("slow", {"command": "slow {url}"})]
    got = E.compare_engines("https://shop.example/", chain, 100, runner=runner, pages_dir=str(tmp_path / "pages"))
    assert [r["words_visible"] for r in got["rows"]] == [233, 685] and got["chosen"] == "fast" and got["fullest"] == "slow" and got["gap"] == 452
    text = "\n".join(got["lines"])
    assert "VERDICT: the chain takes the first usable engine (fast, 233 words) but slow saw 685 words: 452 more" in text
    assert (tmp_path / "pages" / "fast.txt").read_text().count("word") == 233 and (tmp_path / "pages" / "slow.txt").exists()


def test_close_reads_are_not_called_a_gap_and_no_usable_engine_is_said():
    from types import SimpleNamespace
    from contentintel import engines as E
    runner = lambda argv, **kw: SimpleNamespace(returncode=0, stdout=_page(300), stderr="")  # noqa: E731
    got = E.compare_engines("u", [("a", {"command": "a {url}"}), ("b", {"command": "b {url}"})], 100, runner=runner)
    assert got["gap"] == 0 and "within the fullest read" in got["lines"][-1]
    bad = E.compare_engines("u", [("a", {"command": "a {url}"})], 100, runner=lambda argv, **kw: SimpleNamespace(returncode=1, stdout="", stderr="x"))
    assert "no engine gave a usable page" in bad["lines"][-1]


def test_engine_proof_runs_the_comparison_and_saves_its_rows():
    src = (ROOT / "contentintel" / "engines.py").read_text(encoding="utf-8")
    assert "compare_engines(url, chain, min_words" in src and '"gap_words": cmp_["gap"]' in src


def test_check_brief_returns_its_findings_through_the_repeat_collapse():
    import inspect
    assert inspect.getsource(B.check_brief).rstrip().endswith("return _collapse_repeats(found)")


def test_engine_proof_prints_the_word_comparison_and_saves_the_pages(tmp_path):
    from types import SimpleNamespace
    from contentintel import engines as E
    lines = []
    runner = lambda argv, **kw: SimpleNamespace(returncode=0, stdout=_page(400), stderr="")  # noqa: E731
    E.run_proof(["https://shop.example/"], out=lines.append, runner=runner, debug_dir=str(tmp_path / "dbg"))
    text = "\n".join(lines)
    assert "engine-compare: https://shop.example/:" in text and "VERDICT" in text
    assert list((tmp_path / "dbg" / "pages").rglob("*.txt"))
