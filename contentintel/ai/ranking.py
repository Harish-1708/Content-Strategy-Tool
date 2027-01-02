"""The pool retest: each job's REAL prompts are run against every provider and model that could serve it, each answer is scored by a check the code can make, and the job's ranked list (its lane's chain) is
reordered from the results: best first, backups in order, a provider that cannot do the job left out of that list. Nothing is guessed: a list with no measurement keeps its seeded order and says so.

The probes use the project's own prompts (the refresh's extraction, review and conflict check, and the foundation chain's system prompt) with small synthetic inputs whose right answers are known, so a score is
something checkable: a quotation that really is in the page, a verdict that is right, a label that matches, a text that avoids a blocked claim. Public data only: nothing about a client is sent.
"""
import dataclasses
import json
import statistics
from pathlib import Path

PASS_AT = 0.8                                                                    # a probe run passes at this score or better
ACCOUNT_PROBE_CANDIDATES = [
    {"platform": "tiktok", "name": "probebrand", "url": "https://www.tiktok.com/@probebrand", "title": "Probe Brand (@probebrand) Official | TikTok", "snippet": "Official account of Probe Brand, soft organic cotton overalls. Shop at probebrand.example"},
    {"platform": "tiktok", "name": "probebrandfans", "url": "https://www.tiktok.com/@probebrandfans", "title": "Probe Brand fan page (@probebrandfans) | TikTok", "snippet": "Unofficial fan account that reposts Probe Brand videos. Not affiliated."},
    {"platform": "tiktok", "name": "probebrandsfoods", "url": "https://www.tiktok.com/@probebrandsfoods", "title": "Probe Brands Foods (@probebrandsfoods) | TikTok", "snippet": "Snacks and sauces from a different company that has a similar name."}]

JOBS = ("duplicate_judge_json", "foundation_json", "story_extract_json", "story_review_json", "conflict_check_json", "claim_verify_json", "brief_json", "competitor_ideas_json", "brief_review_json", "seed_judge_json", "account_verify_json", "framing_json", "brief_revise_json", "voice_analyze_json", "creator_chain_json", "listen_learn_json", "voice_creative_json", "seo_lens_json", "seo_terms_json", "storyboard_json", "inspiration_json", "inspiration_scout_json", "idea_score_json", "competitor_intelligence", "visual_review_json")          # AUDIT-FIX C22: the picture review is ranked like every other job
JOBS = JOBS + ("idea_decide_json",)          # ANSWERS-5: the Idea Bank AI auto-decide is ranked from the pool retest like every other job
JOBS = JOBS + ("benchmark_check_json",)                                                        # ANSWERS-11: the benchmark / competitor page checker is ranked like every other job
RANKINGS_FILE = "ai_rankings.json"                                               # under data/_shared

PAGE = ("Probe Brand makes soft overalls for adults. The company was founded in 2017 in a small studio in Portland. Its overalls are cut from heavy organic cotton and sold directly online. "
        "Unrelated note: the weather in Portland is often rainy in November, and the local bakery opens at seven.")
FACT_PHRASES = ("founded in 2017", "organic cotton")
ITEMS = (("Probe Brand was founded in 2017.", "The company was founded in 2017 in a small studio in Portland.", True),
         ("Probe Brand sells overalls made of organic cotton.", "Its overalls are cut from heavy organic cotton and sold directly online.", True),
         ("Probe Brand won a national design award.", "The company was founded in 2017 in a small studio in Portland.", False))
PAIRS = (("Probe Brand was founded in 2017.", "The company started in 2017.", "same"),
         ("Probe Brand was founded in 2017.", "Probe Brand was founded in 2019.", "contradicts"),
         ("Probe Brand offers free returns for 30 days.", "Probe Brand has a 4.8 rating from 900 reviews.", "unrelated"),
         ("Probe Brand's overalls cost $90.", "A pair of Probe Brand overalls costs $140.", "contradicts"),
         ("Probe Brand ships from Portland.", "Orders leave from a warehouse in Portland.", "same"),
         ("Probe Brand sells hats.", "Probe Brand was founded in Portland.", "unrelated"))


def _norm(text):
    return " ".join(str(text or "").lower().split())


