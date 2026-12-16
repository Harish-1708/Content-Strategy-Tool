"""Follow-up 32 (Update 84, v31): framing value validation, variety enforcement, input check, session debug evidence."""
import json
from pathlib import Path

from contentintel import brief as B
from contentintel import session_live as SL


def _answer(decision, per, who="the gift buyer", why="x"):
    return {"framing": {"decision": decision, "who": who, "why": why, "confidence": 0.8, "alternatives": []},
            "concepts": [{"n": i + 1, "framing": p, "why": "w"} for i, p in enumerate(per)]}


class Client:
    def __init__(self, answers):
        self.answers, self.calls = list(answers), 0

    def complete_json(self, *a, **k):
        self.calls += 1
        return self.answers.pop(0)


def test_placeholder_and_compound_framing_values_are_rejected_never_saved():
    good = {"decision": "buyer", "per_concept": ["buyer", "buyer"], "who": "the gift buyer", "why": "the hooks say 'for her'", "confidence": 0.9, "alternatives": []}
    assert B.framing_problems(good) == []
    leak = {**good, "decision": "one or two words", "why": "one sentence naming the evidence", "confidence": 0.0}
    assert any("prompt text" in p for p in B.framing_problems(leak)) and any("not one of" in p for p in B.framing_problems(leak))
    for compound in ("buyer or recipient or self", "buyer and recipient and self", "buyer or recipient", "buyer for recipient"):
        assert B.framing_problems({**good, "decision": compound}), compound
        assert B.framing_problems({**good, "per_concept": ["buyer", compound]}), compound
    assert B.framing_problems({**good, "confidence": 0.0})
    assert B.framing_problems({**good, "decision": "mixed", "per_concept": ["buyer", "buyer"]})
    assert B.framing_problems({**good, "decision": "mixed", "per_concept": ["buyer", "recipient"]}) == []
    assert B._canonical_label("RECIPIENT") == "recipient" and B._canonical_label("Self-purchase") == "self" and B._canonical_label("buyer or recipient") == "buyer or recipient"


def test_a_leaked_answer_is_asked_again_and_a_second_leak_saves_nothing(monkeypatch):
    monkeypatch.setattr(B, "_call_within_budget", lambda client, system, user, tokens, timeout: client.complete_json())
    record = {"id": "BR-0003", "ask": "gifts", "content": {"audience": "a", "objective": "o", "concepts": [{"name": "c1", "hook": "h", "script": "s", "cta": "c"}, {"name": "c2", "hook": "h2", "script": "s", "cta": "c"}]}}
    why = []
    got = B.redecide_framing(record, "Brand", Client([_answer("one or two words", ["buyer", "buyer"], why="one sentence naming the evidence"), _answer("buyer", ["buyer", "buyer"])]), why_out=why)
    assert got and got["decision"] == "buyer" and got["per_concept"] == ["buyer", "buyer"]
    assert any("rejected, not saved, asked again" in w and "prompt text" in w for w in why) and any("answered by" in w for w in why)
    why2 = []
    assert B.redecide_framing(record, "Brand", Client([_answer("buyer or recipient", ["buyer", "recipient"]), _answer("buyer and recipient and self", ["buyer for recipient", "buyer"])]), why_out=why2) is None
    assert sum("rejected, not saved" in w for w in why2) == 2


def test_stored_records_with_leaked_values_are_selected_for_repair_and_clean_ones_are_not(monkeypatch):
    monkeypatch.setattr(B, "_call_within_budget", lambda client, system, user, tokens, timeout: client.complete_json())
    content = {"audience": "a", "objective": "o", "concepts": [{"name": "c1", "hook": "h", "script": "s", "cta": "c"}]}

    class Store:
        def __init__(self):
            self.rows = {"BR-0003": {"id": "BR-0003", "content": content, "framing": {"decision": "one or two words", "per_concept": ["buyer"], "confidence": 0.0, "decided_afterwards_by_model": True}},
                         "BR-0010": {"id": "BR-0010", "content": content, "framing": {"decision": "buyer", "per_concept": ["buyer"], "confidence": 0.9, "who": "x", "why": "y", "decided_afterwards_by_model": True}}}

        def list_briefs(self, slug):
            return list(self.rows.values())

        def write_brief(self, slug, record):
            self.rows[record["id"]] = record
    store, lines = Store(), []
    out = B.redecide_stored(store, "duderobe", "Brand", Client([_answer("recipient", ["recipient"])]), say=lines.append)
    assert [o[0] for o in out] == ["BR-0003"] and store.rows["BR-0003"]["framing"]["decision"] == "recipient" and store.rows["BR-0010"]["framing"]["decision"] == "buyer"
    assert B.framing_problems(store.rows["BR-0003"]["framing"]) == []


