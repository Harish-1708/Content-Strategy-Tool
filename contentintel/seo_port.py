"""F22: the SEO port (the claude-seo way of working, built into this tool): it writes the brand's SEO TERMS and a TITLE for the brief itself.

What it does, in plain words:
  * every time a brief is written, it checks how old the brand's SEO terms are. Older than the cadence (14 days) or none yet: it asks the SEO lane (ai_lanes.yaml, seo_terms_json) for fresh ones, from the
    brand's own material only (the product names, the words customers use in their reviews, the titles of the approved ideas). Nothing is invented from outside the brand.
  * the terms go in AUTOMATICALLY (auto-approved: nobody has to click anything), into the brief's writer prompt and onto the saved brief (`seo`: terms + title + where they came from).
  * a person can change them later: put the wanted terms (and title) in data/<brand>/extras/seo_terms_edit.json; that file always wins and the automatic refresh never overwrites it.
  * the lane is ranked best first (the live pool ranking), the free pool first and Claude only as the LAST route, like every AI job here.

No search-volume or ranking number is ever used: none is measured (Search Console and GA4 are not connected).
"""
import json
import re
from collections import Counter

LANE = "seo_terms_json"
JOB = "seo_terms"
CADENCE_DAYS = 14
MAX_TERMS = 12
EXTRA, EDIT_EXTRA = "seo_terms", "seo_terms_edit"
SYSTEM = ("You write SEO keyword terms and one page title for a brand's short-video and social content. Use ONLY the brand material given: its products, the words its customers use, its ideas. "
          "Give no search-volume, ranking or traffic number. Reply as JSON {\"text\": \"keywords: term one, term two, ...\\ntitle: ...\\nwhy: one sentence\"}: 6 to 12 keywords of one to four words each, "
          "lower case, no brand-name stuffing, no claim about the product that the material does not make; the title at most 70 characters.")
_STOP = set("the a an and or of to in on for with is are was it this that i my me we you they them have has had be been very so just not but at as by from its our your their will would can could "
            "really great love loved like good one all too more than when what which also them these those there here out up if about get got after before then than into over only much".split())


def _words(text):
    return [w for w in re.findall(r"[a-z][a-z'-]{2,}", str(text or "").lower()) if w not in _STOP]


def gather(brand_name, products, reviews, items, limit_reviews=12):
    """The brand material the lane may use: (text, counts). Product names, the commonest words in the stored reviews, the titles of the approved ideas."""
    names = sorted({re.sub(r"[-_]+", " ", str(p)).strip() for p in products if str(p).strip()})[:25]
    common = [w for w, _n in Counter(w for r in reviews or [] for w in set(_words(r.get("body", "")))).most_common(limit_reviews)]
    titles = [" ".join(str(i.get("title") or i.get("text") or i.get("summary") or "").split())[:90] for i in (items or [])][:10]
    titles = [t for t in titles if t]
    text = f"Brand: {brand_name}\nProducts: {'; '.join(names) or '(none)'}\nWords customers use most: {', '.join(common) or '(no reviews stored)'}\nApproved ideas: " + (" | ".join(titles) or "(none)")
    return text, {"products": len(names), "review_words": len(common), "ideas": len(titles)}


def parse(text):
    """{"terms": [...], "title": str, "why": str} from the lane's answer ("keywords: a, b, c" / "title: ..." / "why: ..."); terms are 1 to 4 whole words, lower case, no duplicates."""
    t = str(text or "")
    terms = []
    for line in re.findall(r"keywords?\s*:\s*([^\n]+)", t, re.I):
        for term in re.split(r"[,;]", line):
            term = " ".join(re.sub(r"[^a-z0-9' &-]", " ", term.lower()).split()).strip(" -&")
            if term and 1 <= len(term.split()) <= 4 and 2 < len(term) <= 40 and term not in terms:
                terms.append(term)
    title = next(iter(re.findall(r"title\s*:\s*([^\n]+)", t, re.I)), "")
    why = next(iter(re.findall(r"why\s*:\s*([^\n]+)", t, re.I)), "")
    return {"terms": terms[:MAX_TERMS], "title": " ".join(title.split()).strip(' "')[:70], "why": " ".join(why.split())[:240]}