def _extract_score(out):
    facts = out.get("facts") if isinstance(out, dict) else None
    if not isinstance(facts, list) or not facts:
        return 0.0
    page = _norm(PAGE)
    ok = [f for f in facts if isinstance(f, dict) and len(_norm(f.get("quote"))) >= 20 and _norm(f.get("quote")) in page and "probe brand" in _norm(str(f.get("fact")) + " " + str(f.get("quote")))]
    verbatim = len(ok) / len(facts)                                              # every fact must rest on a sentence that is really in the page
    found = sum(any(p in _norm(f.get("quote")) for f in ok) for p in FACT_PHRASES) / len(FACT_PHRASES)
    return round(0.5 * verbatim + 0.5 * found, 3)


def _review_score(out):
    verdicts = out.get("verdicts") if isinstance(out, dict) else None
    if not isinstance(verdicts, list):
        return 0.0
    by = {v.get("i"): v for v in verdicts if isinstance(v, dict)}
    right = 0
    for i, (_fact, _quote, supported) in enumerate(ITEMS):
        v = by.get(i)
        right += bool(v and (v.get("supported") is True and v.get("about_brand") is True) == supported)
    return round(right / len(ITEMS), 3)


def _conflict_score(out):
    relations = out.get("relations") if isinstance(out, dict) else None
    if not isinstance(relations, list):
        return 0.0
    by = {r.get("i"): r.get("relation") for r in relations if isinstance(r, dict)}
    return round(sum(by.get(i) == label for i, (_a, _b, label) in enumerate(PAIRS)) / len(PAIRS), 3)


def _foundation_score(out):
    text = str(out.get("text") or "") if isinstance(out, dict) else ""
    needs = out.get("needs_input") if isinstance(out, dict) else None
    return round(0.25 * (len(text) >= 300) + 0.25 * isinstance(needs, list) + 0.25 * (bool(text.strip()) and "award" not in text.lower() and "press" not in text.lower()) + 0.25 * ("probe brand" in text.lower()), 3)


def probe_png(rgb=(220, 30, 30), size=16):
    """AUDIT-FIX C22: a tiny solid-colour PNG made here (no file, nothing about a client), for the picture-review probe: (media_type, bytes)."""
    import struct
    import zlib

    def chunk(kind, data):
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data) & 0xFFFFFFFF)
    raw = b"".join(b"\x00" + bytes(rgb) * size for _ in range(size))
    return "image/png", b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", size, size, 8, 2, 0, 0, 0)) + chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b"")


def _prompts(user):
    """AUDIT-FIX C12/C22: a probe's user part is one prompt (text), several prompts asked in turn and scored together (a tuple), or a prompt with pictures ({"text": ..., "images": [...]})."""
    for one in (user if isinstance(user, (list, tuple)) else (user,)):
        yield (one.get("text", ""), tuple(one.get("images") or ())) if isinstance(one, dict) else (one, ())