def _review(i, body):
    return {"id": f"RV-{i}", "body": body, "rating": 5, "handle": "", "date": f"2026-01-{i:02d}", "reviewer": "A"}


def test_variety_is_enforced_a_repeated_quote_is_replaced_by_a_different_real_one_and_reported():
    reviews = [_review(i, f"Love this {w} so much, it fits perfectly and feels great every day.") for i, w in enumerate(["robe", "gown", "wrap", "cape", "coat"], start=1)]
    q1 = {"review_id": "RV-1", "text": B.REVIEWS.squash(reviews[0]["body"])}
    q3 = {"review_id": "RV-3", "text": B.REVIEWS.squash(reviews[2]["body"])}
    brief = {"concepts": [{"quote": dict(q1)}, {"quote": dict(q1)}, {"quote": dict(q3)}]}
    used = B.quotes_used_before([{"id": "BR-0001", "content": {"concepts": [{"quote": {"text": q3["text"]}}]}}, {"id": "BR-0002", "content": {"concepts": [{"quote": {"text": "zzz"}}]}}], skip_id="BR-0002")
    report = B.enforce_variety(brief, reviews, used)
    texts = [c["quote"]["text"] for c in brief["concepts"]]
    assert len(set(texts)) == 3 and texts[0] == q1["text"] and any("concept 2's quote was the same quote as concept 1" in r for r in report)
    assert any("concept 3's quote was already used in saved brief BR-0001" in r for r in report) and q3["text"] not in texts          # not the one a saved brief used
    assert not B.REVIEWS.check_quotes(brief, reviews)                                                          # every replacement is word for word from a stored review


def test_variety_reports_instead_of_inventing_when_no_different_quote_exists_and_says_so_when_clean():
    reviews = [_review(1, "Love this robe so much, it fits perfectly and feels great every day.")]
    q = {"review_id": "RV-1", "text": B.REVIEWS.squash(reviews[0]["body"])}
    brief = {"concepts": [{"quote": dict(q)}, {"quote": dict(q)}]}
    report = B.enforce_variety(brief, reviews, {})
    assert brief["concepts"][1]["quote"]["text"] == q["text"] and "KEPT and reported" in report[0] and "never invented" in report[0]
    clean = B.enforce_variety({"concepts": [{"quote": dict(q)}]}, reviews, {})
    assert clean == ["variety: no customer quote is repeated inside this brief or against 0 quote(s) in the brand's saved briefs (0 replaced)"]


def test_the_brief_workflow_checks_its_inputs_before_anything_is_spent():
    wf = Path(".github/workflows/brief.yml").read_text(encoding="utf-8")
    first = wf.split("steps:\n", 1)[1].split("- uses: actions/checkout", 1)[0]
    assert "Check the inputs before anything is spent" in first and "The 'ask' input is empty" in first and "exit 1" in first
    assert 'IN_FRAMING_ONLY" != "true"' in first and "no provider was used" in first


class _Session:
    def cookie_jar(self):
        return {"c_user": "1234567890", "xs": "SECRETVALUE123"}