def _age_days(then, now):
    from datetime import datetime
    try:
        a = datetime.fromisoformat(str(then).replace("Z", "+00:00"))
        b = datetime.fromisoformat(str(now).replace("Z", "+00:00"))
        return max(0, (b - a).days)
    except (ValueError, TypeError):
        return None


def load(store, slug):
    """The terms in force for a brand: {terms, title, made_at, source, model, edited_by_human} or {} when there are none. A person's edit file wins over the automatic ones."""
    edit = (store.read_extra(slug, EDIT_EXTRA) or {}) if hasattr(store, "read_extra") else {}
    auto = (store.read_extra(slug, EXTRA) or {}) if hasattr(store, "read_extra") else {}
    eterms = [" ".join(str(t).lower().split()) for t in (edit.get("terms") or []) if str(t).strip()]
    if eterms:
        return {"terms": eterms, "title": str(edit.get("title") or auto.get("title") or "")[:70], "made_at": edit.get("edited_at") or auto.get("made_at") or "", "source": "edited by a person (seo_terms_edit.json)",
                "model": "", "edited_by_human": True}
    return dict(auto, edited_by_human=False) if auto.get("terms") else {}


def ensure(store, slug, client, *, material, now, force=False, cadence=CADENCE_DAYS):
    """(info, note): the terms in force, refreshed first when they are missing or older than the cadence. `client` asks the SEO lane (json_task); None or a failure keeps the terms there are and says why.
    The edit file is never touched and, while it holds terms, nothing is asked."""
    cur = load(store, slug)
    if cur.get("edited_by_human"):
        return cur, f"SEO terms: a person's edited terms are in use ({len(cur['terms'])}); the automatic refresh leaves them alone"
    age = _age_days(cur.get("made_at"), now) if cur else None
    if cur and not force and age is not None and age <= cadence:
        return cur, f"SEO terms: fresh ({age} day(s) old, cadence {cadence}); {len(cur['terms'])} term(s) from {cur.get('model') or cur.get('source')}"
    if client is None:
        return cur, "SEO terms: due for a refresh but no AI client is available in this run" + (f"; the {age}-day-old terms stay in use" if cur else "; none are saved yet")
    try:
        got = client.json_task(SYSTEM, material, 600)
    except Exception as exc:                                                         # noqa: BLE001  the brief goes on with what there is
        return cur, f"SEO terms: the SEO lane could not answer ({type(exc).__name__}: {str(exc)[:160]})" + ("; the older terms stay in use" if cur else "; none are saved yet")
    parsed = parse((got or {}).get("text") if isinstance(got, dict) else got)
    if len(parsed["terms"]) < 3:
        return cur, "SEO terms: the SEO lane's answer held fewer than 3 usable terms, so nothing was saved" + ("; the older terms stay in use" if cur else "")
    model = getattr(client, "last_route", "") or "the SEO lane (ai_lanes.yaml seo_terms_json)"
    info = {"terms": parsed["terms"], "title": parsed["title"], "why": parsed["why"], "made_at": now, "source": "seo port (auto-approved)", "model": model}
    store.write_extra(slug, EXTRA, dict(info, note="written by the SEO port; to change them put your own terms in seo_terms_edit.json (terms: [...], title: \"...\"), which always wins"))
    return dict(info, edited_by_human=False), f"SEO terms: refreshed ({len(parsed['terms'])} term(s), title written) by {model}" + (f"; the old ones were {age} day(s) old" if age is not None else "")


def prompt_block(info):
    if not info or not info.get("terms"):
        return ""
    return ("SEO terms for this brand (already approved; work them in where they fit naturally, never stuff them, never as a claim; no ranking or traffic number): " + ", ".join(info["terms"])
            + (f"\nSEO title to use or adapt for the post or page: {info['title']}" if info.get("title") else ""))


def stamp_brief(brief, info):
    """Put the terms and title on the saved brief so a person can see and edit them."""
    if info and info.get("terms"):
        brief["seo"] = {"terms": list(info["terms"]), "title": info.get("title", ""), "source": info.get("source", ""), "made_at": info.get("made_at", ""), "edited_by_human": bool(info.get("edited_by_human"))}
    return brief


def dumps(info):
    return json.dumps(info, sort_keys=True)