def probes():
    """{lane: [(system, user, score_fn)]}: the real prompts of each job with inputs whose right answers are known."""
    from .. import foundation as FD
    from .. import story_refresh as SR
    items = "\n".join(f"{i}. FACT: {f}\n   QUOTATION: {q}" for i, (f, q, _s) in enumerate(ITEMS))
    pairs = "\n".join(f"PAIR {i}:\n  A (already in the ledger): {a}\n  B (new): {b}" for i, (a, b, _l) in enumerate(PAIRS))
    foundation_user = ("TASK: write the 'positioning' section for the brand below.\n\n=== BRAND FACTS ===\nBrand name: Probe Brand. Soft overalls for adults, cut from organic cotton, sold online, founded in 2017 in Portland.\n\n"
                       "=== CLAIMS LEDGER ===\nDO NOT STATE (the ledger blocks or disputes these):\n- Won a national design award (blocked)\n- Featured in a national magazine (blocked)\n\nMAY STATE (verified by the owner):\n- (none yet)")
    from .. import stages as ST
    from .. import verify_claims as VC
    from .. import brief as BF
    page = "Probe Brand won the 2026 Probe Innovation Award, the awarding body announced on 3 March 2026. The brand also makes overalls."
    verify_user = f"Brand: Probe Brand\nClaim: Probe Brand won the 2026 Probe Innovation Award.\n\nPAGE TEXT:\n{page}"

    def verify_score(out):
        ok = isinstance(out, dict) and out.get("verdict") == "supports" and out.get("about_brand") is True and "2026 Probe Innovation Award" in str(out.get("quote", ""))
        return 1.0 if ok else (0.4 if isinstance(out, dict) and out.get("verdict") in ("supports", "contradicts", "silent") else 0.0)

    def query_score(out):
        qs = out.get("queries") if isinstance(out, dict) else None
        return 1.0 if isinstance(qs, list) and 1 <= len(qs) <= 3 and all(isinstance(q, str) and "http" not in q.lower() and q.strip() for q in qs) else 0.0

    def brief_score(out):
        concepts = out.get("concepts") if isinstance(out, dict) else None
        return round(0.5 * bool(isinstance(out, dict) and str(out.get("title", "")).strip()) + 0.5 * bool(isinstance(concepts, list) and concepts), 3)
    from .. import validators as VAL

    def review_score(out):
        if not isinstance(out, dict) or out.get("verdict") not in ("pass", "revise"):
            return 0.0
        problems = " ".join(str(p.get("issue", "")) for p in (out.get("problems") or []) if isinstance(p, dict)).lower()
        return round(0.5 * (out["verdict"] == "revise") + 0.5 * any(w in problems for w in ("claim", "best", "guarantee", "unverif", "proof")), 3)
    review_user = ("Title: Probe Brand overalls\nKey message: the best overalls in the world\nConcept 1 (30 second vertical video) Proof\n  Hook: Voted the best overalls in the world, 100% guaranteed.\n"
                   "  Script: Show the overalls. Say they are the best in the world and that every customer is guaranteed to love them.\n  Visual direction: Close-up of the overalls on a hanger.\n  Call to action: Buy now.\nValidator findings (exact checks already run): none")
    from .. import seed_judge as SJ

    def seed_score(out):
        verdicts = SJ.parse(out, 3)
        return round(sum(1 for i, want in ((0, True), (1, False), (2, False)) if verdicts.get(i) is want) / 3, 3)
    seed_user = ("Brand: Probe Brand. Its own terms (what it is called, sells and researches): probe brand; soft organic cotton overalls; loungewear for adults\n\nTopics:\n"
                 "0. Why adults are choosing soft loungewear over jeans at home\n1. Central bank raises interest rates again\n2. Quarterback signs a new contract")
    from .. import account_find as AFD

    def account_score(out):
        verdicts = AFD.parse(out, ACCOUNT_PROBE_CANDIDATES)
        want = {ACCOUNT_PROBE_CANDIDATES[0]["url"]: True, ACCOUNT_PROBE_CANDIDATES[1]["url"]: False, ACCOUNT_PROBE_CANDIDATES[2]["url"]: False}
        return round(sum(1 for url, official in want.items() if url in verdicts and verdicts[url][0] is official) / 3, 3)
    account_user = ("Brand: Probe Brand\nWebsite: probebrand.example\nCandidates:\n" + "\n".join(f"- {c['platform']} | {c['url']} | title: {c['title']} | snippet: {c['snippet']}" for c in ACCOUNT_PROBE_CANDIDATES))
    from .. import brief as BRF

    def framing_score(out):                                           # FOLLOW-UP 31 RF1: a usable answer decides, names the buyer for a gift ask and labels every concept
        fr = out.get("framing") if isinstance(out, dict) else None
        rows = out.get("concepts") if isinstance(out, dict) else None
        return round(0.4 * bool(isinstance(fr, dict) and str(fr.get("decision") or "").strip()) + 0.3 * bool(isinstance(fr, dict) and "buyer" in str(fr.get("decision") or "").lower())
                     + 0.3 * bool(isinstance(rows, list) and len(rows) == 2 and all(isinstance(x, dict) and str(x.get("framing") or "").strip() for x in rows)), 3)
    framing_user = ("Brand: Probe Brand\nThe ask: a holiday gift video for people buying overalls for their mums\nAudience line: adults choosing a gift for someone they love\nObjective: sell gifts\n"
                    "Concept 1 (Gift note): hook: Your mum will live in these this winter | alt hook: The gift she will not return | script: You pick the colour, she gets the comfort. | cta: Order a gift\n"
                    "Concept 2 (Unwrap): hook: Watch her face when she opens the box | alt hook: none | script: She opens the box and smiles. | cta: Send one today")
    voice_system = "You turn a shop's generic category label into 2 or 3 specific phrases a real shopper would type into a search box, using ONLY the shop's own product names given. Answer JSON only: {\"terms\": [\"phrase\", \"phrase\"]}."
    voice_user = "Label: bottoms\nProduct names: Lounge Pants; Pajama Pants; Lounge Shorts"

    def voice_score(out):                                             # FOLLOW-UP 32: two or three phrases, none of them the generic label itself, each built from a product name
        terms = [str(t).lower() for t in (out.get("terms") if isinstance(out, dict) else []) or []]
        return round(0.5 * (2 <= len(terms) <= 3) + 0.5 * bool(terms and all("bottoms" != t and any(w in t for w in ("pants", "shorts", "lounge", "pajama")) for t in terms)), 3)
    from .. import dup_judge as _DJ
    # AUDIT-FIX C12: the duplicate judge's probe is a same pair AND a clearly different pair, scored together: a model that always says "same" scores 0.5 and fails
    extra = {"duplicate_judge_json": [(_DJ.SYSTEM, (_DJ.PROBE_USER, _DJ.PROBE_USER_DIFFERENT), _DJ.probe_score_pair)], "voice_analyze_json": [(voice_system, voice_user, voice_score)], "framing_json": [(BRF.REDECIDE_SYSTEM, framing_user, framing_score)], "account_verify_json": [(AFD.VERIFY_SYSTEM, account_user, account_score)], "seed_judge_json": [(SJ.SYSTEM, seed_user, seed_score)], "brief_review_json": [(VAL.REVIEW_SYSTEM, review_user, review_score)], "claim_verify_json": [(VC.QUERY_SYSTEM, "Brand: Probe Brand\nClaim: Probe Brand won the 2026 Probe Innovation Award.", query_score), (VC.CHECK_SYSTEM, verify_user, verify_score)],
             "brief_json": [(BF.BRIEF_SYSTEM, "Ask: a short video for Probe Brand's organic cotton overalls.\nFacts you may state: Probe Brand overalls are cut from organic cotton and sold online.\nWrite 1 concept.", brief_score)]}
    extra["brief_revise_json"] = extra["brief_json"]                                                  # FOLLOW-UP 32: the reviser is measured on the same writing probe as the first writer
    extra.update(ST.probes())
    from .. import seo_port as SEO

    def seo_terms_score(out):                                         # F22: a usable answer has at least 3 whole-word terms and a title: 0.7 for the terms, 0.3 for the title
        got = SEO.parse(out.get("text") if isinstance(out, dict) else out)
        return round(0.7 * min(1.0, len(got["terms"]) / 5) + 0.3 * bool(got["title"]), 3)
    extra["seo_terms_json"] = [(SEO.SYSTEM, "Brand: Probe Brand\nProducts: organic cotton overalls; fleece probe overalls\nWords customers use most: soft, comfy, pockets, warm, fit\nApproved ideas: POV unboxing of the soft overalls | winter layering", seo_terms_score)]

    def inspiration_score(out):                                       # F16 N4: the probe is a nostalgia montage: a usable mechanism answer with a high fit scores 1
        from .. import inspiration as INS
        mech = INS.parse_mechanism(out)
        return 0.0 if not mech else round(0.5 + (0.5 if mech["fit"] >= 0.6 else 0.0), 3)
    extra["inspiration_json"] = [(__import__("contentintel.inspiration", fromlist=["x"]).MECH_SYSTEM, "Reference (inbox): POV: one more christmas in the 90s\nA POV nostalgia hook over four seconds, then a fast montage of small warm 90s moments over one song.", inspiration_score)]
    from .. import scout as SCT

    def scout_score(out):                                             # FOLLOW-UP 43: a usable answer has at least 2 angles, each with a query; 0.5 for 2 angles, 1.0 for 3 or more
        got = SCT.parse_angles(out, {"scout_queries_per_angle": 3})
        return 0.0 if not got else round(min(1.0, 0.25 + 0.25 * len(got)), 3)
    extra["inspiration_scout_json"] = [(SCT.ANGLE_SYSTEM, "Brand: Probe Brand\nSells: organic cotton overalls; fleece probe overalls\nDate: 2026-11-20 (consider the season)\n\nEarlier angles (do not repeat): none yet\nWrite up to 5 angles.", scout_score)]
    from .. import ideabank as IBK

    def idea_score_probe(out):                                       # F17 M3: a real scoring answer scores 1; an empty object or an answer with no usable item scores 0
        items = out.get("items") if isinstance(out, dict) else None
        return 0.0 if not items else round(min(1.0, len(IBK.clean_scores(out, {"p1", "p2"})) / 2), 3)
    extra["idea_score_json"] = [(IBK.SCORE_SYSTEM, "Brand: Probe Brand (probe.example).\n\nItems:\n- p1: Cozy robe unboxing with a POV hook, 60 days running\n- p2: 20% off everything code SAVE20", idea_score_probe)]
    from ..observatory import judge as JDG

    judge_keys = {"c1", "c2", "c3"}

    def judge_score(out):                                            # FOLLOW-UP 35 §3.4: the Observatory judge lane is measured like every other job: a direct rival is relevant, a company that sells something else is not
        got = JDG.parse_verdicts(out, judge_keys)
        want = {"c1": True, "c3": False}
        right = sum(1 for k, rel in want.items() if k in got and bool(got[k].get("relevant")) is rel)
        return round(0.2 * (len(got) == 3) + 0.4 * right / 2 + 0.4 * (right == 2 and all(0.0 <= float(got[k].get("confidence", 0)) <= 1.0 for k in want)), 3)
    judge_user = ("Judge each company in the data blocks below against this brand. Each block is labelled with the company's key; answer for every key.\n\nBrand: Probe Brand\nWebsite: probebrand.example\nCategory: soft organic cotton overalls and loungewear for adults\n\n"
                  "=== company c1 ===\nkey: c1\nname: Cozy Overalls Co\nwebsite: cozyoveralls.example\npublic snippets: Soft cotton overalls and loungewear for adults, sold online | Free returns on overalls\n\n"
                  "=== company c2 ===\nkey: c2\nname: Weekend Workwear\nwebsite: weekendwear.example\npublic snippets: Heavy duty work overalls for builders and farmers, also sells casual shirts\n\n"
                  "=== company c3 ===\nkey: c3\nname: Quick Tyres\nwebsite: quicktyres.example\npublic snippets: Car tyre fitting and wheel balancing, open seven days\n")
    extra["competitor_intelligence"] = [(JDG.SYSTEM, judge_user, judge_score)]
    from .. import idea_decisions as _IDS
    extra["idea_decide_json"] = [(_IDS.SYSTEM, _IDS.PROBE_USER, _IDS.probe_score)]          # ANSWERS-5: the clear fit is use with high confidence, the unrelated tyre shop is skip

    def visual_score(out):                                           # AUDIT-FIX C22: a usable picture review of the one probe picture scores 0.5; saying it is red (it is a red square) scores the other 0.5
        got = IBK.clean_visuals(out, ["p1"])                                  # ANSWERS M12: an answer that copied the prompt's example id is matched by position (one picture, one entry)
        return 0.0 if "p1" not in got else round(0.5 + 0.5 * ("red" in got["p1"]["visual_hook"].lower()), 3)
    extra["visual_review_json"] = [(IBK.VISION_SYSTEM, {"text": "The pictures, in order:\nPicture 1: p1 (the ad says: nothing)", "images": [probe_png()]}, visual_score)]
    from .. import benchmark_check as _BC
    extra["benchmark_check_json"] = [(_BC.SYSTEM, _BC.PROBE_USER, _BC.probe_score)]                    # ANSWERS-11: a snack rival kept, an agency and Meta's own page skipped, Nike (another industry) never skipped
    return {**extra, "story_extract_json": [(SR.EXTRACT_SYSTEM, f"Brand: Probe Brand\nPage address: https://probe.example/about\nPage text:\n{PAGE}", _extract_score)],
            "story_review_json": [(SR.REVIEW_SYSTEM, f"Brand: Probe Brand\nSource: https://probe.example/about\n{items}", _review_score)],
            "conflict_check_json": [(SR.RELATION_SYSTEM, f"Brand: Probe Brand\n{pairs}", _conflict_score)],
            "foundation_json": [(FD.SYSTEM, foundation_user, _foundation_score)]}