def test_debug_evidence_names_the_page_the_status_the_class_and_never_a_cookie_value(tmp_path, monkeypatch):
    monkeypatch.setattr(SL, "DEBUG_DIR", tmp_path)
    spec = {"check_url": "https://www.facebook.com/"}
    res = {"html": "<html><title>Error</title>Something went wrong SECRETVALUE123</html>", "status": 500, "final_url": "https://www.facebook.com/", "error": {}}
    second = {"html": "<html>Internal Server Error</html>", "status": 500}
    ev = SL.debug_evidence("facebook", spec, res, _Session(), 3, second)
    assert ev["status"] == 500 and ev["page_class"].startswith("platform error page") and ev["second_attempt_without_session"]["status"] == 500
    assert "NO session" in ev["why"] and ev["cannot_check_streak"] == 3 and ev["cookies_sent_names"] == ["c_user", "xs"]
    assert "SECRETVALUE123" not in (tmp_path / "facebook.html").read_text(encoding="utf-8") and "[REDACTED]" in (tmp_path / "facebook.html").read_text(encoding="utf-8")
    assert "SECRETVALUE123" not in (tmp_path / "facebook.json").read_text(encoding="utf-8")
    lines = SL.debug_lines("facebook", ev)
    assert len(lines) == 4 and "HTTP 500" in lines[0] and "second attempt without the session: HTTP 500" in lines[2] and "streak 3" in lines[3]
    ok = SL.debug_evidence("facebook", spec, {**res, "status": 200, "html": "<html>please log in</html>"}, _Session(), 1, {"html": "<html>ok</html>", "status": 200})
    assert ok["page_class"] == "login wall" and "the same page loads without the session" in ok["why"]
    assert "no second attempt" in SL.debug_evidence("facebook", spec, res, None, 1)["why"]


def test_a_cannot_check_session_prints_its_debug_lines_in_the_report():
    row = {"platform": "facebook", "label": "Facebook", "state": "CANNOT CHECK", "reason": "the page could not be read (500)", "days_left": "", "expires_on": "", "proved_on": "", "debug_lines": ["facebook debug: asked x", "facebook debug: why: y"]}
    out = SL.format_report([row])
    assert "      facebook debug: asked x" in out and "      facebook debug: why: y" in out


def test_pixabay_clips_are_searched_per_concept_recorded_with_licence_and_zero_is_said_with_its_reason(tmp_path):
    from contentintel import stock_clips as SCL
    calls = []

    def get(url):
        calls.append(url)
        if "q=robe" in url:
            return 200, {"hits": [{"id": 7, "pageURL": "https://pixabay.com/videos/7", "user": "Ann", "duration": 9, "tags": "robe, spa", "videos": {"tiny": {"url": "https://cdn/7.mp4"}}}, {"id": 8, "videos": {}}]}
        return 200, {"hits": []}
    clips, lines = SCL.gather("duderobe", [{"product": "Wear Robe"}, {"product": "Nothing here"}], lambda c: "robe" if "Robe" in c["product"] else "zzz", "SECRETKEY", get)
    assert [c["id"] for c in clips] == [7] and clips[0]["licence"].startswith("Pixabay Content Licence") and clips[0]["credit"].startswith("Ann on Pixabay")
    assert "concept 1: searched robe: 1 clip(s) found" in lines[0] and "concept 2: searched zzz: 0 clip(s) found" in lines[1] and lines[-1].endswith("nothing published)")
    assert any(ln.startswith("stock clips: duderobe: ") and "hit(s) were dropped by the topic and phrase-fit rules" in ln and "a clip is never lost silently" in ln for ln in lines)          # FOLLOW-UP 50 D5: the shrink is explained in the run's own lines
    path = SCL.save(tmp_path / "x" / "stock_clips.json", "duderobe", clips, "2026-12-14")
    assert json.loads(path.read_text())["count"] == 1 and "SECRETKEY" not in path.read_text()
    none, why = SCL.search("robe", "", get)
    assert none == [] and "not set" in why
    bad, why2 = SCL.search("robe", "K", lambda u: (429, {}))
    assert bad == [] and "429" in why2 and "rate limit" in why2
    boom, why3 = SCL.search("robe", "K", lambda u: (_ for _ in ()).throw(OSError("net key=SECRETKEY down")))
    assert "SECRETKEY" not in why3 and "key=[SET]" in why3


def test_a_stale_pexels_key_never_switches_the_stock_source_and_not_ready_says_the_exact_unblock():
    from contentintel import mpt as M
    from contentintel import batch3_cli as C
    assert M.stock_source({"stock_source": "auto"}, {"PEXELS_API_KEY": "x"}) == "pixabay"
    assert "no brief has been written" in C._why_not_ready(None)
    text = C._why_not_ready({"id": "BR-0015", "status": "needs_review", "violations": [{"severity": "error", "where": "concept 1 hook", "message": "banned phrase"}]})
    assert "BR-0015" in text and "needs_review" in text and "concept 1 hook: banned phrase" in text and "revise it" in text