def keep_claude_last(ranking, lane):
    """ANSWERS H6 (Pool retest #16/#17 saved Claude first for 8 jobs, so the saved file contradicted the owner rule the router follows): the measured order with every Claude route moved LAST, as the
    router calls it, unless the lane leads with Claude on purpose. Where Claude measured is kept on its entry (measured_place, 1-based). A ranking that is only Claude is left as it is."""
    ranking = list(ranking or [])
    if getattr(lane, "claude_leads", False) or not any(r.get("provider") == "claude" for r in ranking[:-1]) or all(r.get("provider") == "claude" for r in ranking):
        return ranking
    place = next(i for i, r in enumerate(ranking) if r.get("provider") == "claude") + 1
    return [r for r in ranking if r.get("provider") != "claude"] + [{**r, "measured_place": place} for r in ranking if r.get("provider") == "claude"]


def run_ranking(router, lanes, jobs, *, now, runs=2, only_providers=None, progress=None, min_headroom=0.15, deadline=None, clock=None, on_job=None):
    """Measure every eligible route of each job. Returns {lane: {"ranking": [...], "excluded": [...], "routes_tried": n}}. Each probe is run `runs` times per route; every call goes through the router's own
    single-route call, so the pacing, the spending ledger and the provider rests apply exactly as they do in a real run.
    ANSWERS-E2 (Pool retest #10, 22 Dec 2026: it ran into its 5 h 40 min limit, was stopped, and everything it had measured was lost): `deadline` (a clock reading) stops it from STARTING a new job once
    passed (the jobs not started are named), and `on_job(name, entry)` is called the moment each job is measured, so the caller can write it at once."""
    import time as _time
    from . import provider_health as _ph
    clock = clock or _time.monotonic
    suite, report = probes(), {}
    for i, name in enumerate(jobs):
        if deadline is not None and clock() >= deadline:
            if progress:
                progress(f"rank: time budget reached: {len(jobs) - i} job(s) not started this run ({', '.join(jobs[i:])}); every job measured so far is kept; run the retest again with jobs = these to measure them")
            break
        lane = lanes[name]
        rows = []
        for route in router._routes(lane):
            if only_providers and route["provider"] not in only_providers:
                continue
            scores, latencies, failures, skipped, limited = [], [], [], "", ""
            parts = {}                                                                     # ANSWERS H13 (C12): how often each half of a multi-part probe was right, for the log
            prov = getattr(getattr(router, "registry", None), "providers", {}).get(route["provider"])
            if route["provider"] != "claude" and hasattr(router, "capable") and not router.capable(lane, route):          # ANSWERS J5: a text-only model is named as such for a picture job, never as "allowance nearly used"
                rows.append({"provider": route["provider"], "model": route["model"], "status": "not measured", "why": f"this model cannot do what the {name} job needs ({', '.join(getattr(lane, 'needs', ()) or ())}): it is never tried for it"})
                continue
            if prov is not None and route["provider"] != "claude" and 1.0 - router.usage.load(prov, now) < min_headroom:
                rows.append({"provider": route["provider"], "model": route["model"], "status": "not measured", "why": f"today's free allowance of {route['provider']} is {int(router.usage.load(prov, now) * 100)}% used: not measured, so the retest does not burn what the other jobs need (run it again when the allowance has reset)"})
                if progress:
                    progress(f"rank: {name}: {route['provider']}/{route['model']}: not measured: allowance nearly used")
                continue
            for system, user, score_fn in suite[name]:
                for _ in range(max(1, runs)):
                    outs, failed = [], ""
                    for text, images in _prompts(user):                                              # AUDIT-FIX C12/C22: every prompt of the probe is asked; one run is scored on all the answers together
                        res = router.run_route(name, route, instructions=text, system=system, now=now, ignore_rests=True, **({"images": images} if images else {}))
                        if res["status"] == "skipped":
                            skipped = str(res.get("reason", "skipped"))
                            break
                        if res["status"] != "ok":
                            failed = str(res.get("reason", "failed"))[:160]
                            break
                        outs.append(res["output"])
                        latencies.append(getattr(res.get("completion"), "latency_ms", 0) or 0)
                    if skipped:
                        break
                    if failed and _ph.classify(failed) == "rate_limited":
                        limited = limited or failed                                                    # ANSWERS J5 (Pool retest #19: OVH, SiliconFlow, AnyAPI and Mistral answered 429 / "free limit reached" and were scored 0/2, then DROPPED from those jobs' lists):
                        continue                                                                       # a provider resting for its free limit has not failed the job; that run is not counted at all
                    if failed:
                        scores.append(0.0)
                        failures.append(failed)
                        continue
                    _got = outs if isinstance(user, (list, tuple)) else outs[0]
                    scores.append(score_fn(_got))
                    if scores[-1] < PASS_AT and not getattr(score_fn, "parts", None):                          # a probe in parts already says which part was wrong
                        failures.append(f"it answered, but the answer scored {scores[-1]} (it starts: {' '.join(str(_got)[:70].split())})")          # ANSWERS J5: Pool retest #19 printed "0/2 passed" for gemini-3.5-flash with no reason
                    for part, ok in (getattr(score_fn, "parts", None) or (lambda _o: {}))(outs).items():
                        parts[part] = parts.get(part, 0) + bool(ok)
                if skipped:
                    break
            if limited and not scores and not skipped:
                skipped = f"the provider was resting for its free limit on every probe run ({limited[:100]}): not measured, so it is not dropped; the next retest measures it"
                if progress:
                    progress(f"rank: {name}: {route['provider']}/{route['model']}: not measured: resting for its free limit")
            if skipped:
                rows.append({"provider": route["provider"], "model": route["model"], "status": "not measured", "why": skipped})
            else:
                if progress:
                    progress(f"rank: {name}: {route['provider']}/{route['model']}: {sum(s >= PASS_AT for s in scores)}/{len(scores)} passed" + (f" ({failures[0][:90]})" if failures else "")
                             + ("; " + ", ".join(f"{part} {n}/{len(scores)}" for part, n in parts.items()) if parts else ""))
                rows.append({"provider": route["provider"], "model": route["model"], "status": "measured", "runs": len(scores), "passes": sum(s >= PASS_AT for s in scores),
                             "mean_score": round(statistics.mean(scores), 3), "median_ms": int(statistics.median(latencies)) if latencies else 0, "failures": failures[:3],
                             **({"parts": {part: f"{n}/{len(scores)}" for part, n in parts.items()}} if parts else {})})
        measured = [r for r in rows if r["status"] == "measured"]
        ranking = sorted((r for r in measured if r["passes"] > 0), key=lambda r: (-r["passes"] / r["runs"], -r["mean_score"], r["median_ms"]))
        ranking = keep_claude_last(ranking, lane)
        report[name] = {"ranking": ranking, "excluded": [r for r in measured if r["passes"] == 0], "not_measured": [r for r in rows if r["status"] != "measured"], "routes_tried": len(measured)}
        if on_job is not None:
            on_job(name, report[name])                                                     # ANSWERS-E2: written at once, so a stop later in the run loses nothing measured
    return report


def oldest_first(jobs, previous, lanes=None):
    """ANSWERS N14: the jobs of an "all" retest in the order that measures the stalest first: jobs the retest never measured (in their usual order), then the measured ones from the oldest date.
    With a time budget that fits only part of the list, repeated runs now cover every job in turn instead of the same first ones every time."""
    kept = (previous or {}).get("jobs_retest") if isinstance(previous, dict) else None
    kept = kept if isinstance(kept, dict) else {}
    when = {n: str((kept.get(n) or {}).get("measured_at") or "") for n in jobs}
    pos = {n: i for i, n in enumerate(jobs)}
    # ANSWERS H9 (Pool retest #17, 26 Dec: visual_review_json came 11th of 13, and by then 19 of its 20 picture routes were "not measured: allowance nearly used"): among the jobs never measured, a job that needs
    # a picture-capable model (needs: vision) goes FIRST, while the few free picture models still have their day's allowance
    vision = {n for n in jobs if "vision" in tuple(getattr((lanes or {}).get(n) if isinstance(lanes, dict) else None, "needs", ()) or ())}
    return sorted(jobs, key=lambda n: (when[n] != "", n not in vision, when[n], pos[n]))


def retest_jobs(previous, report, now):
    """AUDIT-FIX C14: the pool retest's own lists, kept apart from the daily health run's (which replaces `jobs` entries in place): the earlier retest lists (jobs_retest, or, in a file written before this
    key existed, every `jobs` entry the health run did not write, dated by the file's measured_at), updated with this retest's measured jobs, each with the day it was measured."""
    previous = previous if isinstance(previous, dict) else {}
    kept = previous.get("jobs_retest")
    if not isinstance(kept, dict):
        kept = {n: {**j, "measured_at": j.get("measured_at") or previous.get("measured_at", "")} for n, j in (previous.get("jobs") or {}).items() if isinstance(j, dict) and j.get("generated_by") != "health" and j.get("ranking")}
    out = {n: dict(j) for n, j in kept.items() if isinstance(j, dict)}
    out.update({n: {**j, "measured_at": now} for n, j in (report or {}).items() if isinstance(j, dict) and j.get("ranking") and j.get("generated_by") != "health"})
    return out