def test_provider_health_never_discovers_a_non_chat_or_proven_dead_model_again():
    from contentintel.ai import provider_health as ph
    assert not ph.is_chat_model_id("Qwen3-Embedding-8B") and not ph.is_chat_model_id("bge-reranker-v2") and not ph.is_chat_model_id("whisper-large-v3")
    assert ph.is_chat_model_id("Mistral-Small-3.2-24B-Instruct-2506") and ph.is_chat_model_id("openrouter/free")
    src = Path("contentintel/ai/provider_health.py").read_text(encoding="utf-8")
    assert "is_chat_model_id(i) and f\"{pid}/{i}\" not in set(dead_ids)" in src and "not is_chat_model_id(k[1])" in src
    assert 'dead_ids=_dead_ids' in Path("contentintel/ai/commands.py").read_text(encoding="utf-8")


def test_acceptance_names_the_secrets_in_use_by_name_only_and_classifies_a_skip():
    from contentintel import acceptance as A
    out = A.format_results([{"source": "instagram", "route": "apify", "action": "x", "status": "skipped", "code": "", "detail": "Apify monthly cap reached (1929 of 1900)", "items": 0, "elapsed_ms": 0}],
                           {"YOUTUBE_API_KEY": "SECRETYT", "JINA_API_KEY": "SECRETJ", "PIXABAY_API_KEY": ""})
    assert "YOUTUBE_API_KEY SET" in out and "JINA_API_KEY SET" in out and "PIXABAY_API_KEY NOT SET" in out and "SECRETYT" not in out and "SECRETJ" not in out
    assert "META_AD_LIBRARY_TOKEN: closed for good" in out and "why skipped and who acts: QUOTA" in out
    assert "why skipped" not in A.format_results([{"source": "a", "route": "b", "action": "c", "status": "skipped", "code": "", "detail": "OpenCLI cannot run here", "items": 0, "elapsed_ms": 0}], {})


def test_the_offer_attempt_log_names_the_jina_key_by_name_only(monkeypatch):
    from contentintel import offers as O
    monkeypatch.setenv("JINA_API_KEY", "SECRETJ")
    r = O.RouteReader(lambda *a, **k: None) if hasattr(O, "RouteReader") else None
    line = r.lines()[0]
    assert "JINA_API_KEY is SET" in line and "SECRETJ" not in line
    monkeypatch.delenv("JINA_API_KEY")
    assert "JINA_API_KEY is NOT SET" in r.lines()[0]


def test_a_reviews_save_keeps_the_record_of_the_one_time_counter_correction():
    from contentintel import reviews as R

    class Store:
        def __init__(self):
            self.x = {"reviews": [], "counters_corrected": {"at": "2026-12-11", "was": {"a": 1}, "now": {"a": 2}}}

        def read_extra(self, slug, name):
            return self.x

        def write_extra(self, slug, name, data):
            self.x = data
    st = Store()
    R.save(st, "duderobe", [R.make_review("Great robe, really soft and warm.", rating=5, reviewer="A", date="2026-12-01")], "2026-12-14")
    assert st.x["counters_corrected"]["at"] == "2026-12-11" and st.x["count"] == 1
    fresh = Store()
    fresh.x = {"reviews": []}
    R.save(fresh, "duderobe", [], "2026-12-14")
    assert "counters_corrected" not in fresh.x


def test_the_brief_and_the_cli_use_the_variety_rule_and_the_own_lanes():
    src = Path("contentintel/brief.py").read_text(encoding="utf-8")
    assert "notes.extend(enforce_variety(brief, stored_reviews, quotes_used_before(store.list_briefs(brand.slug)" in src
    assert 'SR.for_job(claude, "brief_revise" if revise else "brief")' in src
    cli = Path("contentintel/cli.py").read_text(encoding="utf-8")
    assert "analyze=lambda: _voice_analyze_client(args, store))" in cli and 'client.for_job("voice_analyze")' in cli
    assert "judge=lambda: _seed_judge_client(args, store), analyze=" in cli                                       # the seed judge keeps its own lane
    assert "analyze or judge" in Path("contentintel/research_tools.py").read_text(encoding="utf-8")