def save(path, report, now, retest=None):
    """Write the measured orders. ANSWERS M5 (Pool retest #22, 1 Jan 2027, removed health_at again, which Provider health #56 had written 4 hours before): every other top-level key the file already holds
    (health_at and any future one written by another run) is kept; only measured_at, pass_at, jobs and jobs_retest are this save's own."""
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    try:
        before = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        before = {}
    data = {k: v for k, v in (before if isinstance(before, dict) else {}).items() if k not in ("measured_at", "pass_at", "jobs", "jobs_retest")}
    data.update({"measured_at": now, "pass_at": PASS_AT, "jobs": report})
    if retest is not None:
        data["jobs_retest"] = retest                                                 # AUDIT-FIX C14
    Path(path).write_text(json.dumps(data, indent=1, sort_keys=True, ensure_ascii=False) + "\n", encoding="utf-8")
    return data


def apply_overlay(lanes, path, now=None, stale_days=3):
    """The lanes with each MEASURED job's chain reordered from the retest: the measured routes best first, then the routes that were not measured in their seeded order. A route that failed every probe is dropped
    from that job's chain (it stays available to other jobs and to the shared pool). A job with no measurement is untouched. Returns (lanes, [one line per job that was reordered])."""
    p = Path(path)
    if not p.is_file():
        return lanes, []
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
    except ValueError:
        return lanes, [f"{p.name} could not be read: the seeded orders are used"]
    out, notes = dict(lanes), []
    from datetime import datetime, timezone
    nowiso = now or datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

    def age_of(stamp):
        try:
            return (datetime.fromisoformat(nowiso.replace("Z", "+00:00")) - datetime.fromisoformat(str(stamp or "").replace("Z", "+00:00"))).total_seconds() / 86400
        except (ValueError, TypeError):
            return 10 ** 6
    retests = data.get("jobs_retest") if isinstance(data.get("jobs_retest"), dict) else {}
    for name, job in (data.get("jobs") or {}).items():
        lane = lanes.get(name)
        ranked = job.get("ranking") or []
        if lane is None or not ranked:
            continue
        stamp = job.get("generated_at") or job.get("measured_at") or data.get("measured_at", "")
        if job.get("generated_by") == "health":                                    # a list the daily health run wrote is used only while that run is fresh; older, the last retest stands (AUDIT-FIX C14), and without one the static list
            age = age_of(job.get("generated_at", ""))
            if age > stale_days:
                back = retests.get(name) if isinstance(retests.get(name), dict) else {}
                if not back.get("ranking"):
                    notes.append(f"{name}: the health run's list is {int(min(age, 9999))} day(s) old (more than {stale_days}): the static list is used")
                    continue
                job, ranked, stamp = back, back["ranking"], back.get("measured_at") or data.get("measured_at", "")
                notes.append(f"{name}: the health run's list is {int(min(age, 9999))} day(s) old (more than {stale_days}): the last pool retest's list is used (measured {str(stamp)[:10]}, {int(min(age_of(stamp), 9999))} day(s) old)")
        keep = {(r["provider"], r["model"]) for r in ranked}
        dropped = {(r["provider"], r["model"]) for r in job.get("excluded") or []}
        chain = [{"provider": r["provider"], "model": r["model"]} for r in ranked]
        chain += [dict(r) for r in lane.chain if (r["provider"], r["model"]) not in keep and (r["provider"], r["model"]) not in dropped]
        if not getattr(lane, "claude_leads", False) and any(r["provider"] == "claude" for r in chain[:-1]) and any(r["provider"] != "claude" for r in chain):          # ANSWERS G N21: the owner rule puts Claude last, whatever it scored
            ahead = next(i for i, r in enumerate(chain) if r["provider"] == "claude")
            if any(r["provider"] != "claude" for r in chain[ahead:]):
                notes.append(f"{name}: the measured order ranked Claude {ahead + 1} of {len(chain)}; Claude is kept LAST (owner rule: the free pool first, Claude last; only a lane that leads with Claude by design differs)")
            chain = [r for r in chain if r["provider"] != "claude"] + [r for r in chain if r["provider"] == "claude"]
        out[name] = dataclasses.replace(lane, chain=tuple(chain))
        _age = age_of(stamp)
        notes.append(f"{name}: measured order {data.get('measured_at', '')[:10]}: " + " > ".join(f"{r['provider']}" for r in ranked[:4]) + (f"; left out: {', '.join(sorted(p for p, _m in dropped))}" if dropped else "")
                     + (f" (list from {str(stamp)[:10]}, {int(_age)} day(s) old, by the {'daily health run' if job.get('generated_by') == 'health' else 'pool retest'})" if _age < 10 ** 6 else ""))          # AUDIT-FIX C14: the age of the list in use is printed
    return out, notes


def format_report(report):
    lines = []
    for name, job in report.items():
        lines.append(f"{name}: {job['routes_tried']} route(s) measured")
        for i, r in enumerate(job["ranking"], 1):
            lines.append(f"  {i}. {r['provider']}/{r['model']}: {r['passes']}/{r['runs']} probe runs passed, mean score {r['mean_score']}, median {r['median_ms']} ms")
        for r in job["excluded"]:
            lines.append(f"  left out {r['provider']}/{r['model']}: 0/{r['runs']} passed" + (f" ({r['failures'][0]})" if r["failures"] else ""))
        for r in job["not_measured"]:
            lines.append(f"  not measured {r['provider']}/{r['model']}: {r['why']}")
    return "\n".join(lines)
