"""Briefs: a creative brief built only from the Idea Bank rows a person marked Use.

    * The catalogue gate must pass (the same check that guards everything else): no brief on a catalogue nobody has confirmed.
    * Only rows whose Decision is Use are used (Maybe too, if asked). The brief reads the pictures saved in Drive; nothing is searched again.
    * Claude writes the brief as structured JSON, using only the approved items, the brand's real products and the brief's own rules.
    * The exact rules in briefs/<name>/rules.yaml (banned characters and words, word order, product eligibility) are checked by code on
      every hook and line of copy and on every product. Violations are sent back to Claude for ONE repair pass; whatever is still
      wrong is listed in the brief under "Needs review", never hidden. Judgement rules (tone, visuals) are handed to Claude as guidance
      and listed for a person, because code cannot enforce them.
    * With more than one model in brief.models the brief is written by each, judged, and the best one kept (the others are noted).
    * The result is a Word file (with the saved pictures and links) kept in the brand's Briefs folder in Drive, and a row in the Briefs tab.
"""
import io
import json
import re
import time
from pathlib import Path

import yaml

from . import claimcheck
from . import connections as CONN
from . import motion_prompts as MOTION
from . import offers as OFFERS
from . import openverse as OPENVERSE
from . import pace as PACE
from . import videometa as VMETA
from . import voice as VOICE
from . import footage as FOOTAGE
from . import formulas as FORMULAS
from . import reviews as REVIEWS
from . import seo_port as SEO
from . import story_refresh as SR
from . import validators as VALIDATORS
from . import rules as rules_mod
from .drive import DOCX, DriveError, file_url, safe_name
from .export import price_range
from .ideabank import normalise_decision, state_of
from .providers import ProviderError
from .sync import catalogue_state


class BriefError(Exception):
    pass


BRIEF_SYSTEM = (
    "You write creative briefs for a marketing agency, for creators and editors who will make the content. Write one brief for the "
    "request below, using ONLY the approved reference ideas given, the brand's real products given, and the rules given. Reply with "
    "JSON only: {\"title\": \"...\", \"objective\": \"...\", \"audience\": \"...\", \"key_message\": \"...\", \"tone\": \"...\", "
    "\"concepts\": [{\"name\": \"...\", \"format\": \"for example 30 second vertical video\", \"hook\": \"the first line or the first "
    "2 seconds\", \"script\": \"what is said or shown, step by step\", \"visual_direction\": \"...\", \"cta\": \"...\", \"product\": "
    "\"the product handle from the list, or empty\", \"references\": [\"IB-0001\"]}], \"dos\": [\"...\"], \"donts\": [\"...\"], "
    "\"deliverables\": [\"...\"], \"notes_for_creators\": \"...\"}. Each concept must be inspired by at least one reference idea and "
    "list it in references; write the brand's own version, never a copy of someone else's content. Obey every rule exactly, including "
    "the banned characters and words, in every hook, script, visual direction and cta. Use only product handles from the list. Do not "
    "invent prices, offers, claims, results or quotes. Write the script as plain text with one spoken or shown line per line (never a JSON list), "
    "and write natural speech with normal apostrophes in contractions (can't, doesn't, dad's).")

REVISE_ADDENDUM = (" You are REVISING a brief that was checked and sent back. Fix every listed problem in the concepts it names, keep what was not criticised word for word, "
                   "never restate a blocked claim (replace it with something approved), and return the full revised brief in the same JSON shape, including the \"framing\" keys. "
                   "Keep each concept's framing (who it speaks to and in what role) as the brief recorded it unless a listed problem says the framing is wrong.")

FRAMING_JSON = ("\"framing\": {\"decision\": \"buyer or recipient or self or another role in one or two words\", \"who\": \"the person the hooks speak to\", \"why\": \"one sentence naming the EVIDENCE you used: the ask's own words, a brand rule, "
                "the brand's voice or audience, the occasion\", \"confidence\": 0.0, \"alternatives\": [\"another reading you considered, or none\"]}")
ASK_ADDENDUM = (" THE ASK decides who every concept speaks to, and YOU work that out from the evidence you are given (the ask's own words, the brand's rules and voice, the audience and the occasion): do NOT assume one fixed role. "
                "Decide, for this brand and this ask, whether each concept speaks to the BUYER (the person who decides to buy), the RECIPIENT (the person who receives it), someone buying for THEMSELVES, or another role, and write every hook, headline and script in that role's voice. "
                "Record the decision at the top level of the JSON as " + FRAMING_JSON + ", and put \"framing\": \"<the same decision word>\" inside EVERY concept. "
                "If the evidence genuinely supports two or more readings (confidence below 0.7), do not pick one silently: write concepts for the strongest readings, label each concept with its own framing, and list the other reading under \"alternatives\". "
                "Make every hook confirm the ask, not only the key message. Fill objective, audience and key_message in every brief: none may be empty.")
AWARENESS = ("Unaware", "Cold", "Warm")
KINDS = ("video", "static", "carousel", "cuts")
DEFAULT_SIZE = {"video": "9:16 1080x1920", "static": "4:5 1080x1350", "carousel": "4:5 1080x1350", "cuts": "9:16 1080x1920"}
OFFER_PLACEMENT = {"video": "a sticker on the opening shot and again on the end card", "static": "an offer bar at the bottom of the image", "carousel": "the last card, with a small offer bar on the first", "cuts": "a sticker over the first cut and again on the end card"}
FIELDS_ADDENDUM = (" Every concept ALSO carries these keys: \"alt_hook\" (a second, different hook to test against the first), \"angle\" (why someone would care, in a few words), \"awareness\" (exactly one of Unaware, Cold or Warm: how much "
                   "the viewer already knows), \"tests\" (what this concept tests, in one short sentence), \"size\" (for example 9:16 1080x1920 or 4:5 1080x1350) and \"never\" (written for THAT concept alone: its own claim, visual or tone, never one list copied across concepts; a short list of things this concept must never say or show, on top of the shared rules: EVERY concept of EVERY kind of brief, carousels included, must have at least two entries). "
                   "Give each concept a different angle and a different hook shape.")
KIND_ADDENDA = {"video": "",
                "static": " This brief is for STATIC images, not videos: every concept is one still image for a designer. \"hook\" is the headline, \"script\" holds the exact on-image copy and the layout, one element per line (headline, subline, call to action, where the offer goes), "
                          "there is no spoken line, and \"format\" is for example static image 4:5.",
                "cuts": " This brief is for CUTS: every concept is an edit of the brand's EXISTING footage, not a new shoot. \"script\" holds the voiceover and on-screen lines, and every concept carries \"clips\": a list, in playing order, of {\"clip\": \"FT-xxxxxx\", \"start\": 0.0, \"end\": 4.0} "
                        "taken only from the footage list below, each part inside its clip's own length; \"format\" names the total length, for example 30 second cut.",
                "carousel": " This brief is for CAROUSELS: every concept is a set of cards. \"hook\" is the first card's headline, \"script\" holds the cards, one per line, numbered (Slide 1: ...), at least three, and \"format\" is for example carousel 4:5."}
BRIEF_SYSTEM = BRIEF_SYSTEM + FIELDS_ADDENDUM + ASK_ADDENDUM

REPAIR_SYSTEM = (
    "You fix a creative brief that broke some of its rules. Return the full corrected brief as JSON in exactly the same shape, changing "
    "only what is needed to fix each listed problem, and keeping everything else word for word. Obey every rule exactly. A banned word or phrase may not appear in anything creators will SAY or SHOW "
    "(hooks, scripts, headlines, visual directions, calls to action); a 'never' line or a Don't that FORBIDS it may quote it ('Never say loungewear' is valid). "
    "When the problems say the brief does not speak to the person the ask is for, rewrite the hook, headline, subline and script of each named concept so it is plainly for that person.")

JUDGE_SYSTEM = (
    "You judge several versions of the same creative brief. Score each from 1 to 10 for how usable it is for the creators (clear hooks "
    "and scripts), how well it uses the approved reference ideas, how well it fits the brand and the request, and how original it is. "
    "Reply with JSON only: {\"scores\": {\"<model name>\": number}, \"reason\": \"one sentence\"}.")

_CONCEPT_TEXT = ("hook", "script", "visual_direction", "cta")


def reconcile_used_items(record):
    """F15 item 6 / F17 Part 4 #1: a concept may only cite items of the approved list the brief was built from. Any cited item outside `items` is REMOVED from `used_items` and named in a note. Returns the removed ids."""
    allowed = set(record["items"])
    stray = [i for i in record["used_items"] if i not in allowed]
    if stray:
        record["used_items"] = [i for i in record["used_items"] if i in allowed]
        record["notes"].append(f"{len(stray)} cited item(s) were not in the approved list and are not counted as used: {', '.join(stray[:6])}")
    return stray


def parse_idea_ids(text):
    """ANSWERS H8: 'IB-1017, ib-1020 IB-1021' -> ['IB-1017', 'IB-1020', 'IB-1021'] (upper case, each once, in the order given)."""
    import re as _re
    return list(dict.fromkeys(x.upper() for x in _re.findall(r"[A-Za-z]{2}-\d+", str(text or ""))))


def approved_items(bank, decisions, include_maybe=False, request_id="", idea_ids=()):
    """The Idea Bank items a person approved, oldest first. Items with no decision are never used.
    ANSWERS H8 (Muse, 28 Dec: the Brief form had no way to use one Idea Bank row, so IB-1017 could not be tried alone): `idea_ids` keeps only those rows, and still only when they are approved."""
    wanted = {"use", "maybe"} if include_maybe else {"use"}
    only = {str(i).upper() for i in idea_ids or ()}
    out = []
    for idea_id, item in sorted(bank["items"].items()):
        decision = normalise_decision((decisions.get(idea_id) or {}).get("decision"))
        if decision in wanted and state_of(item) != "removed" and (not request_id or item.get("request_id") == request_id) and (not only or str(idea_id).upper() in only):
            out.append(item)
    return out


def named_ideas_note(bank, decisions, idea_ids, used, include_maybe=False):
    """ANSWERS H8: one line on the rows named with --ideas: which are used and, for each one left out, why (not in the Idea Bank, not approved, removed). '' when none was named."""
    if not idea_ids:
        return ""
    used_ids = {str(i.get("id", "")).upper() for i in used}
    items = {str(k).upper(): v for k, v in bank["items"].items()}
    why = []
    for i in idea_ids:
        if i in used_ids:
            continue
        if i not in items:
            why.append(f"{i} is not in the Idea Bank")
        elif state_of(items[i]) == "removed":
            why.append(f"{i} was removed from the Idea Bank")
        else:
            d = normalise_decision((decisions.get(i) or decisions.get(i.lower()) or {}).get("decision")) or "no decision"
            why.append(f"{i} is not approved (Decision: {d}" + ("" if include_maybe else "; Maybe counts only with include_maybe") + ")")
    return (f"Idea Bank rows named for this brief: {len(used_ids & set(idea_ids))} of {len(idea_ids)} used ({', '.join(sorted(used_ids & set(idea_ids))) or 'none'})"
            + (f"; left out: {'; '.join(why)}" if why else ""))


def product_table(store, slug, ruleset):
    """{handle: record} for the products a brief may use: in the catalogue, and (if the rules name an approved list) on that list."""
    latest = store.load_latest(slug) or {}
    records = {p["handle"]: p for p in (latest.get("products") or {}).values() if isinstance(p, dict) and p.get("handle")}
    approved = set((ruleset.rules["product_rules"] or {}).get("approved_products") or [])
    return {h: r for h, r in records.items() if not approved or h in approved}


def _rules_text(ruleset):
    text = ruleset.rules["text_rules"] or {}
    lines = []
    for item in text.get("banned_chars") or []:
        if str(item.get("severity") or "").lower() == "warn":              # FOLLOW-UP 51 (Brief #49: the reviewer asked for a revision three times over a WARN-only exclamation rule)
            lines.append(f"{item.get('name', item['char'])} ({item['char']!r}) is only a WARNING in this brand's rules, allowed where it is the brand's own voice: mention it at most as a note and NEVER ask for a revision because of it.")
        else:
            lines.append(f"Never use {item.get('name', item['char'])} ({item['char']!r}).")
    for item in text.get("banned_phrases") or []:
        lines.append(f"Never use the word '{item['phrase']}'.")
    for item in text.get("ordered_terms") or []:
        where = f" in {', '.join(item['scopes'])}" if item.get("scopes") else ""
        lines.append(f"'{item['first']}' must come before '{item['then']}'{where}, whenever both appear.")
    lines += [f"Guidance: {r}" for r in ruleset.judgement_rules]
    return "\n".join(f"- {line}" for line in lines) or "- (no extra rules)"


def _item_text(item):
    measured = "; ".join(x for x in (VMETA.line(item.get("video_meta")), PACE.describe(item.get("pace"))) if x)
    return (f'{item["id"]} ({item["kind"]}, {item["platform"]}) "{item["title"]}": {item["summary"] or item["text"][:200]} '
            f'How we could use it: {item["how_to_use"] or "not scored"}. Risk: {item["risk"] or "none noted"}.' + (f" Measured: {measured}." if measured else ""))


def extras_text(store, brand, items, *, motion=None, assets=None):
    """Real evidence for the concepts, kept apart from the facts the brief may state: what audiences say (with engagement), how the winning videos move (measured), motion formats other creators used (with their
    authors) and licence-safe pictures to point the creative team to. '' when there is none of it, so a brief for a brand without any of it is written exactly as before."""
    parts = []
    try:
        voice = store.read_extra(brand.slug, "voice")
    except Exception:                                                          # noqa: BLE001 - extra evidence never stops a brief
        voice = None
    lines = VOICE.prompt_lines(voice, 8) if voice else ""
    if lines:
        parts.append("What audiences are saying right now (real posts and their engagement; use the language and the worries, quote nobody by name, state no number from them):\n" + lines)
    rule = PACE.rule_from([i.get("pace") for i in items])
    if rule:
        parts.append("How the reference videos move (measured with ffmpeg): " + rule)
    shown = []
    for entry in (motion or [])[:5]:
        shown.append("- " + MOTION.line(entry))
    if shown:
        parts.append("Motion formats other creators have used (for the look and movement only; never copy; credit if used):\n" + "\n".join(shown))
    got = [a for a in (assets or [])[:6] if a.get("url")]
    if got:
        parts.append("Licence-safe references the team may use (credit line shown):\n" + "\n".join(f"- {a['title']} [{a['license'].upper()}] {a['page'] or a['url']} | credit: {OPENVERSE.credit_line(a)}"[:260] for a in got))
    try:
        from . import learning as LEARN
        block = LEARN.public_learning_block(store, brand.slug)
    except Exception:                                                          # noqa: BLE001 - extra evidence never stops a brief
        block = ""
    if block:
        parts.append(block)
    return "\n\n".join(parts)


def facts_line(handle, record):
    """What the catalogue states about one product, in a line a model can stay within."""
    ev = claimcheck.Evidence().absorb(record)
    bits = []
    if ev.materials:
        bits.append("materials " + ", ".join(f"{p}% {f}" for f, p in sorted(ev.materials, key=lambda x: -x[1])))
    if ev.pockets:
        bits.append("pockets " + ", ".join(str(c) for c in sorted(ev.pockets)))
    facts = record.get("facts") or {}
    stated = [name for name in ("ingredients", "allergens") if name in facts]
    if stated:
        bits.append("the description states its " + " and ".join(stated))
    return f"- {handle}: " + ("; ".join(bits) if bits else "no materials, counts or nutrition are stated")


def disputed_texts(extras):
    """FOLLOW-UP 56 (Brief #58: the prompt said 'Approved claims you may use word for word: As seen on Shark Tank' AND, in the evidence block, 'DO NOT STATE ... As seen on Shark Tank (conflicted)'; the writer used it in all 3 concepts and 3 rule errors followed): the claims the ledger blocks or disputes, read from the DO NOT STATE block of the evidence."""
    text = str(extras or "")
    if "DO NOT STATE" not in text:
        return []
    block = text.split("DO NOT STATE", 1)[1].split("MAY STATE AS FACT", 1)[0]
    return [re.sub(r"\s*\((blocked|conflicted)\)\s*$", "", ln.strip().lstrip("- ").strip(), flags=re.I).lower() for ln in block.splitlines()[1:] if ln.strip().startswith("-") and "(none)" not in ln]


def claim_lines(brand, ruleset, products, disputed=()):
    """The 'what you may state' block of the prompt: product facts, allowed offers and approved claims."""
    rules = ruleset.rules.get("claim_rules") or {}
    offers = rules.get("allowed_offers") or []
    approved = [c["text"] for c in brand.claims if isinstance(c, dict) and c.get("text") and str(c.get("status", "")).lower() in ("licensed", "approved", "active")]
    dropped = [t for t in approved if any(d and (d in t.lower() or t.lower() in d or d[:40] == t.lower()[:40]) for d in disputed)]
    approved = [t for t in approved if t not in dropped]                                            # a claim that is licensed but disputed in the ledger is not 'approved for this brief'
    lines = ["Facts you may state (state NO other fact, price, number, offer, ingredient, dietary or health claim, endorsement or result):"]
    lines += [facts_line(h, r) for h, r in sorted(products.items())] or ["- (none)"]
    lines.append("Allowed offers: " + ("; ".join(offers) if offers else "none: state no offer, discount, code, free shipping or guarantee"))
    lines.append("Approved claims you may use word for word: " + ("; ".join(approved) if approved else "none"))
    if rules.get("allowed_claims"):
        lines.append("Other allowed wording: " + "; ".join(rules["allowed_claims"]))
    if dropped:
        lines.append("Do NOT use these claims, although a licence exists: the claims ledger disputes them (the owner decides): " + "; ".join(dropped))
    if not approved and not rules.get("allowed_claims"):                                              # FOLLOW-UP 55 (Brief #56: 7 repair passes on invented claims such as 'perfect for busy mums', 'comfortable and stylish')
        lines.append("NO product claim is approved for this brief. Do not describe the product with any quality, benefit, comfort, style, fit, suitability or occasion; say only what the product is called, what the catalogue facts above state and the price. "
                     "Carry the idea with the viewer's problem, the moment and the reference's mechanism, and where a proof would belong write the gap 'proof needed: <what>' instead of inventing it.")
    return "\n".join(lines)


def build_prompt(brand, ask, items, products, ruleset, max_concepts, extras=""):
    def price(record):
        low, high = price_range(record)
        return "" if low is None else f" (${low:g})" if low == high else f" (${low:g}-${high:g})"
    product_lines = "\n".join(f'- {h}: {r.get("title", h)}{price(r)}' for h, r in sorted(products.items())) or "- (none)"
    return (f"Brand: {brand.name} ({brand.domain}).\nRequest: {ask}\n" + (VALIDATORS.SELF_PURCHASE_NOTE + "\n" if VALIDATORS.self_purchase(ask) else "") + (occasion_note(ask) + "\n" if ask_occasion(ask) else "") + f"Write between 3 and {max_concepts} concepts, about one for each reference idea.\n\n"
            f"Approved reference ideas:\n" + "\n".join(_item_text(i) for i in items) + f"\n\nProducts you may use:\n{product_lines}\n\n"
            f"{claim_lines(brand, ruleset, products, disputed_texts(extras))}\n\nRules for this brief:\n{_rules_text(ruleset)}" + (f"\n\nEvidence for the concepts (not facts about our products):\n{extras}" if extras else ""))


def _num(value):
    try:
        return round(float(value), 2)
    except (TypeError, ValueError):
        return 0.0


def _unwrap_brief(raw):
    """A model sometimes wraps the brief ({"brief": {...}}, {"result": {...}}), gives the concepts under another name ("ideas") or returns the concept list alone: all read as the brief they are. Nothing is invented."""
    for _ in range(3):
        if isinstance(raw, list) and raw and all(isinstance(x, dict) for x in raw):
            return {"concepts": raw}
        if not isinstance(raw, dict):
            return raw
        if isinstance(raw.get("concepts"), list):
            return raw
        inner = next((raw[k] for k in ("brief", "creative_brief", "result", "output", "data", "response") if isinstance(raw.get(k), (dict, list))), None)
        if inner is not None:
            raw = inner
            continue
        alt = next((k for k in ("ideas", "creative_concepts", "concept_list") if isinstance(raw.get(k), list)), None)
        if alt:
            return {**raw, "concepts": raw[alt]}
        return raw
    return raw


def _shape_of(raw):
    """What the answer looked like, so a failure says why: its keys, how many concepts it held and how many had a hook."""
    if not isinstance(raw, dict):
        return f"the answer was a {type(raw).__name__}, not a JSON object"
    concepts = raw.get("concepts")
    if not isinstance(concepts, list):
        return "the answer had no 'concepts' list (its keys: " + (", ".join(sorted(map(str, raw)))[:200] or "none") + ")"
    dicts = [c for c in concepts if isinstance(c, dict)]
    return f"'concepts' held {len(concepts)} entr{'y' if len(concepts) == 1 else 'ies'}, {len(dicts)} of them objects, {sum(1 for c in dicts if c.get('hook'))} with a hook"



def clean_brief(raw, item_ids, handles, max_concepts):
    """A brief the rest of the code can rely on, and notes on what was fixed or dropped. Raises BriefError if it has no concepts."""
    raw = _unwrap_brief(raw)
    if not isinstance(raw, dict):
        raise BriefError("the brief was not in the expected shape")
    notes, concepts = [], []

    def text(value, limit=1200, lines=False):
        if isinstance(value, (list, tuple)):                                   # a model may give the script as a list of lines: it stays lines (BR-0001 showed "['a', 'b']")
            parts = [" ".join(str(v).split()) for v in value if str(v or "").strip()]
            return ("\n".join(parts) if lines else " ".join(parts))[:limit]
        if lines:
            return "\n".join(" ".join(row.split()) for row in str(value or "").splitlines() if row.strip())[:limit]
        return " ".join(str(value or "").split())[:limit]

    held_back = []
    for entry in raw.get("concepts") if isinstance(raw.get("concepts"), list) else []:
        if not isinstance(entry, dict) or not text(entry.get("hook")):
            if isinstance(entry, dict):
                held_back.append({"name": text(entry.get("name"), 80) or "a concept", "reason": "no hook was written, so there is nothing to shoot"})
            continue
        refs = [r for r in (entry.get("references") or []) if isinstance(r, str)]
        unknown = [r for r in refs if r not in item_ids]
        refs = [r for r in dict.fromkeys(refs) if r in item_ids]
        if unknown:
            notes.append(f"concept '{text(entry.get('name'), 60)}': dropped reference(s) to unapproved or unknown idea(s) {', '.join(unknown)}")
        product = text(entry.get("product"), 120)
        if product and product not in handles:
            notes.append(f"concept '{text(entry.get('name'), 60)}': product '{product}' is not an allowed product and was removed")
            product = ""
        awareness = text(entry.get("awareness"), 20).capitalize()
        never = [text(n_, 160) for n_ in (entry.get("never") if isinstance(entry.get("never"), list) else [entry.get("never")]) if text(n_)][:6]
        concepts.append({"name": text(entry.get("name"), 80) or f"Concept {len(concepts) + 1}", "format": text(entry.get("format"), 120),
                         "alt_hook": text(entry.get("alt_hook"), 400), "angle": text(entry.get("angle"), 200), "awareness": awareness if awareness in AWARENESS else "",
                         "tests": text(entry.get("tests"), 240), "size": text(entry.get("size"), 60), "never": never,
                         "clips": [{"clip": text(part.get("clip"), 20), "start": _num(part.get("start")), "end": _num(part.get("end"))} for part in (entry.get("clips") if isinstance(entry.get("clips"), list) else []) if isinstance(part, dict)][:30],
                         "quote": ({"review_id": text((entry.get("quote") or {}).get("review_id"), 20), "text": text((entry.get("quote") or {}).get("text"), 500)} if isinstance(entry.get("quote"), dict) and text((entry.get("quote") or {}).get("text")) else {}),
                         "hook": text(entry.get("hook"), 400), "script": text(entry.get("script"), 1500, lines=True),
                         "visual_direction": text(entry.get("visual_direction"), 800), "cta": text(entry.get("cta"), 200),
                         "product": product, "references": refs, "framing": text(entry.get("framing"), 40).lower()})
    if not concepts:
        raise BriefError("the brief has no usable concepts: " + _shape_of(raw))
    if len(concepts) > max_concepts:
        notes.append(f"kept the first {max_concepts} of {len(concepts)} concepts")
        held_back += [{"name": c["name"], "reason": f"over the limit of {max_concepts} concepts for one brief"} for c in concepts[max_concepts:]]
        concepts = concepts[:max_concepts]
    def _first(*names):                                                              # FOLLOW-UP 50 D4: the same field under its other common spellings is read too, so a model that wrote "keyMessage" or "key message" does not leave it empty
        for n in names:
            if raw.get(n):
                return raw.get(n)
        return None
    brief = {"title": text(raw.get("title"), 160) or "Creative brief", "objective": text(_first("objective", "goal", "campaign_objective")),
             "audience": text(_first("audience", "target_audience", "target")), "key_message": text(_first("key_message", "keyMessage", "key message", "message", "main_message")), "tone": text(raw.get("tone")),
             "concepts": concepts, "dos": [text(d, 240) for d in raw.get("dos") or [] if text(d)][:10],
             "donts": [text(d, 240) for d in raw.get("donts") or [] if text(d)][:10],
             "deliverables": [text(d, 240) for d in raw.get("deliverables") or [] if text(d)][:10],
             "notes_for_creators": text(raw.get("notes_for_creators"), 1500), "held_back": held_back}
    fr = raw.get("framing")
    if isinstance(fr, dict):                                                                # F28: the tool's own framing decision and the evidence for it travel with the brief
        try:
            conf = max(0.0, min(1.0, float(fr.get("confidence"))))
        except (TypeError, ValueError):
            conf = None
        alts = fr.get("alternatives") if isinstance(fr.get("alternatives"), list) else [fr.get("alternatives")]
        brief["framing"] = {"decision": text(fr.get("decision"), 60).lower(), "who": text(fr.get("who"), 120), "why": text(fr.get("why"), 400), "confidence": conf,
                            "alternatives": [text(a_, 160) for a_ in alts if text(a_) and text(a_).lower() != "none"][:3]}
    if "framing" not in brief and brief["concepts"]:                                    # FOLLOW-UP 54 (Brief #55 had no framing record): written from the concepts' own labels, and said so
        labels = [c.get("framing") for c in brief["concepts"] if c.get("framing")]
        if labels:
            top = max(sorted(set(labels)), key=labels.count)
            brief["framing"] = {"decision": top, "who": "", "why": f"written from the concept labels ({len(labels)} of {len(brief['concepts'])} concept(s) carry one); the writer did not record its own decision", "confidence": None, "alternatives": sorted(set(labels) - {top})[:3]}
            notes.append("framing record was missing: written from the concepts' own framing labels")
    bare = [c for c in brief["concepts"] if not c["never"]]
    if bare and brief["donts"]:                                                        # a Never list the writer left empty (BR-0005: 0 of 8 carousel concepts had one) takes the brief's own Don'ts, so no concept goes out with no Never
        for c in bare:
            c["never"] = list(brief["donts"][:3])
        notes.append(f"{len(bare)} concept(s) had no Never list: it was filled from the brief's own Don'ts")
    return brief, notes


_TYPO = None


def normalise_typography(brief):
    """F14 item 14: the slop_typographic warning fired on every brief because models write curly quotes and long dashes. The marks are swapped for the plain ones from the slop list (formulas data) in every text the
    writer wrote; a customer quote is never touched (it must stay word for word). Returns how many marks were swapped."""
    global _TYPO
    if _TYPO is None:
        try:
            _TYPO = [(t["from"], t.get("to", "")) for t in (FORMULAS.load_library().slop or {}).get("typographic", []) if t.get("from")]
        except Exception:                                                                    # noqa: BLE001 - no library: nothing swapped
            _TYPO = []
    count = [0]

    def fix(value, key=""):
        if isinstance(value, str):
            for src, dst in _TYPO:
                count[0] += value.count(src)
                value = value.replace(src, dst)
            return value
        if isinstance(value, list):
            return [fix(v) for v in value]
        if isinstance(value, dict):
            return {k: (v if k == "quote" else fix(v, k)) for k, v in value.items()}
        return value
    if not _TYPO:
        return 0
    fixed = fix(brief)
    brief.clear()
    brief.update(fixed)
    return count[0]


_AUDIENCE_WORDS = {
    "mum": r"mum|mums|mummy|mommy|mom|moms|mother|mothers|mama|mamas|mam",
    "dad": r"dad|dads|daddy|father|fathers|papa",
    "wife": r"wife|wives", "husband": r"husband|husbands",
    "girlfriend": r"girlfriend|girlfriends", "boyfriend": r"boyfriend|boyfriends",
    "grandma": r"grandma|grandmas|grandmother|grandmothers|nan|nana|granny", "grandpa": r"grandpa|grandpas|grandfather|grandfathers|grandad",
    "sister": r"sister|sisters", "brother": r"brother|brothers",
    "kids": r"kid|kids|child|children|toddler|toddlers", "teen": r"teen|teens|teenager|teenagers",
}
_ASK_AUDIENCE = re.compile(r"\bfor\s+(?:my\s+|our\s+|the\s+|all\s+|your\s+)?(" + "|".join(f"(?P<{k}>{v})" for k, v in _AUDIENCE_WORDS.items()) + r")\b", re.I)


_ALL_WORDS = "|".join(f"(?P<{k}>{v})" for k, v in _AUDIENCE_WORDS.items())
_ROLE_PERSON = re.compile(r"\b(?:buyers?|shoppers?|recipients?|receivers?)\s*[:=-]\s*(?:my\s+|our\s+|the\s+)?(?:" + _ALL_WORDS + r")\b", re.I)
_ROLE_PERSON2 = re.compile(r"\b(?:" + _ALL_WORDS.replace("?P<", "?P<r_") + r")\s+(?:who\s+(?:are\s+)?)?(?:buy|buying|shop|shopping|receiving|receive|get)\b", re.I)


def ask_audience(ask):
    """The person the ask names as the audience or recipient ('a holiday gift for mums' -> 'mum'), or '' when it names none of the known ones. Code, not opinion: only an exact word is read.
    When the ask states a role for a person ('buyer: mums', 'mums buying for husbands', 'recipient: dads') THAT person is the audience, not whoever follows the first 'for'."""
    text_ = " ".join(str(ask or "").split())
    m = _ROLE_PERSON.search(text_)
    if m:
        return next((k for k in _AUDIENCE_WORDS if m.group(k)), "")
    m2 = _ROLE_PERSON2.search(text_)
    if m2:
        return next((k for k in _AUDIENCE_WORDS if m2.group("r_" + k)), "")
    m = _ASK_AUDIENCE.search(text_)
    return next((k for k in _AUDIENCE_WORDS if m and m.group(k)), "")


def _strings_of(value):
    if isinstance(value, str):
        yield value
    elif isinstance(value, dict):
        for key, inner in value.items():
            if key not in ("never", "tests", "references", "product", "quote"):
                yield from _strings_of(inner)
    elif isinstance(value, (list, tuple)):
        for inner in value:
            yield from _strings_of(inner)


_ROLE_BUYER = re.compile(r"\b(?:buyer|buyers|shopper|shoppers)\s*[:=-]|\b(?:mums?|moms?|mothers?|dads?|wives|wife|husbands?|grandmas?|grandpas?)\s+(?:who\s+(?:are\s+)?(?:buy|buying|shop|shopping)|buying|shopping)\b|\bfor\s+\w+\s+to\s+(?:buy|give|gift)\b|\bwritten\s+to\s+the\s+buyer\b", re.I)
_ROLE_RECIPIENT = re.compile(r"\b(?:recipient|recipients|receiver|receivers)\s*[:=-]|\b(?:mums?|moms?|mothers?|dads?|wives|wife|husbands?|grandmas?|grandpas?)\s+(?:receiving|who\s+(?:receive|get|are\s+given))\b|\bgift\s+(?:to|for)\s+(?:a\s+|the\s+|my\s+)?(?:mums?|moms?|mothers?|dads?)\b.{0,30}\b(?:from|given\s+by)\b", re.I)


def ask_role(ask):
    """F26 2.4: 'buyer' or 'recipient' when the ask SAYS which one the named person is ('mums buying', 'buyer: mums', 'for mums to give'; 'recipient: mums', 'mums receiving'), '' when it does not. 'A holiday gift for mums' says neither, and the tool does not guess:
    it is ambiguous (the mum may be the one who buys or the one who gets it), so the owner puts the word in the ask (or in the brief's rules folder) and every concept is then held to it."""
    text_ = " ".join(str(ask or "").split())
    buyer, recipient = bool(_ROLE_BUYER.search(text_)), bool(_ROLE_RECIPIENT.search(text_))
    if buyer or recipient:
        return "buyer" if buyer and not recipient else "recipient" if recipient and not buyer else ""
    return "self" if VALIDATORS.self_purchase(text_) else ""                                       # ANSWERS J14 (owner decision 30 Dec 2026): gift framing only when the ask says gift; otherwise every concept speaks to people buying for themselves


_THIRD_PERSON = re.compile(r"\b(?:gift(?:ing|s)?\s+(?:for|to)|give(?:s|n)?\s+(?:it\s+)?to|present\s+for|for)\s+(?:your\s+|the\s+|a\s+|his\s+|her\s+)?(?:" + _AUDIENCE_WORDS["mum"] + "|" + _AUDIENCE_WORDS["dad"] + "|" + _AUDIENCE_WORDS["wife"] + "|" + _AUDIENCE_WORDS["husband"] + r")\b", re.I)


_HOOK_FIELDS = ("hook", "alt_hook", "headline", "subline", "script", "cta")
_SHOPPER = re.compile(r"\b(?:you|your)\b[^.!?]{0,50}\b(?:buy|buying|order|ordering|shop|shopping|pick(?:ing)? out|gift|gifting|give|giving|surprise|surprising|get (?:him|her|them|your \w+)|find (?:him|her|them|the perfect))\b", re.I)
_RECEIVER = re.compile(r"\b(?:treat yourself|for you\b|you deserve|you(?:'ll| will) (?:love|be wearing|unwrap|open|feel)|your new \w+|unwrap(?:ping)? (?:your|this)|wear(?:ing)? it yourself|just for you)\b", re.I)


def _voice_text(concept):
    return " ".join(str(concept.get(k) or "") for k in _HOOK_FIELDS)


def concept_role(concept, ask_role_):
    """The role a concept is held to: the ask's own stated role when it names one, otherwise the framing the tool itself decided for THAT concept (F28: the tool auto-decides per brand and ask, and every concept is then held to what it declared)."""
    if ask_role_:
        return ask_role_
    label = str((concept or {}).get("framing") or "").strip().lower()
    return "buyer" if label in ("buyer", "shopper", "gifter", "giver") else "recipient" if label in ("recipient", "receiver") else "self" if label in ("self", "myself", "themselves", "self-purchase", "yourself") else ""


def role_findings(brief, ask):
    """Every concept's OWN words (hook, alt hook, headline, subline, script, call to action) are held to its role: the role the ask states (ask_role), else the framing the tool decided for that concept. A BUYER concept speaks TO the person as the shopper (you/your) and never
    sells to her as the one who gets the product ('treat yourself', 'for you'). A RECIPIENT concept is never addressed as the shopper ('you buy', 'you order'). Exact patterns, nothing brand-specific. A concept with no role (self-purchase, another role) has no check."""
    ask_role_, who = ask_role(ask), ask_audience(ask)
    fr = brief.get("framing") if isinstance(brief.get("framing"), dict) else {}
    who_words = sorted({w for w in re.findall(r"[a-z]{3,}", str(fr.get("who") or "").lower()) if w not in {"the", "and", "for", "who", "buying", "gifts", "gift", "women", "men", "people"}})[:6]    # F29: when the ask names no known relative, the audience words come from the tool's own recorded framing ('who'), not from a fixed list
    out = []
    for n, concept in enumerate(brief.get("concepts") or [], start=1):
        role = concept_role(concept, ask_role_)
        if not role:
            continue
        voice = _voice_text(concept)
        where = f"concept {n} ({concept.get('name', '')})"
        label = f"the {who}" if who else "the person it speaks to"
        if role == "buyer":
            if not re.search(r"\b(you|your|you're|you've)\b", voice, re.I):
                out.append({"where": where, "rule": "ask_role", "severity": "error",
                            "message": f"this concept is framed as speaking to the BUYER ({label}): speak TO her (you, your) in the hook and script, not about her as someone a gift is for"})
            elif _RECEIVER.search(voice) and not _SHOPPER.search(voice):
                out.append({"where": where, "rule": "ask_role", "severity": "error",
                            "message": f"this concept is framed as speaking to the BUYER ({label}): it sells to her as the one who GETS the product ('{_RECEIVER.search(voice).group(0)}'); write it to her as the person choosing and giving it"})
        elif role == "self" and (_THIRD_PERSON.search(voice) or re.search(r"\bgift(?:ing|s)?\s+(?:for|to)\s+(?:him|her|them|someone|somebody|your\s+\w+)\b", voice, re.I)):
            out.append({"where": where, "rule": "ask_role", "severity": "error",
                        "message": "this concept is framed as someone buying for THEMSELVES, but its words are a gift for another person ('" + (_THIRD_PERSON.search(voice) or re.search(r"\bgift(?:ing|s)?\s+(?:for|to)\s+\w+", voice, re.I)).group(0)[:60] + "'): write it to the person as the one who gets the product"})
        elif role == "recipient" and _SHOPPER.search(voice) and not _RECEIVER.search(voice) and not (who and re.search(r"\b(" + _AUDIENCE_WORDS[who] + r")\b", voice, re.I)) and not (not who and who_words and re.search(r"\b(" + "|".join(who_words) + r")\b", voice, re.I)):
            out.append({"where": where, "rule": "ask_role", "severity": "error",
                        "message": f"this concept is framed as speaking to the RECIPIENT ({label}): do not write the hook as if she were the shopper ('{_SHOPPER.search(voice).group(0)[:60]}')"})
    return out


def framing_findings(brief):
    """F28 (auto-decide): what is missing from the brief's framing record (which framing was chosen and why; a label on each concept). Returned as plain findings; the saved record carries them as `framing_gaps` and the Word brief says 'not recorded' (they are not rule errors: the brief is usable, the owner just cannot see the reasoning)."""
    out = []
    fr = brief.get("framing")
    if not isinstance(fr, dict) or fr.get("derived") or not str(fr.get("decision") or "").strip() or not str(fr.get("why") or "").strip():     # FOLLOW-UP 50 D4: a record the TOOL wrote from the labels is shown in the saved brief, but is not the model's evidence, so the brief is still not ready on it
        out.append({"where": "framing", "rule": "framing_missing", "severity": "error",
                    "message": "the brief does not record which framing was chosen (who the hooks speak to and in what role) and the evidence for it: a brief without it is not ready"})
    for n, concept in enumerate(brief.get("concepts") or [], start=1):
        if not str((concept or {}).get("framing") or "").strip():
            out.append({"where": f"concept {n} ({(concept or {}).get('name', '')})", "rule": "framing_missing", "severity": "warning", "message": "this concept does not label its framing"})
    return out[:6]


def derive_framing(record):
    """F28: the framing of a brief that was written BEFORE the tool recorded one, worked out by CODE from the brief's own words (no model call, nothing invented). Each concept is labelled by the voice its own hook and script use: the shopper patterns say 'buyer', the
    receiver patterns say 'recipient', both or neither say 'unclear'. The record carries the evidence (the matched phrase) per concept and says plainly that it was derived afterwards from the text, not decided by the writer."""
    content = record.get("content") or {}
    ask = record.get("ask") or ""
    stated = ask_role(ask)
    labels, evidence = [], []
    for n, concept in enumerate(content.get("concepts") or [], start=1):
        voice = _voice_text(concept)
        shop, recv = _SHOPPER.search(voice), _RECEIVER.search(voice)
        label = "buyer" if shop and not recv else "recipient" if recv and not shop else "unclear"
        labels.append(label)
        evidence.append(f"concept {n}: " + (f"shopper wording '{shop.group(0)[:50]}'" if shop else "no shopper wording") + "; " + (f"receiver wording '{recv.group(0)}'" if recv else "no receiver wording"))
    counts = {k: labels.count(k) for k in dict.fromkeys(labels)}
    decision = max(counts, key=counts.get) if counts else "unclear"
    return {"decision": decision, "who": ask_audience(ask) or "", "derived_afterwards": True, "ask_states_role": stated or "no",
            "why": "worked out afterwards from the concepts' own words, not decided by the writer: " + ", ".join(f"{v} concept(s) read as {k}" for k, v in counts.items()),
            "per_concept": labels, "evidence": evidence, "confidence": None, "alternatives": [k for k in counts if k != decision]}


def relabel_stored(store, slug):
    """Give every saved brief of this brand that has no framing record one (derive_framing). Returns the ids labelled. The brief text itself is never changed."""
    done = []
    for record in store.list_briefs(slug):
        if isinstance(record.get("framing"), dict) and record["framing"].get("decision"):
            continue
        record["framing"] = derive_framing(record)
        store.write_brief(slug, record)
        done.append((record["id"], record["framing"]["decision"], record["framing"]["per_concept"]))
    return done


REDECIDE_SYSTEM = ("You read a finished creative brief and decide WHO its concepts speak to, from the evidence in the brief itself: the ask's own words, the brand, the audience line, and the wording of each hook and script. Do not assume one fixed role. "
                   "For each concept say whether it speaks to the BUYER (the person deciding to buy), the RECIPIENT (the person receiving it), someone buying for THEMSELVES, or another role, in one or two words. If the evidence does not settle it, say 'unclear' for that concept and list the readings that are possible. "
                   "Answer JSON only: {\"framing\": {\"decision\": \"EXACTLY ONE of: buyer, recipient, self, unclear, mixed\", \"who\": \"a short phrase naming that person from the brief\", \"why\": \"a sentence quoting the evidence\", \"confidence\": 0.8, \"alternatives\": []}, "
                   "\"concepts\": [{\"n\": 1, \"framing\": \"EXACTLY ONE of: buyer, recipient, self, unclear\", \"why\": \"the words from that concept that show it\"}]}. Never answer with two values joined by or/and/for, and never repeat these instructions as an answer. Use mixed (decision only) when the concepts really speak to different people.")


FRAMING_VALUES = ("buyer", "recipient", "self", "unclear")
_PLACEHOLDER_TEXT = ("one or two words", "one sentence naming", "the person the hooks speak to", "other readings, or none", "buyer or recipient or self or unclear", "the words that show it")


def _canonical_label(value, allow_mixed=False):
    """Tidy case/punctuation and the plain synonyms ('self-purchase', 'themselves', 'gift recipient') to a canonical value; anything compound or unknown is left as it is so framing_problems rejects it."""
    v = re.sub(r"[^a-z ]", "", str(value or "").lower()).strip()
    table = {"buyer": "buyer", "purchaser": "buyer", "recipient": "recipient", "receiver": "recipient", "gift recipient": "recipient", "self": "self", "themselves": "self", "themself": "self", "selfpurchase": "self", "unclear": "unclear", "mixed": "mixed" if allow_mixed else "unclear"}
    return table.get(v, str(value or "").strip().lower())


def framing_problems(fr):
    """FOLLOW-UP 32 RF1: why a framing record must NOT be saved as a decision ([] when it is fine). The decision and every per-concept label must be ONE canonical value (buyer, recipient, self, unclear) or the honest word 'mixed' for the decision when the labelled concepts really differ; prompt text ('one or two words', 'one sentence naming the evidence') and compound values ('buyer or recipient', 'buyer and recipient and self', 'buyer for recipient') are never a decision, and a 0.0 confidence is never a decision."""
    out = []
    if not isinstance(fr, dict):
        return ["not a framing record"]
    decision = str(fr.get("decision") or "").strip().lower()
    per = [str(x or "").strip().lower() for x in (fr.get("per_concept") or [])]
    texts = " ".join(str(fr.get(k) or "") for k in ("decision", "who", "why")).lower() + " " + " ".join(str(a).lower() for a in (fr.get("alternatives") or []))
    if any(ph in texts for ph in _PLACEHOLDER_TEXT):
        out.append("prompt text was returned as if it were an answer")
    if decision not in FRAMING_VALUES + ("mixed",):
        out.append(f"decision '{decision[:40]}' is not one of {', '.join(FRAMING_VALUES)}, mixed")
    bad = sorted({x for x in per if x not in FRAMING_VALUES})
    if bad:
        out.append("per-concept label(s) not canonical: " + ", ".join(b[:30] for b in bad))
    if decision == "mixed" and len({x for x in per if x in FRAMING_VALUES}) < 2:
        out.append("'mixed' with fewer than two different concept labels")
    conf = fr.get("confidence")
    if conf is not None and isinstance(conf, (int, float)) and conf <= 0.0 and decision != "unclear":
        out.append("confidence 0.0 is not a decision")
    return out


def redecide_framing(record, brand_name, client, timeout=None, why_out=None):
    """F29: the framing of an older brief decided the way a new brief's framing is, by the model from the brief's OWN evidence (not a code guess). Returns the framing record with per-concept labels, or None when no usable answer came (the code-derived label then stands, said so)."""
    content = record.get("content") or {}
    lines = [f"Brand: {brand_name}", f"The ask: {record.get('ask') or ''}", f"Audience line: {content.get('audience') or ''}", f"Objective: {content.get('objective') or ''}"]
    for n, c in enumerate(content.get("concepts") or [], start=1):
        lines.append(f"Concept {n} ({c.get('name', '')}): hook: {c.get('hook', '')} | alt hook: {c.get('alt_hook', '')} | script: {str(c.get('script', ''))[:400]} | cta: {c.get('cta', '')}")
    why_out = why_out if why_out is not None else []
    routed = getattr(client, "_routed", getattr(getattr(client, "inner", None), "_routed", client))
    got = None
    for attempt in (1, 2):                                                                  # FOLLOW-UP 31 RF1: a FAST failure (a refused or unusable reply) is asked once more (the pool moves on to its next provider); a timeout is never asked again on the same client (the first call may still be running)
        t0 = __import__("time").monotonic()
        try:
            got = _call_within_budget(client, REDECIDE_SYSTEM, "\n".join(lines), 900, timeout)
        except Exception as exc:                                                            # noqa: BLE001 - the reason is KEPT (Brief #29/#30 said only 'no usable answer' 13 times)
            notes = [str(n) for n in (getattr(routed, "notes", None) or [])][-1:]
            route = str(getattr(routed, "last_route", "") or "no provider answered")
            why_out.append(f"attempt {attempt}: {exc.__class__.__name__}: {str(exc)[:140]} (last route: {route}{'; ' + notes[0][:160] if notes else ''}) after {round(__import__('time').monotonic() - t0)}s")
            if "time budget" in str(exc) or "given up after" in str(exc) or attempt == 2:
                return None
            continue
        fr = got.get("framing") if isinstance(got, dict) else None
        if isinstance(fr, dict) and str(fr.get("decision") or "").strip():
            result, problems = _framing_from_answer(got, content)
            if not problems:
                why_out.append(f"attempt {attempt}: answered by {getattr(routed, 'last_route', '') or 'the pool'} in {round(__import__('time').monotonic() - t0)}s")
                break
            why_out.append(f"attempt {attempt}: rejected, not saved, asked again: " + "; ".join(problems) + f" (from {getattr(routed, 'last_route', '') or 'the pool'})")        # FOLLOW-UP 32 RF1
            got = None
            if attempt == 2:
                return None
            continue
        why_out.append(f"attempt {attempt}: the reply was not a usable framing (no 'decision'; keys: {', '.join(sorted(got)[:6]) if isinstance(got, dict) else type(got).__name__}) from {getattr(routed, 'last_route', '') or 'the pool'}")
        got = None
        if attempt == 2:
            return None
    if got is None:
        return None
    return result


def _framing_from_answer(got, content):
    """The framing record from the model's answer, plus the reasons it must not be saved ([] when fine)."""
    fr = got.get("framing")
    try:
        conf = max(0.0, min(1.0, float(fr.get("confidence"))))
    except (TypeError, ValueError):
        conf = None
    alts = fr.get("alternatives") if isinstance(fr.get("alternatives"), list) else [fr.get("alternatives")]
    per = {}
    for row in got.get("concepts") or []:
        if isinstance(row, dict) and isinstance(row.get("n"), int):
            per[row["n"]] = (str(row.get("framing") or "unclear")[:30].lower(), str(row.get("why") or "")[:200])
    count = len(content.get("concepts") or [])
    result = {"decision": str(fr.get("decision"))[:60].lower(), "who": str(fr.get("who") or "")[:120], "why": str(fr.get("why") or "")[:400], "confidence": conf,
            "alternatives": [str(a)[:160] for a in alts if a and str(a).lower() != "none"][:3], "derived_afterwards": False, "decided_afterwards_by_model": True,
            "per_concept": [per.get(n, ("unclear", ""))[0] for n in range(1, count + 1)], "evidence": [per.get(n, ("", ""))[1] for n in range(1, count + 1)]}
    result["per_concept"] = [_canonical_label(x) for x in result["per_concept"]]
    result["decision"] = _canonical_label(result["decision"], allow_mixed=True)
    distinct = {x for x in result["per_concept"] if x in FRAMING_VALUES and x != "unclear"}
    if result["decision"] == "mixed" and len(distinct) == 1 and not [x for x in result["per_concept"] if x not in FRAMING_VALUES]:
        # FOLLOW-UP 33 (BR-0006, Brief #37/#39): the model said 'mixed' but its OWN per-concept labels agree on one audience (recipient, recipient, unclear). The labels are the evidence: the
        # decision follows them, the confidence is lowered, and the reconciliation is written into the record so it can be checked. Nothing is hardcoded to a brand.
        only = next(iter(distinct))
        unclear_n = sum(1 for x in result["per_concept"] if x == "unclear")
        result["alternatives"] = (result["alternatives"] + [f"model first answered 'mixed'; its own per-concept labels agree on '{only}' ({unclear_n} unclear)"])[:3]
        result["decision"] = only
        if isinstance(result.get("confidence"), (int, float)):
            result["confidence"] = round(min(result["confidence"], 0.7), 2)
        result["reconciled_from_mixed"] = True
    return result, framing_problems(result)




def redecide_stored(store, slug, brand_name, client, limit=20, per_call=100, total=720, say=None):
    """Every saved brief whose framing was only worked out by code (or is missing) is decided by the model from its own evidence. FOLLOW-UP 30 (Brief #26/#27 hung for 42 minutes with an empty log): every model call is now given up after `per_call` seconds and the brief skipped (it is tried again next run), the whole pass stops after `total` seconds and says what it left, and a progress line is said BEFORE every call so a hang shows where it stopped. Returns [(id, decision, per_concept) or (id, None, reason)]; the brief text is never changed."""
    import time as _time
    say = say or (lambda line: None)
    started, out = _time.monotonic(), []
    todo = [r for r in store.list_briefs(slug)
            if (r.get("content") or {}).get("concepts") and (
                (not (r.get("framing") or {}).get("decided_afterwards_by_model")
                 and (not (r.get("framing") or {}).get("decision") or (r.get("framing") or {}).get("derived_afterwards")))
                or ((r.get("framing") or {}).get("decided_afterwards_by_model") and framing_problems(r.get("framing"))))]
    say(f"{slug}: framing re-decide: {len(todo)} saved brief(s) still carry a code-derived or missing framing; {per_call}s a call, {total}s in all, at most {limit}")
    for n, record in enumerate(todo, start=1):
        left = total - (_time.monotonic() - started)
        if len(out) >= limit or left < 5:
            say(f"{slug}: framing re-decide stopped: {len(todo) - n + 1} brief(s) left for the next run ({'the call limit' if len(out) >= limit else 'the time budget'} ended), nothing lost")
            break
        say(f"{slug}: {record['id']}: asking the model for its framing ({n} of {len(todo)}, {round(_time.monotonic() - started)}s used)")
        t0 = _time.monotonic()
        why = []
        got = redecide_framing(record, brand_name, client, timeout=min(per_call, left), why_out=why)
        if got is None:
            out.append((record["id"], None, f"no usable answer in {round(_time.monotonic() - t0)}s: the code-derived label stands and it is tried again next run. Why: " + (" | ".join(why) or "no reason was reported")))
            say(f"{slug}: {record['id']}: " + out[-1][2])
            continue
        record["framing"] = got
        store.write_brief(slug, record)
        out.append((record["id"], got["decision"], got["per_concept"]))
        say(f"{slug}: {record['id']}: framing re-decided from its own evidence: {got['decision']} ({', '.join(got['per_concept'])}) in {round(_time.monotonic() - t0)}s; {' | '.join(why)}")
    decided = sum(1 for o in out if o[1])
    say(f"{slug}: framing re-decide done: {decided} decided, {len(out) - decided} not answered, {max(0, len(todo) - len(out))} not reached, {round(_time.monotonic() - started)}s")
    return out


_OCCASIONS = {                                                                                     # ANSWERS K6: the occasion an ask names, and the words a hook may use for it
    "New Year": r"new[- ]?year(?:['\u2019]?s)?|\bnye\b|resolutions?|fresh start|year ahead|this year|next year|20\d\d",
    "Christmas": r"christmas|x-?mas|holiday(?:s)?|festive|santa|stocking",
    "Father's Day": r"father['\u2019]?s[- ]?day|fathers[- ]?day|\bdads?\b|\bfathers?\b",
    "Mother's Day": r"mother['\u2019]?s[- ]?day|mothers[- ]?day|\bmoms?\b|\bmums?\b|\bmothers?\b",
    "Valentine's Day": r"valentine(?:['\u2019]?s)?(?:[- ]?day)?|\bvday\b|\bv-day\b",
    "Black Friday": r"black[- ]friday|cyber[- ]monday|\bbfcm\b",
    "Halloween": r"halloween|spooky|costume",
    "Thanksgiving": r"thanksgiving|turkey day|friendsgiving",
    "Easter": r"easter",
    "back to school": r"back[- ]to[- ]school|school year|first day of school",
    "summer": r"summer",
    "winter": r"winter|cold (?:days?|nights?|weather)|snow",
}
_OCCASION_IN_ASK = {name: re.compile(r"(?<![A-Za-z])(?:" + rx.split("|")[0] + r")(?:['\u2019]?s)?(?![A-Za-z])", re.I) for name, rx in _OCCASIONS.items()}          # ANSWERS K REVIEW: whole words only ("Eastern region" is not Easter, "Summerfield" is not summer)


def ask_occasion(ask):
    """ANSWERS K6 (BR-0012 and BR-0013: the reviewer said every hook 'does not confirm the New Year comfort push' twice running): the occasion or season the ask names ('New Year', 'Father's Day' ...),
    or '' when it names none. Only the ask's own words count; the first occasion named wins."""
    text = " ".join(str(ask or "").split())
    found = [(m.start(), name) for name, rx in _OCCASION_IN_ASK.items() for m in [rx.search(text)] if m]
    return min(found)[1] if found else ""


def occasion_note(ask):
    occ = ask_occasion(ask)
    return (f"The ask names an occasion ({occ}): every hook and alt_hook must name {occ} or plainly point to it in its own words, so the first two seconds confirm the ask.") if occ else ""


def names_occasion(text, occ):
    return bool(occ) and bool(re.search(r"(?:" + _OCCASIONS[occ] + r")", str(text or ""), re.I))


def occasion_findings(brief, ask):
    """ANSWERS K6: when the ask names an occasion, a concept whose hook AND alt hook both leave it out gets a warning that names the concept, so the automatic revision (which is given every rule finding)
    is told which hook to rewrite; a warning, not an error, so a brief that is otherwise clean is never held back for it. Headline kinds (statics) are held on headline and subline instead. No occasion in
    the ask, no finding."""
    occ = ask_occasion(ask)
    if not occ:
        return []
    out = []
    for n, concept in enumerate(brief.get("concepts") or [], start=1):
        fields = ("headline", "subline") if brief.get("kind") in VALIDATORS.HEADLINE_KINDS else ("hook", "alt_hook")
        texts = [str(concept.get(f) or "") for f in fields if str(concept.get(f) or "").strip()]
        if texts and not any(names_occasion(t, occ) for t in texts):
            out.append({"where": f"concept {n} ({concept.get('name', '')})", "rule": "ask_occasion", "severity": "warning",
                        "message": f"the ask is for {occ} and this concept's {' and '.join(fields).replace('_', ' ')} never name it: rewrite the {fields[0].replace('_', ' ')} so it names {occ} or plainly points to it"})
    return out


def ask_findings(brief, ask):
    """F24 2.1 (Brief #20 was asked for 'a holiday gift for mums' and four of its five concepts spoke to men and dads and the reviewer alone noticed): when the ask names who the brief is for, EVERY concept must name that person
    somewhere in its own words. An error finding per concept that does not, so the repair pass is told which concept to rewrite, before the brief is saved. No audience in the ask, no finding."""
    who = ask_audience(ask)
    if not who:
        return []
    words = re.compile(r"\b(" + _AUDIENCE_WORDS[who] + r")\b", re.I)
    out = []
    for n, concept in enumerate(brief.get("concepts") or [], start=1):
        if not any(words.search(t) for t in _strings_of(concept)):
            out.append({"where": f"concept {n} ({concept.get('name', '')})", "rule": "ask_audience", "severity": "error",
                        "message": f"the ask is for {who}s and this concept never names or speaks to them: rewrite its hook, headline and script so it is plainly for them"})
    return out + role_findings(brief, ask)


_PROHIBITION = re.compile(r"^\W*(?:never|don'?t|do not|dont|avoid|no|not|without|nothing|stop|skip)\b", re.I)


_CLAUSES = re.compile(r"[.!?;\n]+|\s+\bbut\b\s+|\s+\binstead\b\s+|\s+\bthen\b\s+|\s+\band (?=(?:say|use|write|show|call|mention|add|include|put|try)\b)|\s*[-\u2013\u2014]+\s+(?=\w)|,\s*(?=(?:say|use|write|show|call|mention|add|include|put|try)\b)|:\s*", re.I)
_NOT_A_BAN = re.compile(r"^\W*(?:never mind|no problem|no worries|not only|not just|no matter|nothing but|without a doubt)\b", re.I)


def is_prohibition(line):
    """F26 2.16, closed in F29: a line that FORBIDS something. EVERY clause of it must open as a prohibition (never, don't, do not, avoid, no, not, without ...): 'Never say loungewear, say loungewear sets' or 'No problem: loungewear is soft' is NOT one, so a banned word cannot reach creators by riding behind a 'never'. 'Never mind' and 'no problem' are not prohibitions."""
    text = str(line or "")
    clauses = [c for c in _CLAUSES.split(text) if c and c.strip(" \t\"'()")]
    return bool(clauses) and all(_PROHIBITION.search(c) and not _NOT_A_BAN.search(c) for c in clauses)


def _without_quoted_bans(violations, line):
    """A 'never' (or Don'ts) line may QUOTE a banned word to forbid it ('never say loungewear'): the ban applies to what creators will say or show, not to the line that forbids it (BR-0010 failed on exactly this). Only a line that opens as a prohibition gets this; banned characters and every other rule still apply to it."""
    if not is_prohibition(line):
        return violations
    return [v for v in violations if v.rule != "banned_phrase"]


def refresh_after_swap(found, brief, ruleset, products, claims=()):
    """FOLLOW-UP 55 (Brief #56): the exact checks ran on the writer's text, THEN the long dashes and curly quotes were swapped for plain ones, and the old findings were kept, so the brief was held as 'needs review' (and Batch 3 refused it) over dashes that were no longer in it.
    Every banned-character finding is dropped and re-made from the text as it now stands; every other finding stays exactly as it was."""
    now = [{"where": v["where"], "rule": v["rule"], "severity": v["severity"], "message": v["message"]} for v in check_brief(brief, ruleset, products, claims) if v["rule"] == "banned_char"]
    kept = [v for v in found if not (isinstance(v, dict) and v.get("rule") == "banned_char")]
    return kept + now


def check_brief(brief, ruleset, products, claims=()):
    """Every rule broken by the brief, as [{where, rule, severity, message}]. Exact rules only: this is code, not opinion."""
    found = []

    def add(where, violations):
        for v in violations:
            found.append({"where": where, "rule": v.rule, "severity": v.severity, "message": v.message})

    for field in ("title", "objective", "audience", "key_message", "tone", "notes_for_creators"):
        add(field, rules_mod.check_text(ruleset, brief[field], scope="copy"))
    for n, concept in enumerate(brief["concepts"], start=1):
        label = f"concept {n} ({concept['name']})"
        add(f"{label} name", rules_mod.check_text(ruleset, concept["name"], scope="copy"))
        add(f"{label} hook", rules_mod.check_text(ruleset, concept["hook"], scope="hook"))
        if concept.get("alt_hook"):
            add(f"{label} alt hook", rules_mod.check_text(ruleset, concept["alt_hook"], scope="hook"))                         # the second hook obeys the same hook rules (the 'overalls' rule included)
        for field in ("angle", "tests"):
            if concept.get(field):
                add(f"{label} {field}", rules_mod.check_text(ruleset, concept[field], scope="copy"))
        for line in concept.get("never") or []:
            add(f"{label} never", _without_quoted_bans(rules_mod.check_text(ruleset, line, scope="copy"), line))
        for field in ("script", "visual_direction", "cta"):
            add(f"{label} {field.replace('_', ' ')}", rules_mod.check_text(ruleset, concept[field], scope="copy"))
        if concept["product"]:
            record = products.get(concept["product"])
            if record is None:
                found.append({"where": label, "rule": "unknown_product", "severity": "error",
                              "message": f"product '{concept['product']}' is not in the catalogue"})
            else:
                add(f"{label} product", rules_mod.check_product(ruleset, record))
    for field in ("dos", "donts", "deliverables"):
        for line in brief[field]:
            found_here = rules_mod.check_text(ruleset, line, scope="copy")
            add(field, [v for v in found_here if v.rule != "banned_phrase"] if field == "donts" else found_here)          # FOLLOW-UP 55 (Brief #56 listed loungewear, spa, self-care, wellness, rituals as errors): every line of the Don'ts list FORBIDS by its place in the brief, whatever its wording, so a banned word named there is the ban itself, not a use of it
    # what a creator will say or show must be true: every claim backed by the catalogue, the register or this brief's allowed list
    claim_rules = ruleset.rules.get("claim_rules") or {}
    everything = claimcheck.evidence_for(products.values())
    for field in ("title", "key_message"):
        add(field, claimcheck.check_text(brief[field], everything, claims, claim_rules))
    for n, concept in enumerate(brief["concepts"], start=1):
        label = f"concept {n} ({concept['name']})"
        record = products.get(concept["product"]) if concept["product"] else None
        evidence = claimcheck.evidence_for([record]) if record else everything
        for field in ("name", "hook", "script", "visual_direction", "cta"):
            add(f"{label} {field.replace('_', ' ')}", claimcheck.check_text(concept[field], evidence, claims, claim_rules))
    from . import youtube_lint                                                                                       # F17 item 33: a concept for YouTube is also linted (warnings only: nothing is blocked by it)
    for n, concept in enumerate(brief["concepts"], start=1):
        for f in youtube_lint.lint_concept(concept):
            found.append({"where": f"concept {n} ({concept['name']}) YouTube", "rule": f["rule"], "severity": f["severity"], "message": f["message"]})
    return _collapse_repeats(found)


def _collapse_repeats(found):
    """FOLLOW-UP 34 §2.4: the same claim_status warning ('licensed but its usage guidelines have not been received') was saved seven times for one claim. One line per claim now, with where it appears; errors and every other rule are untouched."""
    out, index = [], {}
    for f in found:
        if f["rule"] != "claim_status" or f["severity"] == "error":
            out.append(f)
            continue
        key = (f["rule"], f["message"])
        if key in index:
            index[key]["_where"].append(f["where"])
            continue
        index[key] = {**f, "_where": [f["where"]]}
        out.append(index[key])
    for f in out:
        places = f.pop("_where", None)
        if places and len(places) > 1:
            f["where"] = f"{places[0]} (and {len(places) - 1} more place(s): {'; '.join(places[1:4])}{'...' if len(places) > 4 else ''})"
    return out


def errors_of(violations):
    return [v for v in violations if v["severity"] == "error"]


def _violation_lines(violations):
    return "\n".join(f"- {v['where']}: {v['message']}" for v in violations)


HOOK_CALL_SECONDS = 240                                                                       # FOLLOW-UP 51: one hook-repair call may take at most this long (owner control: brief_hook_call_seconds; share of the budget: brief_hook_repair_share)
HOOK_REPAIR_SHARE = 0.25                                                                      # FOLLOW-UP 50 D4: hook repair may use at most a quarter of one brief's time budget
MIN_REVISION_SECONDS = 300                                                                     # F27 2.4: a revision and its review take minutes on the free pool: below this there is no point starting one
_CLOCK = {"deadline": None, "laps": [], "routes": [], "step": "writer", "hold": 0, "repair": False}                                                       # F27 2.4: one brief's wall-clock budget and the time each step took


def time_left():
    """Seconds left in this brief's budget (None when no budget is set)."""
    return None if _CLOCK["deadline"] is None else _CLOCK["deadline"] - time.monotonic()


def _roles():
    """{'writer': [...], 'reviewer': [...], 'reviser': [...]}: the provider/model that answered each call of this brief, by role (F27 7.3: the record names who wrote, who reviewed and who revised, not only whether the pool or Claude)."""
    out = {}
    for step, route in _CLOCK["routes"]:
        role = "reviser" if step.startswith("reviser") else step
        if route:
            out.setdefault(role, [])
            if route not in out[role]:
                out[role].append(route)
    return out


MAX_CALL_SECONDS = 540                                                                          # ANSWERS H5 (Brief #74, 25 Dec: the free pool used its 240 s, Claude was asked and was still writing when the 420 s ran out): 120 s more, all of it for Claude
CLAUDE_RESERVE_SECONDS = 300                                                                    # ANSWERS G N23 / H5: of a writer or reviser call's time, this much is kept for Claude, the last route, when Claude may be asked (at most 56% of a shorter call); the free pool keeps the same 240 s it had
CLAUDE_RESERVE_SHARE = 0.56                                                                    # 56% of the 540 s call is 302 s, so the 300 s cap holds and the free pool keeps exactly its 240 s


def lap(name, started):
    """Record how long a step took, so the next slow brief says where its time went."""
    _CLOCK["laps"].append((name, round(time.monotonic() - started)))


def _call_within_budget(claude, system, user, max_tokens, left):
    """F29 5.5: the 35-minute budget is REAL: one model call may not run past what is left of it. A call still running when the budget ends is given up (BriefError, which the revision loop turns into 'the version before it is kept', so the work done so far is saved and the summary says what was cut). With no budget the call is made directly, as before."""
    if left is None:
        return claude.json_task(system, user, max_tokens=max_tokens)
    import threading
    box = {}

    def _work():
        try:
            box["value"] = claude.json_task(system, user, max_tokens=max_tokens)
        except BaseException as exc:                                                       # noqa: BLE001 - handed back to the caller, never lost in the thread
            box["error"] = exc
    worker = threading.Thread(target=_work, daemon=True, name="budgeted-model-call")      # FOLLOW-UP 31 RF1: a DAEMON thread: a call given up on can no longer keep the whole process alive at exit (Brief #29/#30 ended their work at ~12 min but the step ran 24-37 min waiting for the abandoned calls)
    worker.start()
    worker.join(timeout=max(1.0, left))
    if worker.is_alive():
        share = _CLOCK.get("share")
        raise BriefError(f"this brief's time budget ended while the {_CLOCK.get('step') or 'model'} call was still running (it was given up after {max(1, round(left))} second(s); work saved so far is kept)"
                         + (f" [time split: the free pool up to {share[0]} s, then Claude, the last route, about {share[1]} s]" if share else ""))
    if "error" in box:
        raise box["error"]
    return box.get("value")


def counted_json(claude, budget, system, user, max_tokens, per_call=None):
    """F23 2.1: ONE model call for the brief that counts against the month's Claude limit only when CLAUDE answered it. The ranked free-pool lane is always asked first; Claude is the last route. When the
    month's allowance is gone the pool may still answer (Claude is simply not asked); only a pool with no usable answer AND no allowance left is the 'limit reached' error. Brief #19 failed because the
    count was taken before the pool was tried, so at 300 the pool was never reached. A pool answer is given back (it is not a Claude call). A plain client with no lanes keeps the old rule."""
    _warm = getattr(getattr(claude, "_routed", claude), "_router", None)
    if callable(_warm):
        try:
            _warm()                                                                              # ANSWERS K5 (Brief #79: the hook repair's pool client started its gateway INSIDE the call, after the pool's 106 s were counted, so no free route was asked and Claude answered alone): the pool is up before its time starts
        except Exception:                                                                        # noqa: BLE001 - a gateway that cannot start is said by the client itself; Claude still answers
            pass
    left = time_left()
    if left is not None and left <= 0:
        raise BriefError("this brief's time budget is used up, so no further model call was made")
    if left is not None and _CLOCK.get("hold") and not _CLOCK.get("repair") and str(_CLOCK.get("step", "")).startswith(("writer", "reviser")):
        left = max(30.0, left - float(_CLOCK["hold"]))                                           # FOLLOW-UP 54 (Brief #55: the revision took 1246 s and the hook repair after it found no time left): the writer and the reviser never take the time held back for hook repair
    if not per_call and not _CLOCK.get("repair") and str(_CLOCK.get("step", "")).startswith(("writer", "reviser")):
        per_call = MAX_CALL_SECONDS                                                              # FOLLOW-UP 56 (Brief #58: the reviser call ran 1294 s of the 35-minute budget and the hook repair then had no time: 0 of 6 hooks): one writer or reviser call is given up after this many seconds, the next provider of the lane is asked and the rest of the budget stays usable
    if per_call:                                                                                 # FOLLOW-UP 51 (Brief #49: ONE hook-repair call ran 1421 s through every failing provider in turn): a call may also be given its own limit, so a failing pool cannot use the whole brief budget
        left = float(per_call) if left is None else min(left, float(per_call))
    routed = getattr(claude, "_routed", claude)                                              # the job client wraps the routed one; the allowance belongs to the routed client
    pool = hasattr(routed, "allow_claude")
    claude_ok = budget.take()
    if not claude_ok and not pool:
        raise BriefError(getattr(budget, "stop_reason", lambda: "")() or f"the monthly Claude limit ({budget.cap} calls) is reached")          # ANSWERS-13: whichever limit hit first, said plainly
    _CLOCK["share"] = None
    if pool:
        routed.allow_claude = claude_ok
        routed.last_route = ""
        if hasattr(routed, "pool_stop_at"):                                                     # ANSWERS G N23 (Brief #72/#73: the free routes used all 420 s, so Claude, the last route, was cut off and no brief came out)
            routed.pool_stop_at = (time.monotonic() + max(30.0, left - min(CLAUDE_RESERVE_SECONDS, left * CLAUDE_RESERVE_SHARE))) if (claude_ok and left is not None) else None
            _CLOCK["share"] = ((round(max(30.0, left - min(CLAUDE_RESERVE_SECONDS, left * CLAUDE_RESERVE_SHARE))), round(min(CLAUDE_RESERVE_SECONDS, left * CLAUDE_RESERVE_SHARE)))
                               if (claude_ok and left is not None) else None)                  # ANSWERS H5: said in the error if the call still runs out, so the next failure names who had how long
    answered_by_claude = lambda: str(getattr(routed, "last_route", "")).startswith("claude")       # noqa: E731
    try:
        try:
            raw = _call_within_budget(claude, system, user, max_tokens, left)
        finally:
            if pool and hasattr(routed, "pool_stop_at"):
                routed.pool_stop_at = None                                                      # ANSWERS G N23: only this call is limited
    except ProviderError as exc:
        if claude_ok and pool and not answered_by_claude():
            budget.give_back()                                                               # Claude was never reached: not a Claude call
        if not claude_ok:
            raise BriefError(f"the free pool had no usable answer and the monthly Claude limit ({budget.cap} calls) is reached") from exc
        raise
    except Exception:                                                                        # F24 2.1 corner case: any other failure out of the pool (a bug, not a provider answer) is not a Claude call either
        if claude_ok and pool and not answered_by_claude():
            budget.give_back()
        raise
    if claude_ok and pool and not answered_by_claude():
        budget.give_back()                                                                   # the free pool answered: not a Claude call
    _CLOCK["routes"].append((_CLOCK["step"], str(getattr(routed, "last_route", "") or "")))             # F27 7.3: who ANSWERED this call (provider/model, or claude/model), by step
    return raw


HOOK_REPAIR_SYSTEM = ("You rewrite short video hooks so each one follows ONE of the known hook formulas listed. Keep each hook's meaning and every fact, name, number and offer in it exactly; add no new claim, number, offer or superlative. "
                      "A hook is spoken in about two seconds: at most 14 words. Answer JSON only: {\"concepts\": [{\"id\": string, \"hook\": string, \"formula\": the formula name you followed}]} with one entry per id given.")
# ANSWERS L5 (1 Jan 2027, Brief #80: every free route of the brief_revise_json lane was turned down and Claude, the last route, came back empty, so 0 of 6 hooks were repaired): the lane checks every pool
# answer against the brief's own shape (an object with a "concepts" list whose entries carry a "hook"), and the hook repair asked for {"hooks": [...]}, so EVERY free answer failed that check ("no route produced a
# usable answer") and was also counted against the provider's health. The repair now asks for its answer in the lane's shape ("concepts", each with its id and hook), so the ranked free routes can answer; an
# older answer under "hooks" is still read.
HOOK_REPAIR_ANSWER_KEYS = ("concepts", "hooks")


def _hook_targets(brief, library, kind=""):
    """[(id, concept number, field, text)] for every hook or alt hook that matches none of the known formulas (the validator bank's hook_no_formula warning), spoken kinds only."""
    if kind in VALIDATORS.HEADLINE_KINDS:
        return []
    out = []
    for n, c in enumerate(brief.get("concepts") or [], start=1):
        for field in ("hook", "alt_hook"):
            text = str(c.get(field) or "").strip()
            if text and library.classify(text, "instagram") is None:
                out.append((f"c{n}.{field}", n, field, text))
    return out


def hook_shapes_block(library, kind=""):
    """FOLLOW-UP 46 item 6 (the stronger generator): the writer is SHOWN the known hook formulas up front, so its first hooks already follow one (Brief #45 wrote six that matched none and needed repair). Spoken kinds only; '' for a headline kind or when no example is known.
    Examples show the SHAPE: the writer is told to copy no number, name or claim from them."""
    if kind in VALIDATORS.HEADLINE_KINDS or library is None:
        return ""
    shapes = [f"- {name}: {ex}" for platform, _fid, name, ex in library.examples() if platform == "instagram"][:14]
    if not shapes:
        return ""
    return ("Hook shapes: every spoken hook and alt_hook MUST follow ONE of these formulas, in at most 14 words. The examples show the shape only: copy no number, name, offer or claim from them.\n" + "\n".join(shapes))


EMPTY_REWRITE = "no rewrite came back (the answer was empty)"


def _refused_call(exc):
    """ANSWERS L5: True when a ProviderError says the call was NOT made (the monthly Claude limit, the dollar caps, the allowance): the repair stops, as before. An empty or unusable answer is not a refusal."""
    low = str(exc).lower()
    return any(w in low for w in ("not asked", "limit is reached", "limit reached", "dollar cap", "allowance"))


HOOK_REPAIR_ROUNDS = 3                                                                                  # item 6: a hook that still matches no formula is asked again (with what was wrong), then one at a time; every round stays inside the brief's call budget and time


def _hook_round(brief, library, ruleset, claude, budget, targets, why_by_id, shapes, call_seconds=None, ask=""):
    """One repair call for `targets`. Returns (changed list, {id: why kept}); raises nothing: a call that could not be made keeps every hook and says why."""
    user = "Known hook formulas (name: worked example):\n" + "\n".join(shapes) + "\n\nHooks to rewrite (id: text; the concept's script starts: ...):\n" + "\n".join(
        f"{i}: {t}  | length: {len(t.split())} words, the rewrite must be at most {min(14, max(8, len(t.split()) + 3))} words | script: {str((brief['concepts'][n - 1].get('script') or ''))[:120]}" + (f"  | last time: {why_by_id[i]}" if why_by_id.get(i) else "") for i, n, _f, t in targets)
    occ = ask_occasion(ask)
    if occ:
        user += "\n\n" + occasion_note(ask)                                                             # ANSWERS K6: the rewrite keeps (or adds) the ask's occasion
    try:
        got = counted_json(claude, budget, HOOK_REPAIR_SYSTEM, user, 700, **({"per_call": call_seconds} if call_seconds else {}))
    except ProviderError as exc:                                                                          # ANSWERS L5 (Brief #80: "Claude: the answer had no text" ended the whole repair after ONE call)
        if _refused_call(exc):
            return [], {i: f"the rewrite could not be asked ({exc.__class__.__name__}: {str(exc)[:80]})" for i, _n, _f, _t in targets}
        return [], {i: f"{EMPTY_REWRITE} ({exc.__class__.__name__}: {str(exc)[:80]})" for i, _n, _f, _t in targets}          # an empty answer is NO answer: the next round asks the ranked lane again (free routes first, Claude last)
    except Exception as exc:                                                                              # noqa: BLE001 - a failed repair leaves the hooks as written
        return [], {i: f"the rewrite could not be asked ({exc.__class__.__name__}: {str(exc)[:80]})" for i, _n, _f, _t in targets}
    entries = next((got.get(k) for k in HOOK_REPAIR_ANSWER_KEYS if isinstance(got.get(k), list)), []) if isinstance(got, dict) else []
    answers = {str(h.get("id")): h for h in entries if isinstance(h, dict)}
    changed, kept_why = [], {}
    digits = lambda x: set(re.findall(r"\d+", x))                                                       # noqa: E731
    for ident, n, field, old in targets:
        new = " ".join(str((answers.get(ident) or {}).get("hook") or "").split())
        if not new:
            kept_why[ident] = "no rewrite came back"
        elif len(new.split()) > 14:
            kept_why[ident] = f"the rewrite was {len(new.split())} words"
        elif not digits(new) <= digits(old):
            kept_why[ident] = "the rewrite added a number"
        elif occ and names_occasion(old, occ) and not names_occasion(new, occ):
            kept_why[ident] = f"the rewrite dropped the ask's occasion ({occ})"
        elif [v for v in rules_mod.check_text(ruleset, new, scope="hook") if v.severity == "error"]:
            kept_why[ident] = "the rewrite broke a text rule"
        elif library.classify(new, "instagram") is None:
            kept_why[ident] = "the rewrite still matches no formula"
        else:
            brief["concepts"][n - 1][field] = new
            changed.append(f"{ident} now follows '{library.classify(new, 'instagram')['name']}'")
    return changed, kept_why


def repair_hooks(brief, library, ruleset, claude, budget, limit=6, rounds=HOOK_REPAIR_ROUNDS, max_seconds=None, call_seconds=None, ask=""):
    """FOLLOW-UP 35 §2.3 / FOLLOW-UP 45 item 6 (Brief #45: 6 hook_no_formula, repair blocked): the reviser lane is asked to rewrite the hooks that match no formula so they follow a formula it names.
    Round 1 asks for all of them; round 2 asks again only for those still unrecognised and says why each failed; round 3 asks one hook at a time. A rewrite is KEPT only when the library recognises it, the text rules find no error and it carries no number the old hook did not have.
    A round whose call cannot be made (budget, time, no provider) ends the repair and says so. Returns (notes, changed count)."""
    targets = sorted(_hook_targets(brief, library, brief.get("kind", "")), key=lambda t: (len(str(t[-1]).split()), str(t[0])))[:limit]          # FOLLOW-UP 61 item 2 (Brief #65: 0 of 2 repaired): SHORTEST first, so the cheapest repairs land before the time share runs out
    if not targets:
        return ["hook repair: every hook matches a known formula (0 needed repair)"], 0
    shapes = [f"- {name}: {ex}" for platform, _fid, name, ex in library.examples() if platform == "instagram"][:14]
    total, all_changed, why = len(targets), [], {}
    used = 0
    _CLOCK["step"] = "hook repair"                                                                  # FOLLOW-UP 58: the record and the time-budget message name the right step (Brief #63 said 'writer call' for a hook-repair call)
    _CLOCK["repair"] = True                                                                         # FOLLOW-UP 54: inside hook repair the held-back time is released to it (cleared again by the next writer/reviser step)
    started_at, timed_out = time.monotonic(), False                      # FOLLOW-UP 50 D4: hook repair has its own share of the brief's time, so it can never use the whole budget before the reviewer and the revision have run
    for rnd in range(1, max(1, rounds) + 1):
        todo = [t for t in targets if t[0] not in {c.split(" ")[0] for c in all_changed}]
        if not todo:
            break
        groups = [todo] if rnd < 3 else [[t] for t in todo]                     # FOLLOW-UP 61 item 2: with only one or two hooks each is asked on its own, shortest first, and each answer is kept the moment it arrives (the brief is changed in place per hook)
        stop = False
        for grp in groups:
            if max_seconds is not None and time.monotonic() - started_at > max_seconds:
                timed_out, stop = True, True
                break
            used += 1
            changed, kept = _hook_round(brief, library, ruleset, claude, budget, grp, why, shapes, call_seconds=(min(call_seconds, max_seconds) if (call_seconds and max_seconds is not None) else (call_seconds or max_seconds)), **({"ask": ask} if ask else {}))
            all_changed += changed
            why = {**why, **kept}
            print(f"hook repair: checkpoint: round {rnd}, {', '.join(t[0] for t in grp)} ({', '.join(str(len(str(t[-1]).split())) for t in grp)} words): {len(changed)} kept now, {len(all_changed)} of {total} repaired so far, {round(time.monotonic() - started_at)} s used" + (f"; {'; '.join(f'{k}: {v}' for k, v in kept.items())}" if kept else ""), flush=True)
            if any("could not be asked" in v for v in kept.values()):
                stop = True
                break
        if stop:
            break
    left = {i: w for i, w in why.items() if i not in {c.split(" ")[0] for c in all_changed}}
    line = (f"hook repair: {total} hook(s) matched no known formula; {len(all_changed)} rewritten in {used} call(s)" + (" (" + "; ".join(all_changed) + ")" if all_changed else "")
            + (f"; kept as written: {'; '.join(f'{i}: {w}' for i, w in left.items())}" if left else "")
            + (f"; STOPPED after {round(time.monotonic() - started_at)} s: hook repair may use only {round(max_seconds)} s of the brief's time so the reviewer and the revision still run" if timed_out else ""))
    return [line], len(all_changed)


def gap_lines(brief, kind="", reviews_available=True):
    """FOLLOW-UP 45 item 6: what the brief left empty or repeated, said plainly. A concept with no customer quote while stored reviews exist, a cuts concept with no clips and one reference carrying more than half the concepts are named (counted from the saved text; nothing is judged or changed)."""
    concepts = [c for c in (brief.get("concepts") or []) if isinstance(c, dict)]
    out = []
    if reviews_available:
        empty = [str(n) for n, c in enumerate(concepts, start=1) if not str((c.get("quote") or {}).get("text") or "").strip()]
        if empty and kind != "headline":
            out.append(f"gap: concept {', '.join(empty)} carry no customer quote although stored reviews exist")
    if kind == "cuts":
        no_clips = [str(n) for n, c in enumerate(concepts, start=1) if not c.get("clips")]
        if no_clips:
            out.append(f"gap: cuts concept {', '.join(no_clips)} list no clips")
    if len(concepts) >= 3:
        count = {}
        for c in concepts:
            for r in set(c.get("references") or []):
                count[r] = count.get(r, 0) + 1
        top = [(r, k) for r, k in count.items() if k * 2 > len(concepts)]
        if top:
            r, k = sorted(top, key=lambda x: -x[1])[0]
            out.append(f"gap: reference {r} is the base of {k} of {len(concepts)} concepts (more than half)")
    return out


def write_brief(claude, brand, ask, items, products, ruleset, settings, budget, extras="", revise=None, shapes=""):
    """One model's brief: write, check against the rules and the ask, repair (up to settings.brief_repair_passes passes, each one only if the last one left a rule error). Returns (brief, violations, notes, calls used).
    The writer is the ranked list for this job (lane brief_json: best measured first, backups behind it, Claude last); `revise` is {'brief': the previous brief, 'problems': [...]}: the brief is then revised, not written afresh."""
    claude = SR.for_job(claude, "brief_revise" if revise else "brief")                            # FOLLOW-UP 32 RF3: a revision asks its OWN ranked lane
    ids, handles = {i["id"] for i in items}, set(products)
    calls, notes = 0, []
    calls += 1
    try:
        prompt = build_prompt(brand, ask, items, products, ruleset, settings.brief_max_concepts, extras) + ("\n\n" + shapes if shapes else "")
        if revise:
            prompt += ("\n\nThe brief to revise:\n" + json.dumps(revise["brief"], ensure_ascii=False)[:9000] + "\n\nProblems found by the checks and the independent reviewer (fix each):\n"
                       + "\n".join(f"- {p}" for p in revise["problems"][:40]))
        _minutes = getattr(settings, "brief_budget_minutes", 0) or 0
        _cap = {} if revise or not _minutes else {"per_call": _minutes * 60 * min(100, max(10, int(getattr(settings, "brief_writer_percent", 60)))) / 100}          # FOLLOW-UP 53: the first draft is held to its share of the brief's budget; passed only when set (the fakes in the tests take no such argument)
        raw = counted_json(claude, budget, BRIEF_SYSTEM + (REVISE_ADDENDUM if revise else ""), prompt, 6000, **_cap)
    except ProviderError as exc:
        raise BriefError(f"Claude could not write the brief: {exc}") from exc
    try:
        brief, fixes = clean_brief(raw, ids, handles, settings.brief_max_concepts)
    except BriefError as exc:
        if "no usable concepts" not in str(exc) or calls >= settings.brief_max_calls:
            raise
        calls += 1                                                                                          # one re-ask that says what was wrong with the answer (Brief #13 failed here with no second chance)
        try:
            raw = counted_json(claude, budget, BRIEF_SYSTEM + (REVISE_ADDENDUM if revise else ""), prompt + f"\n\nYour previous answer was rejected ({exc}). Reply with ONE JSON object whose top-level key \"concepts\" is a list of at least 3 concept objects, each with a non-empty \"hook\".", 6000)
        except ProviderError as err:
            raise BriefError(f"Claude could not write the brief: {err}") from err
        brief, fixes = clean_brief(raw, ids, handles, settings.brief_max_concepts)
        fixes = ["the first answer had no usable concepts; one re-ask fixed it"] + fixes
    notes += fixes
    _swapped = normalise_typography(brief)                                              # FOLLOW-UP 55: the dash swap is code, so it runs BEFORE the first check: Brief #56 sent 11 dash errors to a model repair call that ran 1119 s and used the time the revision needed
    if _swapped:
        notes.append(f"{_swapped} typographic mark(s) swapped for plain ones before the first check (no model call spent on them)")
    violations = check_brief(brief, ruleset, products, brand.claims) + ask_findings(brief, ask)
    passes = 0
    while errors_of(violations) and passes < settings.brief_repair_passes:
        # F24 2.1: repaired until no rule or claim error is left, a pass makes it worse or the call limit is used (it was one pass, so Brief #20 kept a banned word)
        if not (calls < settings.brief_max_calls and (budget.left > 0 or hasattr(getattr(claude, "_routed", claude), "allow_claude"))):
            notes.append("no Claude call was left for a repair pass" if passes == 0 else f"no model call was left for repair pass {passes + 1}")
            break
        passes += 1
        calls += 1
        try:
            raw = counted_json(claude, budget, REPAIR_SYSTEM, f"{claim_lines(brand, ruleset, products)}\n\nThe ask: {' '.join(str(ask).split())}\n\nRules:\n{_rules_text(ruleset)}\n\nProblems to fix:\n{_violation_lines(errors_of(violations))}"
                                               f"\n\nBrief:\n{json.dumps(brief, ensure_ascii=False)}", 6000)
            fixed, more = clean_brief(raw, ids, handles, settings.brief_max_concepts)
            normalise_typography(fixed)
            again = check_brief(fixed, ruleset, products, brand.claims) + ask_findings(fixed, ask)
        except (ProviderError, BriefError) as exc:
            notes.append(f"the repair pass failed ({exc}); the first version is kept" if passes == 1 else f"repair pass {passes} failed ({exc}); the version before it is kept")
            break
        if len(errors_of(again)) <= len(errors_of(violations)):
            stuck = len(errors_of(again)) == len(errors_of(violations))                                 # the same number of errors: this pass is kept, but a second one asking the same would only repeat itself
            brief, violations = fixed, again
            notes += more
            notes.append(("one repair pass" if passes == 1 else f"repair pass {passes}") + f": {_left_text(violations)} (rules and claims only; the validator bank and the reviewer run after the repair and are counted in the summary line)")
            if stuck:
                break
        else:
            notes.append("the repair made the brief worse and was not used" if passes == 1 else f"repair pass {passes} made the brief worse and was not used")
            break
    return brief, violations, notes, calls


_SHOWN_FIELDS = ("hook", "alt_hook", "script", "cta", "angle", "visual_direction", "name")


def shown_text(brief):
    """Every text a creator is shown (NOT the dos, don'ts and never lists, which tell them what to avoid): the one place a claim or quote can actually be made."""
    parts = [str(brief.get(k) or "") for k in ("title", "key_message", "objective", "offer")]
    for c in brief.get("concepts", []) or []:
        parts += [str(c.get(f) or "") for f in _SHOWN_FIELDS]
        parts.append(str((c.get("quote") or {}).get("text") or ""))
    return " ".join(parts).casefold()


def _norm_quote(text):
    return " ".join(str(text or "").split()).casefold()


def quotes_used_before(records, skip_id=""):
    """{normalised quote text: brief id} for every customer quote already used by a SAVED brief of the brand (the brief being revised is skipped)."""
    used = {}
    for rec in records:
        if rec.get("id") == skip_id:
            continue
        for c in ((rec.get("content") or {}).get("concepts") or []):
            text = _norm_quote((c.get("quote") or {}).get("text"))
            if text:
                used.setdefault(text, rec.get("id", "?"))
    return used


def enforce_variety(brief, stored_reviews, used_before):
    """FOLLOW-UP 32 (Harish decided ENFORCE, 2026-12-14): no customer quote is silently reused. A concept whose quote is the same as an earlier concept's in this brief, or as one in a saved brief of the brand, gets a DIFFERENT stored review quote (word for word from a real review, five stars, the same pick as the writer was offered), and every replacement is reported. When no different verified quote exists the quote is kept AND the reuse is reported (never invented). Returns the report lines."""
    concepts = [c for c in (brief.get("concepts") or []) if isinstance(c, dict)]
    report, seen, changed = [], {}, 0
    pool = REVIEWS.pick_for_prompt(stored_reviews, (), limit=10000)
    taken = {_norm_quote((c.get("quote") or {}).get("text")) for c in concepts if (c.get("quote") or {}).get("text")}
    for n, c in enumerate(concepts, start=1):
        q = c.get("quote") or {}
        key = _norm_quote(q.get("text"))
        if not key:
            continue
        reason = f"the same quote as concept {seen[key]} of this brief" if key in seen else (f"already used in saved brief {used_before[key]}" if key in used_before else "")
        if not reason:
            seen[key] = n
            continue
        pick = next((r for r in pool if _norm_quote(REVIEWS.squash(r["body"])) not in taken and _norm_quote(REVIEWS.squash(r["body"])) not in used_before and _norm_quote(REVIEWS.squash(r["body"])) not in seen), None)
        if pick is None:
            report.append(f"variety: concept {n} reuses a quote ({reason}); no different verified review quote is left in the stored reviews, so it is KEPT and reported here, never invented")
            continue
        new_text = REVIEWS.squash(pick["body"])
        c["quote"] = {"review_id": pick["id"], "text": new_text}
        taken.add(_norm_quote(new_text))
        seen[_norm_quote(new_text)] = n
        changed += 1
        report.append(f"variety: concept {n}'s quote was {reason}: replaced by a different one, word for word from stored review {pick['id']}")
    if not changed and not report:
        report.append(f"variety: no customer quote is repeated inside this brief or against {len(used_before)} quote(s) in the brand's saved briefs (0 replaced)")
    return report


_FEMALE_WORDS = re.compile(r"\b(mum|mom|mother|mama|wife|girlfriend|sister|daughter|grandma|grandmother|nana|aunt|auntie|her|she|women|woman|ladies|lady|girls?)\b", re.I)
_MALE_WORDS = re.compile(r"\b(dad|father|papa|husband|boyfriend|brother|son|grandpa|grandfather|uncle|him|he|his|men|man|guys?|boys?)\b", re.I)


_COMPLAINT = re.compile(r"\b(late|delay(ed)?|slow|never arrived|arrived (late|damaged|broken)|wrong|damaged|broken|refund|return(ed)?|disappoint(ed|ing)|terrible|awful|worst|poor quality|fell apart|did ?n[o']?t fit|does ?n[o']?t fit|too (small|big|tight|loose)|waiting|waited|cancel(l?ed)?|complain|not happy|unhappy|rip(ped)?|shrunk|faded)\b", re.I)


def quote_is_praise(text):
    """FOLLOW-UP 51 (Brief #49: a delivery complaint carried a 5-star label and was used as a customer quote): a quote that carries a complaint (late, damaged, refund, disappointed, too small ...) is not used as praise, whatever its star rating."""
    return not _COMPLAINT.search(str(text or ""))


_AUD_WORDS = (("kids", re.compile(r"\b(kids?|child(?:ren)?|toddlers?|babies|baby|boys?|girls?|youth|infant)\b", re.I)),
              ("men", re.compile(r"\b(men'?s|mens|male|for him|boyfriend|husband)\b", re.I)),
              ("women", re.compile(r"\b(women'?s|womens|ladies|female|for her|girlfriend|maternity)\b", re.I)))


def product_audience(record):
    """FOLLOW-UP 52: the audience a catalogue product states in its OWN words (title, type, tags): 'kids', 'men', 'women', or '' when it states none. Code reads only explicit words; nothing is guessed and nobody has to tag anything by hand."""
    text = " ".join(str((record or {}).get(k) or "") for k in ("title", "product_type", "type")) + " " + " ".join(str(t) for t in ((record or {}).get("tags") or []))
    for label, rx in _AUD_WORDS:
        if rx.search(text):
            return label
    return ""


def product_fit_notes(brief, products, ask):
    """A WARNING (never an error) when a concept's product says it is for another person than the ask names (a men's product for a mum, a kids' one for an adult recipient). A person decides."""
    ask_f, ask_m = bool(_FEMALE_WORDS.search(ask or "")), bool(_MALE_WORDS.search(ask or ""))
    out = []
    for n, c in enumerate([c for c in (brief.get("concepts") or []) if isinstance(c, dict)], start=1):
        rec = products.get(str(c.get("product") or ""))
        aud = product_audience(rec) if rec else ""
        if aud == "men" and ask_f and not ask_m:
            out.append(f"product fit warning: concept {n}'s product '{rec.get('title', '')[:50]}' is described as men's in the catalogue but the ask names a female recipient; a person should check")
        elif aud == "women" and ask_m and not ask_f:
            out.append(f"product fit warning: concept {n}'s product '{rec.get('title', '')[:50]}' is described as women's in the catalogue but the ask names a male recipient; a person should check")
        elif aud == "kids" and (ask_f or ask_m) and not re.search(r"\b(kids?|child(?:ren)?|toddlers?|babies|baby|boys?|girls?|son|daughter)\b", ask or "", re.I):
            out.append(f"product fit warning: concept {n}'s product '{rec.get('title', '')[:50]}' is described as for kids in the catalogue but the ask names an adult recipient; a person should check")
    return out


def quote_fits_recipient(text, ask):
    """FOLLOW-UP 50 D4: Brief #48 (a gift for 'mum') kept a quote that said 'he put it on'. When the ask names a female recipient (or a male one) and the quote speaks only about the other sex, it does not fit. Works from the ask's own words and the quote's pronouns; an ask that names no one, or a quote with no pronoun, always fits."""
    ask_f, ask_m = bool(_FEMALE_WORDS.search(ask or "")), bool(_MALE_WORDS.search(ask or ""))
    if ask_f == ask_m:
        return True
    q_f, q_m = bool(re.search(r"\b(she|her|hers)\b", text or "", re.I)), bool(re.search(r"\b(he|him|his)\b", text or "", re.I))
    if ask_f:
        return not (q_m and not q_f)
    return not (q_f and not q_m)


def fill_gaps(brief, stored_reviews, used_before, footage_clips=(), kind="", fill_quotes=True, fill_clips=True, ask=""):
    """FOLLOW-UP 46 item 6: a gap the writer left is FILLED from real material, never invented, and every fill is reported. A concept with no customer quote gets a different stored review quote (the same five-star pick as the writer was offered, word for word,
    not used by another concept or in a saved brief); a CUTS concept with no clips gets the footage clips not yet used by any concept (the first seconds of each, up to 4 s; when all are used, the least used). With nothing to fill from, the gap stays and the line says so.
    Owner controls: brief_fill_quotes, brief_fill_clips (ON by default). Returns the report lines."""
    concepts = [c for c in (brief.get("concepts") or []) if isinstance(c, dict)]
    out = []
    if fill_quotes and kind != "headline":
        pool = REVIEWS.pick_for_prompt(stored_reviews, (), limit=10000)
        for n, c in enumerate(concepts, start=1):
            qt = str((c.get("quote") or {}).get("text") or "")
            if qt.strip() and not quote_is_praise(qt):
                out.append(f"quote swapped: concept {n}'s quote carries a complaint, not praise ('{qt[:60]}...'); it is replaced by a stored praise quote")
                c["quote"] = None
            elif qt.strip() and not quote_fits_recipient(qt, ask):
                out.append(f"quote swapped: concept {n}'s quote speaks about the other sex than the ask's recipient ('{qt[:60]}...'); it is replaced by a stored quote that fits")
                c["quote"] = None
        taken = {_norm_quote((c.get("quote") or {}).get("text")) for c in concepts if (c.get("quote") or {}).get("text")}
        for n, c in enumerate(concepts, start=1):
            if str((c.get("quote") or {}).get("text") or "").strip():
                continue
            same_product = [r for r in pool if c.get("product") and r.get("handle") == c.get("product")]
            pick = next((r for r in (same_product or pool) if quote_is_praise(REVIEWS.squash(r["body"])) and quote_fits_recipient(REVIEWS.squash(r["body"]), ask) and _norm_quote(REVIEWS.squash(r["body"])) not in taken and _norm_quote(REVIEWS.squash(r["body"])) not in used_before), None)
            if pick is None:
                if pool:
                    out.append(f"gap kept: concept {n} has no customer quote and no different verified review quote is left (never invented)")
                continue
            text = REVIEWS.squash(pick["body"])
            c["quote"] = {"review_id": pick["id"], "text": text}
            taken.add(_norm_quote(text))
            out.append(f"gap filled: concept {n} had no customer quote: given one word for word from stored review {pick['id']}")
    if fill_clips and kind not in ("cuts", "headline") and any(not c.get("clips") for c in concepts):
        out.append(f"clips: not filled because clips belong to a cuts brief (this brief is '{kind or 'video'}'); an empty clips list here is by design")
    elif fill_clips and kind == "cuts" and not footage_clips:
        out.append("gap kept: cuts brief has no clips and the brand's footage inventory is empty or unreadable, so nothing could be attached (never invented)")
    if fill_clips and kind == "cuts" and footage_clips:
        use = {}
        for c in concepts:
            for part in c.get("clips") or []:
                use[part.get("clip")] = use.get(part.get("clip"), 0) + 1
        for n, c in enumerate(concepts, start=1):
            if c.get("clips"):
                continue
            usable = [x for x in footage_clips if float(x.get("seconds") or 0) > 0]
            if not usable:
                out.append(f"gap kept: cuts concept {n} lists no clips and the footage inventory has no clip with a length")
                continue
            order = sorted(usable, key=lambda x: (use.get(x["id"], 0), usable.index(x)))
            chosen = order[:3]
            c["clips"] = [{"clip": x["id"], "start": 0.0, "end": round(min(4.0, float(x["seconds"])), 1)} for x in chosen]
            for x in chosen:
                use[x["id"]] = use.get(x["id"], 0) + 1
            out.append(f"gap filled: cuts concept {n} listed no clips: given the first seconds of {', '.join(x['id'] for x in chosen)} from the footage inventory (a person can re-cut them)")
    return out


def diversity_line(brief):
    """F29 5.5: how different the concepts are, stated in the summary: distinct references, distinct quotes and distinct hooks across the concepts. Two concepts built on the same reference AND the same quote are named as repeats. Counted from the saved text, never judged."""
    concepts = [c for c in (brief.get("concepts") or []) if isinstance(c, dict)]
    if not concepts:
        return ""
    refs = [tuple(sorted(str(r) for r in (c.get("references") or []))) for c in concepts]
    quotes = [" ".join(str((c.get("quote") or {}).get("text") or "").split()).casefold() for c in concepts]
    hooks = [" ".join(str(c.get("hook") or "").split()).casefold() for c in concepts]
    same = [f"{a + 1} and {b + 1}" for a in range(len(concepts)) for b in range(a + 1, len(concepts)) if refs[a] and refs[a] == refs[b] and quotes[a] == quotes[b]]
    return (f"concept variety: {len(concepts)} concept(s) use {len(set(refs))} different reference set(s), {len({q for q in quotes if q})} different quote(s) and {len(set(hooks))} different hook(s)"
            + (f"; REPEATS (same references and same quote): concept {', '.join(same[:3])}" if same else ""))


def reviewer_facts(brief, stored_reviews, violations):
    """F25 2.4: what the tool's own exact checks already established, told to the reviewer so it does not 'find' it again. Only facts that are true of THIS brief are stated."""
    facts = []
    for n, c in enumerate(brief.get("concepts", []) or [], start=1):
        q = c.get("quote") or {}
        if q.get("text") and not REVIEWS.check_quotes({"concepts": [c]}, stored_reviews):
            facts.append(f"concept {n}'s quote is word for word from stored review {q.get('review_id')} (verified by the tool, not invented)")
    if not errors_of(violations):
        facts.append("the claims gate found no endorsement, award, ranking, 'as seen on' or invented-quote claim in any text")
    return facts


def findings_added_by_swap(before, brief, ruleset, products, claims=()):
    """ANSWERS M REVIEW (R1, 2 Jan 2027): the exact checks ran on the text BEFORE the reviewer's word swaps (M11), so a word the reviewer asked for that breaks a rule of the brief (a banned phrase in a hook, a
    banned character, a claim) was never checked. The same exact checks on the brief as it now stands; only a finding that was NOT there before the swaps is returned, so no earlier finding is dropped or doubled."""
    def key(v):
        return (str(v.get("where")), str(v.get("rule")), str(v.get("message")))
    seen = {key(v) for v in before or [] if isinstance(v, dict)}
    return [v for v in check_brief(brief, ruleset, products, claims) if key(v) not in seen]


_SWAP_ISSUE = re.compile(r"^'(?P<find>[^']{2,40})' reads as AI-written \([^)]*\); say '(?P<say>[^']{1,40})'\.?$")
_SWAP_WHERE = re.compile(r"^Concept (?P<n>\d+)\b.*?\b(?P<field>name|hook|alt_hook|script|cta|angle|tests|visual_direction)$")
_SWAP_TOP = ("title", "key_message", "objective")


def apply_reviewer_word_swaps(review, brief):
    """ANSWERS M11 (Brief #81, BR-0015: the only reviewer problems were "'showcase' reads as AI-written (verbs); say 'show'" in concept 5's name and tests; the automatic revision rewrote the whole brief,
    came back with more reviewer problems and was not used, so the brief stayed 'needs review'): a reviewer problem that is ONLY a word swap it names itself ("'X' reads as AI-written ...; say 'Y'"), in one
    named field of one concept (or the title, key message or objective), is made by the tool, exactly as the reviewer asked: whole words only, the first letter's case kept, and never in a field that holds a quotation.
    The problem is then settled and set aside with a note; when no other problem is left, the verdict becomes pass, said plainly. Anything else the reviewer said is left as it was. Returns (review, notes)."""
    problems = (review or {}).get("problems") or []
    if not problems or review.get("verdict") != "revise":
        return review, []
    keep, done = [], []
    concepts = brief.get("concepts") or []
    for p in problems:
        issue, where = " ".join(str(p.get("issue", "")).split()), " ".join(str(p.get("where", "")).split())
        m, w = _SWAP_ISSUE.match(issue), _SWAP_WHERE.match(where)
        top = where.lower().replace(" ", "_") if where.lower().replace(" ", "_") in _SWAP_TOP else ""
        holder, field = None, ""
        if m and w and 1 <= int(w.group("n")) <= len(concepts) and isinstance(concepts[int(w.group("n")) - 1], dict):
            holder, field = concepts[int(w.group("n")) - 1], w.group("field")
        elif m and top:
            holder, field = brief, top
        text = holder.get(field) if holder is not None else None
        if not isinstance(text, str) or re.search(r'["\u201c\u201d]', text):          # a field that holds a quotation is never touched (a customer's words stay word for word)
            keep.append(p)
            continue
        find, say = m.group("find"), m.group("say")
        rx = re.compile(r"(?<![A-Za-z])" + re.escape(find) + r"(?![A-Za-z])", re.I)
        new = rx.sub(lambda mm: (say[:1].upper() + say[1:]) if mm.group(0)[:1].isupper() else say, text)
        if new == text:
            keep.append(p)
            continue
        holder[field] = new
        done.append(f"{where}: '{find}' -> '{say}'")
    if not done:
        return review, []
    out = dict(review, problems=keep)
    if not keep:
        out["verdict"] = "pass"
        out["why"] = ("every reviewer problem was a word swap the reviewer named itself, and the tool made each one exactly as asked" + (f"; {review['why']}" if review.get("why") else ""))
    return out, ["reviewer word swap(s) made by the tool exactly as the reviewer asked (whole words, never in a quote): " + "; ".join(done) + ("; no reviewer problem is left, so the verdict is pass" if not keep else f"; {len(keep)} other reviewer problem(s) stay")]


def drop_contradicted(review, brief, stored_reviews, violations):
    """F25 2.4: reviewer problems the tool's exact checks contradict are set aside, never silently: returns (review, [what was set aside and why]).
    A quote problem is set aside when every quote in the brief verifies word for word; a claim problem that names a phrase is set aside when no text a creator is shown contains that phrase (it can only be in a Don'ts line). The verdict becomes a pass only when nothing else is left."""
    problems = (review or {}).get("problems") or []
    if not problems or review.get("verdict") != "revise":
        return review, []
    quote_ok = not any(str(v.get("rule", "")).startswith("quote") for v in violations) and not REVIEWS.check_quotes(brief, stored_reviews)
    shown = shown_text(brief)
    keep, dropped = [], []
    for p in problems:
        said = f"{p.get('where', '')} {p.get('issue', '')}".casefold()
        phrases = [m.group(1).strip().casefold() for m in re.finditer(r"['\"]([^'\"]{4,80})['\"]", p.get("issue", ""))]
        if quote_ok and "quote" in said and ("invent" in said or "verif" in said or "unverified" in said):
            dropped.append(f"{p.get('where', '')}: {p.get('issue', '')} (every quote in the brief is word for word from a stored review)")
        elif phrases and any(w in said for w in ("claim", "unverif", "endorse", "as seen")) and all(ph not in shown for ph in phrases):
            dropped.append(f"{p.get('where', '')}: {p.get('issue', '')} (no text a creator is shown contains that phrase; it is only in a Don'ts line)")
        else:
            keep.append(p)
    if not dropped:
        return review, []
    out = dict(review, problems=keep, dropped_problems=dropped)
    checklist = dict(review.get("checklist") or {})
    if "no_unverifiable_claim" in checklist and not errors_of(violations):
        checklist["no_unverifiable_claim"] = True
    out["checklist"] = checklist
    if not keep and all(checklist.values()):
        out["verdict"] = "pass"
    return out, dropped


def _open_problems(violations, bank_findings, review):
    """(errors left, 1 when the reviewer says revise): what decides whether a brief is ready, counted one way for the status and for the automatic revision."""
    return (len([v for v in errors_of(violations) if v.get("rule") != "offer_unverified"]) + len(errors_of(bank_findings)), 1 if review.get("verdict") == "revise" else 0)          # an offer the site did not show cannot be fixed by rewriting: it counts for the status, not for the automatic revision


def _left_text(violations):
    """What is left after the checks, counted the same way everywhere (the repair note, the run's one-line summary): errors and warnings apart, so two lines about one brief can never disagree (Brief #14: "6 rule problem(s) left" beside "0 rule problem(s) left")."""
    errors = len(errors_of(violations))
    unsupported = len([v for v in errors_of(violations) if v.get("rule") == "offer_unverified"])
    if unsupported:                                                                                   # FOLLOW-UP 34 §1.3: Brief #41 said 'revision left 0 errors' while its saved violations carried an offer error; the two are one truth now
        return f"{errors - unsupported} rule error(s) a rewrite can fix, {unsupported} offer error(s) the site did not back (a rewrite cannot fix those: the offer line must be removed or verified) and {len(violations) - errors} warning(s) left"
    return f"{errors} rule error(s) and {len(violations) - errors} warning(s) left"


def checks_text(record):
    """The whole picture of what the checks left, in one sentence the run summary, the notes and the JSON all agree with (Follow-up 13 item 5: Brief #15's header said "0 rule error(s) and 0 warning(s) left" while the validator bank counted a warning, the reviewer said revise and the status was needs review: three different checkers, one of them named in the header and the others not).
    Rule and claim checks, the validator bank and the independent reviewer are each named with their own counts; the status is explained by which of them asked for review."""
    bank = record.get("validator_findings") or []
    b_err = sum(1 for f in bank if f.get("severity") == "error")
    b_rules = sorted({f.get("rule", "") for f in bank if f.get("rule")})
    review = record.get("review") or {}
    problems = len(review.get("problems") or [])
    why = []
    if errors_of(record.get("violations") or []):
        why.append("a rule or claim error")
    if b_err:
        why.append("a validator-bank error")
    if review.get("verdict") == "revise":
        why.append("the reviewer asked for a revision")
    why += [n[len("not ready: "):].split(" (")[0] for n in record.get("notes") or [] if isinstance(n, str) and n.startswith("not ready: ")]          # AUDIT-FIX C11: the reason a clean brief is still not ready (no reviewer pass, core fields copied from the ask)
    return (f"{_left_text(record.get('violations') or [])} (rules and claims); validator bank: {b_err} error(s) and {len(bank) - b_err} warning(s)" + (f" ({', '.join(b_rules)})" if b_rules else "")
            + f"; reviewer: {review.get('verdict', 'none')}" + (f" ({problems} problem(s), the same finding as the validator bank when they name the same text)" if problems else "")
            + (f"; status {record['status']}" + (f" because of {', '.join(why)}" if why else "") if record.get("status") else ""))


def pick_best(candidates, judge, budget, models):
    """The best of several briefs. candidates: [{model, brief, violations, ...}]. Returns (index of winner, notes)."""
    if len(candidates) == 1:
        return 0, []
    notes = []
    scores = {}
    if judge is not None and (budget.left > 0 or hasattr(getattr(judge, "_routed", judge), "allow_claude")):
        body = "\n\n".join(f"Model {c['model']}:\n{json.dumps(c['brief'], ensure_ascii=False)[:6000]}" for c in candidates)
        try:
            raw = counted_json(judge, budget, JUDGE_SYSTEM, body, 500)
            for model, score in (raw.get("scores") or {}).items() if isinstance(raw, dict) else []:
                if model in models and isinstance(score, (int, float)) and not isinstance(score, bool) and 1 <= score <= 10:
                    scores[model] = float(score)
            if raw.get("reason") if isinstance(raw, dict) else None:
                notes.append(f"judge: {' '.join(str(raw['reason']).split())[:200]}")
        except (ProviderError, BriefError) as exc:
            notes.append(f"the judge failed ({exc}); versions were ranked by rule problems alone")
    else:
        notes.append("no judge call was possible; versions were ranked by rule problems alone")
    def total(c):
        return scores.get(c["model"], 5.0) - 1.5 * len(errors_of(c["violations"]))
    best = max(range(len(candidates)), key=lambda i: (total(candidates[i]), -i))
    notes.append("bake-off: " + ", ".join(f"{c['model']} {total(c):.1f}" for c in candidates) + f"; kept {candidates[best]['model']}")
    return best, notes


# ---------------------------------------------------------------------------------------------------------------------
# the Word file
# ---------------------------------------------------------------------------------------------------------------------

def build_docx(brief, brand, meta, items, images, violations, ruleset, notes):
    """The brief as a Word file (bytes). `images` maps an idea id to the picture bytes saved in Drive, if any."""
    from docx import Document
    from docx.shared import Inches
    doc = Document()
    doc.add_heading(brief["title"], 0)
    doc.add_paragraph(f"{brand.name}  |  {meta['brief']}  |  {meta['id']}  |  {meta['created'][:10]}")
    doc.add_paragraph(f"Request: {meta['ask']}")
    if brief.get("for"):
        doc.add_paragraph(f"For: {brief['for']}")
    for label, key in (("Objective", "objective"), ("Audience", "audience"), ("Key message", "key_message"), ("Tone", "tone")):
        if brief[key]:
            doc.add_heading(label, 1)
            doc.add_paragraph(brief[key])
    fr = brief.get("framing")
    if not (isinstance(fr, dict) and fr.get("decision")):
        doc.add_heading("Framing", 1)
        doc.add_paragraph("The writer did not record which framing it chose (who the hooks speak to and in what role) or why.")
    if isinstance(fr, dict) and fr.get("decision"):
        doc.add_heading("Framing (decided by the tool)", 1)
        doc.add_paragraph(f"Speaks to: {fr.get('who') or fr['decision']}  |  role: {fr['decision']}" + (f"  |  confidence {fr['confidence']:.0%}" if isinstance(fr.get("confidence"), float) else ""))
        if fr.get("why"):
            doc.add_paragraph(f"Why: {fr['why']}")
        if fr.get("alternatives"):
            doc.add_paragraph("Other readings considered: " + "; ".join(fr["alternatives"]))
    if brief.get("offer"):
        doc.add_heading("Offer", 1)
        doc.add_paragraph(f"{brief['offer']}  (shown once, in this place: {brief['offer_placement']})")
    by_id = {i["id"]: i for i in items}
    blocked = {int(m.group(1)) for v in violations if v.get("rule") == "claims-gate" and v.get("severity") == "error" for m in [re.match(r"concept (\d+) ", v.get("where", ""))] if m}          # a concept the claims gate blocked is HELD BACK below, not handed out to shoot
    ready = [(n, c) for n, c in enumerate(brief["concepts"], start=1) if n not in blocked]
    if ready and any(c.get("angle") or c.get("tests") for _n, c in ready):
        doc.add_heading("At a glance", 1)
        glance = doc.add_table(rows=1, cols=5)
        glance.style = "Light Grid Accent 1"
        for cell, head in zip(glance.rows[0].cells, ("#", "Concept and hook", "Angle", "Format and size", "What it tests")):
            cell.text = head
        for n, c in ready:
            cells = glance.add_row().cells
            cells[0].text, cells[1].text = str(n), f"{c['name']}: {c['hook']}"
            cells[2].text = (c.get("angle") or "") + (f" ({c['awareness']})" if c.get("awareness") else "")
            cells[3].text, cells[4].text = " ".join(x for x in (c["format"], c.get("size", "")) if x), c.get("tests", "")
    doc.add_heading("Concepts", 1)
    for n, c in ready:
        doc.add_heading(f"{n}. {c['name']}", 2)
        table = doc.add_table(rows=0, cols=2)
        table.style = "Light Grid Accent 1"
        links = "; ".join(f"{r['id']}" + (f" ({r['url']})" if r.get("url") else "") for r in c.get("reference_links") or []) or ", ".join(c["references"])
        quote = c.get("quote") or {}
        quote_line = (f"\"{quote['text']}\"  " + (quote.get("attribution") or quote.get("review_id", ""))) if quote.get("text") else ""
        by_clip = brief.get("footage_used") or {}
        cut_lines = "\n".join(f"{x['clip']}: {by_clip[x['clip']]['name'] if x['clip'] in by_clip else 'not in the inventory'}"
                              + (f" ({by_clip[x['clip']]['path']})" if x['clip'] in by_clip and by_clip[x['clip']]['path'] else "") + f", {x['start']:g} to {x['end']:g} s" for x in c.get("clips") or [])
        for label, value in (("Format", c["format"]), ("Size", c.get("size", "")), ("Angle", c.get("angle", "")), ("Awareness", c.get("awareness", "")), ("What it tests", c.get("tests", "")),
                             ("Hook", c["hook"]), ("Alt hook", c.get("alt_hook", "")), ("Script", c["script"]), ("Visual direction", c["visual_direction"]),
                             ("Call to action", c["cta"]), ("Cut from", cut_lines), ("Customer quote", quote_line), ("Never", "; ".join(c.get("never") or [])), ("Product", c["product"]), ("Reference", links)):
            if value:
                row = table.add_row().cells
                row[0].text, row[1].text = label, value
    held = [{"name": brief["concepts"][n - 1]["name"], "reason": "the claims gate blocked a claim in it: " + "; ".join(v["message"][:140] for v in violations if v.get("rule") == "claims-gate" and v.get("severity") == "error" and v.get("where", "").startswith(f"concept {n} "))[:300]} for n in sorted(blocked)]
    held += list(brief.get("held_back") or [])
    if held:
        doc.add_heading("Held back", 1)
        doc.add_paragraph("Not ready to shoot. Each has the reason; a revision of this brief takes them on.")
        for h in held:
            doc.add_paragraph(f"{h['name']}: {h['reason']}", style="List Bullet")
    if brief["dos"] or brief["donts"]:
        doc.add_heading("Do and don't", 1)
        for label, key in (("Do", "dos"), ("Don't", "donts")):
            for line in brief[key]:
                doc.add_paragraph(f"{label}: {line}", style="List Bullet")
    if brief["deliverables"]:
        doc.add_heading("Deliverables", 1)
        for line in brief["deliverables"]:
            doc.add_paragraph(line, style="List Bullet")
    if brief["notes_for_creators"]:
        doc.add_heading("Notes for creators", 1)
        doc.add_paragraph(brief["notes_for_creators"])
    if brief.get("done_when"):
        doc.add_heading("Done when", 1)
        for line in brief["done_when"]:
            doc.add_paragraph("[ ] " + line)
    used = [r for c in brief["concepts"] for r in c["references"]]
    shown = [by_id[i] for i in dict.fromkeys(used) if i in by_id]
    if shown:
        doc.add_heading("Reference gallery", 1)
        doc.add_paragraph("Examples to look at. The link opens the original post; the folder holds the saved copy.")
        for item in shown:
            doc.add_heading(f"{item['id']}: {item['topic'] or item['title'][:60]}", 2)
            if images.get(item["id"]):
                try:
                    doc.add_picture(io.BytesIO(images[item["id"]]), width=Inches(2.4))
                except Exception:                       # an image Word cannot read must not lose the brief
                    doc.add_paragraph("(the saved picture could not be placed in this file; open the folder link)")
            doc.add_paragraph(f"{item['kind'].capitalize()} on {item['platform']} by {item['handle'] or 'unknown'}")
            if item["summary"]:
                doc.add_paragraph(f"What it is: {item['summary']}")
            if item["how_to_use"]:
                doc.add_paragraph(f"How to use it: {item['how_to_use']}")
            doc.add_paragraph(f"Original: {item['url'] or 'no link'}")
            if item["drive_folder_url"]:
                doc.add_paragraph(f"Saved files: {item['drive_folder_url']}")
    asked, left_out, off_topic = split_open_questions(ruleset.open_questions, brief)
    review = [f"[{v['severity']}] {v['where']}: {v['message']}" for v in violations] + [f"Open question: {q}" for q in asked]
    if left_out:
        notes = list(notes) + [f"{len(left_out)} open question(s) in the rules file name concepts or kinds of concept this brief does not have and were left out"]
    if off_topic:
        notes = list(notes) + [f"{len(off_topic)} brand-level open question(s) in the rules file are about a subject this brief does not contain and were left out (they are asked of a brief that does)"]
    review += [f"For a person to check: {r}" for r in ruleset.judgement_rules] + [f"Note: {n}" for n in notes]
    if review:
        doc.add_heading("Needs review", 1)
        for line in review:
            doc.add_paragraph(line, style="List Bullet")
    out = io.BytesIO()
    doc.save(out)
    return out.getvalue()


# ---------------------------------------------------------------------------------------------------------------------
# one brief, start to finish
# ---------------------------------------------------------------------------------------------------------------------

def reference_lines(items, shown, images, drive, kind, brief):
    """FOLLOW-UP 51: the notes that say which approved posts the brief rests on, how many pictures were attached or exactly why none, and what the clips are by kind. Loud when only ONE approved item exists, because variety cannot be proven from one."""
    out = []
    links = [f"{i['id']}" + (f" ({i.get('url') or i.get('source_url')})" if (i.get('url') or i.get('source_url')) else "") for i in shown]
    out.append(f"references used: {len(shown)} of {len(items)} approved item(s): " + ("; ".join(links) if links else "none"))
    if len(items) == 1:
        out.append("ONLY ONE approved Idea Bank item exists for this brand, so every concept rests on the same reference: variety across references cannot be proven from one. Approve more items (set Decision to Approve on the Idea Bank tab) to get a different reference per concept.")
    elif shown and len(shown) < min(3, len(items)):
        out.append(f"the brief used only {len(shown)} of {len(items)} approved items: the concepts share references")
    with_assets = [i for i in shown if any(a.get("kind") == "image" for a in (i.get("assets") or []))]
    if images:
        out.append(f"images placed in the Word file: {len(images)} (from {len(with_assets)} referenced item(s) with saved images); the writer is given the items' text and look notes, not the images themselves")
    elif drive is None:
        out.append("pictures attached: none, because Drive is not connected in this run (the writer is given the items' text and look notes)")
    elif not with_assets:
        out.append("pictures attached: none, because none of the referenced items has a saved picture in its Drive folder (the Idea Bank item's assets list is empty)")
    else:
        out.append("pictures attached: none, because the saved pictures could not be downloaded (see the picture notes above)")
    clips = sum(len(c.get("clips") or []) for c in (brief.get("concepts") or []) if isinstance(c, dict))
    out.append(f"clips: {clips} attached" + ("" if kind == "cuts" else f"; clips belong to a cuts brief only (this is a '{kind or 'video'}' brief), so none are expected here; run a cuts brief to use the footage inventory"))
    return out


def saved_pictures(items, drive, per_item):
    """{idea id: picture bytes} downloaded from the item's Drive folder, and notes on any that could not be."""
    images, notes = {}, []
    if drive is None or per_item < 1:
        return images, notes
    for item in items:
        pictures = [a for a in item["assets"] if a["kind"] == "image"][:per_item]
        for asset in pictures:
            try:
                images[item["id"]] = drive.download(asset["drive_id"])
                break
            except DriveError as exc:
                notes.append(f"{item['id']}: the saved picture could not be read from Drive ({exc})")
    return images, notes


def _motion_for(ask, items):
    """Motion formats close to the ask and the approved ideas (from the prompt library: the checkout, else its snapshot). [] when none is close or the library cannot be read."""
    try:
        entries, _ = MOTION.read(CONN.external_dir() / "opus_video_prompts")
        return MOTION.search(entries, " ".join([str(ask)] + [f"{i.get('mechanism', '')} {i.get('concept', '')} {i.get('visual_hook', '')}" for i in items]), 5)
    except Exception:                                                          # noqa: BLE001
        return []


def _assets_of(store, brand):
    try:
        data = store.read_extra(brand.slug, "assets")
    except Exception:                                                          # noqa: BLE001
        return []
    return list((data or {}).get("assets") or [])


def canon_layer(store, slug):
    """Stage 3: a brief is written ONLY from approved canon and read against the claims ledger. Returns (registry or None, prompt block, notes). A brand with no canon and no claims yet has nothing to read
    against: the brief goes ahead with a note. A brand whose canon has proposals but none approved is refused with the fix: the owner approves the foundation first."""
    from . import canon as canon_mod
    reg = canon_mod.Registry(store.data_dir, slug)
    state = reg.state()
    if not state["canon"] and not state["claims"]:
        return None, "", ["no narrative canon and no claims ledger exist for this brand yet: the brief was NOT read against approved canon"]
    approved = [e for e in state["canon"].values() if e["status"] == "approved"]
    if state["canon"] and not approved:
        raise BriefError("this brand's narrative canon has proposals but none is approved: approve the foundation sections in the Canon tab (Decision = approve), run the sheet update, then this again")
    claims = list(state["claims"].values())
    stop = [f"- {c['text'][:160]} ({c['status']})" for c in claims if c["status"] in ("blocked", "conflicted")]
    ok = [f"- {c['text'][:160]}" for c in claims if c["status"] in canon_mod.TRUSTED]          # AUDIT-FIX C16: verified by the owner, or by the tool from one source (listed below for the owner's spot-check)
    block = ("APPROVED CANON (the brand's narrative, approved by the owner; stay inside it):\n" + "\n\n".join(f"[{e['section']}] {e['text'][:1500]}" for e in approved)[:6000]
             + "\n\nDO NOT STATE (the claims ledger blocks or disputes these):\n" + ("\n".join(stop) or "- (none)") + "\n\nMAY STATE AS FACT (verified):\n" + ("\n".join(ok) or "- (none yet)")) if approved or claims else ""
    spot = [c for c in claims if c["status"] == canon_mod.TOOL_VERIFIED]
    version = reg.canon_version()                                                              # ANSWERS-8: which canon this brief read (version + digest of the approved texts) and which sections still wait
    waiting_notes = [f"canon version v{version['version']} ({version['digest']}) read live for this brief: {len(version['approved'])} approved section(s) used"
                     + (f"; {len(version['waiting'])} section(s) still wait for the owner's decision ({', '.join(version['waiting'])}): the brief does not use them, and a statement only they would cover stays NEEDS_REVIEW (held or flagged) until the owner decides" if version["waiting"] else "")]
    notes = waiting_notes + ([f"claims to spot-check ({len(spot)}; verified by the tool from ONE source, allowed in this brief; the owner ticks Decision = verified in the Claims tab after opening the source): " + "; ".join(f"{c['id']} '{c['text'][:80]}'" for c in spot[:8]) + (" ..." if len(spot) > 8 else "")] if spot else [])          # AUDIT-FIX C16
    return reg, block, notes


def _hold_enabled():
    try:
        return bool(((yaml.safe_load(Path(__file__).resolve().parent.parent.joinpath("quality.yaml").read_text(encoding="utf-8")) or {}).get("brief") or {}).get("hold_unverified_claims", True))
    except (OSError, yaml.YAMLError, AttributeError):
        return True


def _ready_switches():
    """AUDIT-FIX C11: the two owner switches in quality.yaml's brief section, (need a reviewer pass, need model-written core fields); each is ON when the file or the key is missing."""
    try:
        section = (yaml.safe_load(Path(__file__).resolve().parent.parent.joinpath("quality.yaml").read_text(encoding="utf-8")) or {}).get("brief") or {}
        return bool(section.get("ready_needs_reviewer_pass", True)), bool(section.get("ready_needs_model_core_fields", True))
    except (OSError, yaml.YAMLError, AttributeError):
        return True, True


ASK_COPY_TAG = "[written by the tool from the ask]"


def ready_blockers(review, brief, need_pass=True, need_model_fields=True):
    """AUDIT-FIX C11 (BR-0002 was 'ready' with all three core fields copied back from the ask and the reviewer verdict 'unclear'): what stops an otherwise clean brief from being READY.
    validators.parse_review says 'unclear' is never a pass, and 'unavailable' means nobody reviewed it; a core field that label_empty_fields filled from the ask's own words is not a written objective, audience or key message.
    The filled text stays in the brief so a person sees it; only the status changes. Both checks are owner switches (quality.yaml brief.ready_needs_reviewer_pass / brief.ready_needs_model_core_fields), ON by default."""
    why = []
    verdict = (review or {}).get("verdict")
    if need_pass and verdict != "pass" and verdict != "revise":
        why.append(f"reviewer did not answer (verdict '{verdict or 'none'}'; only 'pass' makes a brief ready)")
    copied = [f for f in ("objective", "audience", "key_message") if str((brief or {}).get(f) or "").lstrip().startswith(ASK_COPY_TAG)]
    if need_model_fields and copied:
        why.append(f"core fields written by the tool from the ask ({', '.join(copied)}): a person or a revision must write them")
    return why


HELD_PLACEHOLDER = "[claim held for the owner: this line named a claim that is not cleared yet]"
HOLD_FIELDS = ("title", "objective", "audience", "key_message", "tone", "notes_for_creators")                     # AUDIT-FIX C17: the same top-level fields gate_violations reads
HOLD_CONCEPT_FIELDS = ("name", "hook", "alt_hook", "script", "visual_direction", "cta", "angle", "tests")          # AUDIT-FIX C17: the same concept fields gate_violations reads ('never' lines forbid, so they are not held; the offer is checked against the site on its own)
_SENTENCES = re.compile(r"(?<=[.!?])\s+|\n+")


def licence_pending_claims(claims):
    """AUDIT-FIX C17 (BR-0025 kept 'As seen on Shark Tank' in its scripts: the licence is held but the usage guidelines were never received): the texts of the brand's claims that claimcheck warns about as
    'licensed but its usage guidelines have not been received' (the same test: guidelines pending, missing, none or blank on a licensed, approved or active claim). Such a claim is HELD out of creator text until
    the owner records the guidelines in brands/<brand>/claims.yaml."""
    out = []
    for c in claims or []:
        if isinstance(c, dict) and str(c.get("text") or "").strip() and str(c.get("status", "")).lower() in ("licensed", "approved", "active") and str(c.get("guidelines", "")).lower() in ("pending", "missing", "none", ""):
            out.append(str(c["text"]).strip())
    return out


_FACT_NUMBER = re.compile(r"\$?\s?\d+(?:[.,]\d+)?\s?%?")
_CAP_WORD = re.compile(r"\b[A-Z][a-z]+\b")
# ANSWERS L1 (1 Jan 2027, owner requirement): BR-0014 ("A New Year comfort push") lost its title, every concept name and every hook because the catalogue check read "New" and "Year" as product facts the
# store had to show, and the same-fact sweep then dropped every sentence with "New" in it. Calendar words and occasion names are capitalised because English capitalises them, not because they name a product.
_CALENDAR_WORDS = frozenset("january february march april may june july august september october november december monday tuesday wednesday thursday friday saturday sunday eve".split())
_CLAUSE_OPENERS = frozenset(("a an the this that these those it its it's you your yours we our ours they their he she his her i my me us them there here now then so just try meet get make made "
                             "go give take see say find feel keep let love wear pick grab shop start stop add bring one every each all both no not never always why how what when where who which "
                             "because if but and or for with without from in on at by to of as yes wow imagine think picture forget ready").split())
_COMMON_SHORT = frozenset(("new the and for you our try all one two get now day big top its own way use out too yes why how who any not our off old per can may set fit").split())          # ANSWERS L1: too common to chase through a whole brief as "the same fact"
_NOT_FACT_SINGLE = frozenset(["year", "day", "christmas", "halloween", "thanksgiving", "easter", "valentine", "father", "mother"])          # occasion words on their own ("Black" is left out on purpose: it is also a colour)
_OPENING = " \t\"'(\u201c\u2018[-\u2013\u2014*"


def _occasion_blanked(sentence, ask=""):
    """ANSWERS L1: the sentence with every occasion name of the K6 table ("New Year", "Father's Day", "Black Friday" ...) and, when the ask names an occasion, that occasion's own words ("Santa", "resolutions",
    "Dads" ...) blanked out with spaces of the same length, so positions stay the same. Only the capitalised-word reading uses this text: every number is still read from the sentence itself."""
    text = str(sentence or "")
    blank = lambda m: " " * len(m.group(0))                                                          # noqa: E731
    for rx in _OCCASION_IN_ASK.values():
        text = rx.sub(blank, text)
    occ = ask_occasion(ask)
    if occ:
        text = re.sub(r"(?<![A-Za-z])(?:" + _OCCASIONS[occ] + r")(?:['\u2019]?s)?(?![A-Za-z])", blank, text, flags=re.I)
    return text


def _is_not_fact_word(word):
    """ANSWERS L1: a capitalised word that is never a product fact: a month, a day, an occasion word on its own, or a common word that only opens a clause."""
    low = str(word or "").lower()
    return low in _CALENDAR_WORDS or low in _NOT_FACT_SINGLE or low in _CLAUSE_OPENERS


def _fact_words(sentence, brand_words=(), ask=""):
    """ANSWERS L1: the capitalised words of a sentence that are product facts the catalogue must show (a colour, a product name). Left out, as before: the sentence's first word, the brand's own name and the
    small number words. Left out now as well: occasion names and the ask's occasion words, months and days, and a common word that opens a clause after a colon ("...for yourself: This one ...").
    A colour or a name after a colon is still a fact ("Colours: Purple" is checked)."""
    text = str(sentence or "")
    blanked = _occasion_blanked(text, ask)
    skip = {w.lower() for w in brand_words or ()}
    lead = len(text) - len(text.lstrip())                                                          # the first word, as before (a quoted first word is still checked)
    out = []
    for m in _CAP_WORD.finditer(blanked):
        w = m.group(0)
        before = text[:m.start()].rstrip(_OPENING)
        if m.start() == lead or w.lower() in skip or w.lower() in _NUMBER_WORDS or w.lower() in _CALENDAR_WORDS or w.lower() in _NOT_FACT_SINGLE:
            continue
        if before.endswith(":") and w.lower() in _CLAUSE_OPENERS:
            continue
        out.append(w)
    return out


def catalogue_blob(products):
    """ANSWERS I9: the store's own catalogue as one lower-case text (titles, product type, tags, description, every variant's options and price), the source a blocked claim is checked against."""
    parts = []
    for rec in (products or {}).values():
        if not isinstance(rec, dict):
            continue
        parts += [str(rec.get(k) or "") for k in ("title", "product_type", "body_text", "vendor", "category")] + [str(t) for t in rec.get("tags") or []]
        for v in rec.get("variants") or []:
            if isinstance(v, dict):
                opts = v.get("options") or {}
                parts += [str(x) for x in (opts.values() if isinstance(opts, dict) else [o.get("value") if isinstance(o, dict) else o for o in opts])]          # ANSWERS J1: the catalogue file keeps options as a list of {name, value}
                if v.get("price") is not None:
                    try:
                        price = float(v["price"])
                        parts += [f"${price:g}", f"${price:.2f}", f"{price:g}"]
                    except (TypeError, ValueError):
                        pass
        parts.append(";")
    return _with_number_forms(" ".join(" ".join(parts).split()).lower())


_NUMBER_WORDS = {"one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8, "nine": 9, "ten": 10, "eleven": 11, "twelve": 12}
_NUMBER_WORD_RE = re.compile(r"\b(" + "|".join(_NUMBER_WORDS) + r")\b", re.I)
_DIGIT_WORD_RE = re.compile(r"(?<![\d.$%])\b(" + "|".join(str(n) for n in _NUMBER_WORDS.values()) + r")\b(?![\d.,%])")


# REVIEW-CHECK 30 Dec 2026: "one day" and "one more" stay counts ("ships in one day", "one more pocket than jeans" are claims a catalogue must show)
_ONE_IDIOM = re.compile(r"\b(?:the|no|any|every|each|which|this|that|another|some)\s+one\b|\bone\s+(?:of|who|that|which|you|can|is|will|else|another|thing|time)\b|\bone['\u2019]s\b", re.I)


def _words_to_digits(text):
    """ANSWERS J REVIEW: the small number words written as digits ("six" -> "6"), except the pronoun "one" ("the one you will reach for", "one of the best", "no one"), which is not a count."""
    text = str(text or "")
    idiom = [m.span() for m in _ONE_IDIOM.finditer(text)]
    return _NUMBER_WORD_RE.sub(lambda m: m.group(0) if m.group(1).lower() == "one" and any(a <= m.start() < b for a, b in idiom) else str(_NUMBER_WORDS[m.group(1).lower()]), text)


def _with_number_forms(text):
    """ANSWERS J1 (BR-0012, 29 Dec 2026: the store writes "six pockets", the brief wrote "6 pockets", and the check dropped a TRUE claim): the text, followed by the same text with each small number word
    written as digits ("six" -> "6") and each small whole number written as a word ("6" -> "six"), so a fact matches the catalogue in either form. Nothing else changes; prices and percentages keep their digits."""
    low = str(text or "")
    as_digits = _NUMBER_WORD_RE.sub(lambda m: str(_NUMBER_WORDS[m.group(1).lower()]), low)
    words = {str(v): k for k, v in _NUMBER_WORDS.items()}
    as_words = _DIGIT_WORD_RE.sub(lambda m: words[m.group(1)], low)
    extra = " ".join(x for x in (as_digits, as_words) if x != low)
    return (low + " " + extra).strip() if extra else low


def _unprovable_claim_words(sentence, blob):
    """ANSWERS I REVIEW: the words that made the claims gate treat this sentence as checkable (award, press, ranking, health, customer, and the words of a figure claim such as revenue) that the catalogue itself does not contain.
    A price or a colour stands in the catalogue, so it proves a price or a colour; it proves nothing about 'cures back pain' or 'won an award'."""
    from .canon import SENSITIVE
    out = set()
    for cat, pattern in SENSITIVE.items():
        for m in re.finditer(pattern, sentence, re.I):
            text = m.group(0).strip().lower()
            if cat == "figure" and (any(ch.isdigit() for ch in text) or text.startswith("$")):
                continue                                                                              # a price or a figure is checked by number in catalogue_supports
            if text and not re.search(r"(?<!\w)" + re.escape(text) + r"(?!\w)", blob):
                out.add(text)
    return out


def catalogue_supports(sentence, products, brand_words=(), ask=""):
    ok, why, _missing = catalogue_check(sentence, products, brand_words, ask=ask)
    return ok, why


def catalogue_check(sentence, products, brand_words=(), ask=""):
    """ANSWERS I9 (owner rule, 29 Dec 2026, on BR-0011: check the claim against a source; drop or replace it if it cannot be proven): (True, why) only when every number in the sentence (a price, a percentage,
    any figure) and every capitalised word in it (a colour or a product name; the first word and the brand's own name aside) stand in the store's own catalogue. One fact the catalogue does not hold, or no
    fact to check at all, is (False, why): the sentence is then dropped, never kept on a guess."""
    blob = catalogue_blob(products)
    if not blob:
        return False, "there is no catalogue to check it against", []
    sentence_digits = _words_to_digits(sentence)          # ANSWERS J1: "six pockets" is checked as 6, the same fact as "6 pockets"
    numbers = [" ".join(n.replace(" ", "").split()) for n in _FACT_NUMBER.findall(sentence_digits) if any(ch.isdigit() for ch in n)]
    words = _fact_words(sentence, brand_words, ask)                                                # ANSWERS L1: occasion names, months, days and clause openers are not product facts
    if not numbers and not words:
        return False, "it states nothing the catalogue can confirm", []
    unproven = _unprovable_claim_words(sentence, blob)                                              # ANSWERS I REVIEW: a catalogue cannot prove an award, press, ranking, health or customer claim just because a price or colour in the same sentence is real
    if unproven:
        return False, "the catalogue cannot prove " + ", ".join(sorted(unproven)[:3]), sorted(unproven)
    counted = {}                                                                                  # ANSWERS J1: a plain count with its word ("6 pockets") must stand in the catalogue WITH that word: a stray 9 in a size or a price never proves "9 pockets"
    for m in re.finditer(r"(?<![\d.$])\b(\d{1,3})\s+([A-Za-z][A-Za-z-]{2,})", sentence_digits):
        if m.group(2).lower() not in ("and", "or", "to", "of", "in", "for", "with", "at", "per", "out"):
            counted[m.group(1)] = m.group(2).lower()

    def _counts_noun(noun):                                                                       # the catalogue itself states counts of this thing ("six pockets", "7 pockets"): only then is the count held to it
        return bool(re.search(r"(?<![\d.])\d{1,3}\s+(?:[a-z-]+\s+){0,2}" + re.escape(noun) + r"s?\b", blob))

    def _shown(n):
        if n in counted and _counts_noun(counted[n].rstrip("s")):
            noun = counted[n].rstrip("s")
            return bool(re.search(r"(?<![\d.])" + re.escape(n) + r"\s+(?:[a-z-]+\s+){0,2}" + re.escape(noun) + r"s?\b", blob))
        if n.startswith("$"):                                                                      # a price must be that price: "$9" is not shown by "$9.50"
            return bool(re.search(r"(?<![\d.])" + re.escape(n.lower().replace(" ", "")) + r"(?:\.0+)?(?![\d]|\.\d)", blob.replace("$ ", "$")))
        return bool(re.search(r"(?<![\d.])" + re.escape(n.lower().replace(" ", "")) + r"(?![\d])", blob.replace("$ ", "$")))

    missing = ([(f"{n} {counted[n]}" if n in counted and _counts_noun(counted[n].rstrip("s")) else n) for n in numbers if not _shown(n)]
               + [w for w in words if not re.search(r"\b" + re.escape(w.lower()) + r"\b", blob)])
    if missing:
        return False, "the store's own catalogue does not show " + ", ".join(missing[:4]), missing
    return True, f"every figure and name in it ({', '.join((numbers + words)[:6])}) is in the store's own catalogue", []


def hold_unverified_claims(brief, reg, enabled=True, pending=(), products=None, brand_words=(), ask=""):
    """FOLLOW-UP 54 (Brief #55: 'As seen on Shark Tank' stood in two scripts and the notes while the ledger said unverified): a sentence the gate matches to a claim that is NOT verified is taken out of the
    text creators receive (scripts, hooks, call to action, notes) and listed in brief['held_claims'] with the reason, until the owner verifies the claim or a source quotation is on its page. Nothing is deleted from
    the ledger or the bank; the held sentence is kept in the record. Returns the notes to print.
    AUDIT-FIX C17: every field the claims gate reads is covered (title, objective, audience, key message, tone, visual direction, angle, tests...), not only scripts, hooks, call to action and notes; and a sentence
    naming a claim whose licence guidelines have not been received (`pending`, from licence_pending_claims) is held the same way, with or without a canon ledger. A field the hold would leave empty says so."""
    if not enabled or (reg is None and not pending):
        return []
    notes, held = [], brief.setdefault("held_claims", [])
    targets = [(f, brief) for f in HOLD_FIELDS] + [(f, c) for c in brief.get("concepts", []) if isinstance(c, dict) for f in HOLD_CONCEPT_FIELDS]
    pending_norm = [(t, " ".join(t.lower().split())) for t in pending or () if str(t).strip()]
    dropped = []                                                                                  # ANSWERS J2: (sentence, claim, the facts the catalogue did not show) of each blocked claim dropped below

    def take_out(holder, field, sentence, claim, why):
        holder[field] = " ".join(holder[field].replace(sentence, " ").split())
        if not holder[field] and holder is brief and field == "title" and _title_from_ask(ask, reg, pending_norm):
            holder[field] = _title_from_ask(ask, reg, pending_norm)                                # ANSWERS L1: an emptied title keeps the ask's own words (BR-0014's Drive file was named after the placeholder)
        elif not holder[field] and field in HOLD_FIELDS:
            holder[field] = HELD_PLACEHOLDER
        held.append({"where": field if holder is brief else f"concept {holder.get('name', '')} {field}", "sentence": sentence[:200], "claim": claim, "why": why[:200]})

    for field, holder in targets:
        text = str(holder.get(field) or "")
        if not text.strip():
            continue
        if reg is not None:
            for f in reg.gate(text)["findings"]:
                if f["result"] != "NEEDS_REVIEW" or not f.get("claim") or "unverified" not in str(f.get("why", "")).lower():
                    continue
                sentence = f["sentence"]
                if sentence and sentence in holder.get(field, "") and products is not None and catalogue_supports(sentence, products, brand_words, ask)[0]:
                    brief.setdefault("claims_checked", []).append({"where": field if holder is brief else f"concept {holder.get('name', '')} {field}", "sentence": sentence[:200], "claim": f["claim"],
                                                                   "source": "the store's own catalogue (live feed)", "why": catalogue_supports(sentence, products, brand_words, ask)[1][:200]})
                    notes.append(f"unverified claim kept because the store's own catalogue shows it: \"{sentence[:80]}\" (owner rule 31 Dec 2026: never block a true store fact; listed for your review)")
                    continue
                if sentence and sentence in holder.get(field, ""):
                    take_out(holder, field, sentence, f["claim"], f["why"])
                    notes.append(f"claim held out of creator text: \"{sentence[:80]}\" ({f['why'][:100]}); it comes back when the owner verifies the claim")
            for f in reg.gate(str(holder.get(field) or ""))["findings"]:                       # ANSWERS I9 (BR-0011): a BLOCKED claim is checked against the store's own catalogue; proven, it stays (said); not proven, it is dropped
                if f["result"] != "BLOCKED" or not f.get("sentence") or f["sentence"] not in holder.get(field, "") or products is None:
                    continue
                ok, reason = catalogue_supports(f["sentence"], products, brand_words, ask)
                if ok:
                    brief.setdefault("claims_checked", []).append({"where": field if holder is brief else f"concept {holder.get('name', '')} {field}", "sentence": f["sentence"][:200], "claim": f.get("claim") or "", "source": "the store's own catalogue (live feed)", "why": reason[:200]})
                    notes.append(f"blocked claim checked against the store's own catalogue and kept: \"{f['sentence'][:80]}\" ({reason[:120]})")
                else:
                    why = f"{str(f.get('why') or 'blocked by the claims gate')[:120]}; checked against the store's own catalogue: {reason}; so it is dropped (owner rule 29 Dec 2026)"
                    take_out(holder, field, f["sentence"], f.get("claim") or "", why)
                    notes.append(f"blocked claim dropped from the brief: \"{f['sentence'][:80]}\" ({reason[:120]})")
                    dropped.append((f["sentence"], f.get("claim") or "", catalogue_check(f["sentence"], products, brand_words, ask=ask)[2]))
        for claim_text, low in pending_norm:
            for sentence in [x.strip() for x in _SENTENCES.split(str(holder.get(field) or "")) if x.strip()]:
                if low and low in " ".join(sentence.lower().split()) and sentence in holder.get(field, ""):
                    why = f"the claim '{claim_text}' is licensed but its usage guidelines have not been received"
                    take_out(holder, field, sentence, claim_text, why)
                    notes.append(f"claim held out of creator text: \"{sentence[:80]}\" ({why}); it comes back when the owner records the guidelines in the brand's claims file")
    if dropped and products is not None:
        notes.extend(_drop_same_facts(brief, targets, dropped, products, brand_words, take_out, held, ask=ask))
    return notes


def _title_from_ask(ask, reg=None, pending_norm=()):
    """ANSWERS L1: a readable title made from the ask's own words, for a title the claims hold would empty; '' when there is no ask, or when the ask itself names a claim the gate holds or a licence
    whose guidelines are missing (then the placeholder stays, as before, so no held claim comes back through the title)."""
    words = " ".join(str(ask or "").split())
    if not words:
        return ""
    if reg is not None and any(f.get("result") in ("NEEDS_REVIEW", "BLOCKED") for f in (reg.gate(words) or {}).get("findings") or []):
        return ""
    if any(low and low in words.lower() for _t, low in pending_norm or ()):
        return ""
    words = words[:1].upper() + words[1:]
    return words if len(words) <= 100 else words[:99].rstrip() + "\u2026"


def file_title(title, ask=""):
    """ANSWERS L1: the title part of the brief's Drive file name. The held-claim placeholder never goes into a file name (BR-0014's file was named '[claim held for the owner ...]'): the ask's own words
    stand in for it, or 'brief' when there is no ask."""
    text = str(title or "")
    if not text.strip() or text.strip().startswith("[claim held for the owner"):
        text = " ".join(str(ask or "").split()) or "brief"
    return text


REVIEW_KINDS = (                                                                                  # ANSWERS K claim rule (owner decision 31 Dec 2026): these kinds of line are listed for the owner's review, never removed for being one
    ("rating", re.compile(r"\b(?:rated|rating|ratings|out of (?:5|five)|\d(?:\.\d+)?\s*(?:/\s*5|stars?)|five[- ]stars?|5[- ]stars?|top[- ]rated|reviews?)\b", re.I)),
    ("price", re.compile(r"\$\s?\d|\b\d{1,3}\s?%\s?off\b|\b(?:price[ds]?|sale|discount(?:ed)?|deal|save|savings|free shipping|bogo|half off|per cent off|percent off)\b", re.I)),
    ("social proof", re.compile(r"\b(?:best[- ]?sell(?:er|ers|ing)|#\s?1|number one|no\.\s?1|most popular|fan favou?rite|customers? (?:love|swear|rave)|loved by|thousands of|millions of|\d[\d,]*\+?\s+(?:happy\s+)?(?:customers|buyers|fans|people|families|orders)|sold out|viral|as seen on|award[- ]winning|everyone(?:'s| is) (?:wearing|talking))\b", re.I)),
)


def review_flags(brief, products=None, brand_words=(), ask=""):
    """ANSWERS K claim rule (owner decision 31 Dec 2026: "keep strict, flag rating/price/social-proof for my review, never block a true store fact"): every sentence of the creator text that states a
    rating, a price or offer, or social proof is listed in brief['review_flags'] for the owner, with whether the store's own catalogue shows it. Nothing is taken out here: what the claims gate holds or
    drops is decided as before, and a line the catalogue shows is never dropped for being one of these kinds. Customer quotes are the customer's words and are not listed. Returns the notes to print."""
    targets = [(f, brief) for f in HOLD_FIELDS] + [(f, c) for c in brief.get("concepts", []) if isinstance(c, dict) for f in HOLD_CONCEPT_FIELDS]
    flags, seen = [], set()
    for field, holder in targets:
        for sentence in [x.strip() for x in _SENTENCES.split(str(holder.get(field) or "")) if x.strip()]:
            kinds = [name for name, rx in REVIEW_KINDS if rx.search(sentence)]
            if not kinds or sentence in seen:
                continue
            seen.add(sentence)
            shown, why = catalogue_supports(sentence, products, brand_words, ask) if products is not None else (False, "no catalogue to check it against")
            flags.append({"where": field if holder is brief else f"concept {holder.get('name', '')} {field}", "sentence": sentence[:200], "kinds": kinds,
                          "store_shows_it": bool(shown), "why": str(why)[:160]})
    for line in brief.get("dos") or []:
        kinds = [name for name, rx in REVIEW_KINDS if rx.search(str(line))]
        if kinds and str(line) not in seen:
            seen.add(str(line))
            shown, why = catalogue_supports(str(line), products, brand_words, ask) if products is not None else (False, "no catalogue to check it against")
            flags.append({"where": "dos", "sentence": str(line)[:200], "kinds": kinds, "store_shows_it": bool(shown), "why": str(why)[:160]})
    brief["review_flags"] = flags
    if not flags:
        return ["for your review: no rating, price or social-proof line in the creator text"]
    return [f"for your review: {len(flags)} rating, price or social-proof line(s) in the creator text ({sum(1 for f in flags if f['store_shows_it'])} shown by the store's own catalogue): "
            + "; ".join(f"{f['where']}: \"{f['sentence'][:70]}\" ({', '.join(f['kinds'])}{', the store shows it' if f['store_shows_it'] else ''})" for f in flags[:6])
            + (f"; and {len(flags) - 6} more in the brief's review list" if len(flags) > 6 else "")]


def _fact_patterns(sentence, missing):
    """ANSWERS J2: for each fact the catalogue did not show, a pattern that finds the SAME fact elsewhere in the brief: a number with the word after it ("6 pockets", also written "six pockets"),
    or a capitalised name. A bare figure with no word after it, or a general word (award, press), is too broad to chase and is left to the claims gate."""
    pats = []
    digits = _words_to_digits(sentence)
    for fact in missing or []:
        fact = str(fact)
        if any(ch.isdigit() for ch in fact):
            num = fact.split()[0].replace("$", "").replace("%", "")
            m = re.search(r"(?<![\d.])\$?" + re.escape(num) + r"%?\s+([A-Za-z][A-Za-z-]{2,})", digits)
            if not m:
                continue
            words = {str(v): k for k, v in _NUMBER_WORDS.items()}
            alt = "|".join(re.escape(x) for x in [num] + ([words[num]] if num in words else []))
            pats.append((f"{num} {m.group(1)}", re.compile(r"(?<![\d.])\$?(?:" + alt + r")%?\s+" + re.escape(m.group(1)) + r"\b", re.I)))
        elif fact[:1].isupper():
            if (len(fact) <= 3 and fact.lower() in _COMMON_SHORT) or _is_not_fact_word(fact):
                continue                                                                          # ANSWERS L1: "New" (BR-0014) or a month is too common to chase: every sentence with it would go
            pats.append((fact, re.compile(r"\b" + re.escape(fact) + r"\b")))
    return pats


def _drop_same_facts(brief, targets, dropped, products, brand_words, take_out, held, ask=""):
    """ANSWERS J2 (BR-0012, 29 Dec 2026: the key message was dropped for "6 pockets", but three scripts and a 'do' line still said "6 pockets"): once a blocked claim is dropped because the catalogue does not show
    one of its facts, every other sentence of the brief that states that same fact (scripts, hooks, visual direction, call to action, notes, the 'do' lines) is checked against the catalogue too, and dropped
    the same way when the catalogue does not show it. The claims gate matches whole claims; a script line that repeats one fact in other words slipped past it."""
    notes = []
    pats = [(label, pat, claim) for sentence, claim, missing in dropped for label, pat in _fact_patterns(sentence, missing)]
    if not pats:
        return notes
    for field, holder in targets:
        text = str(holder.get(field) or "")
        for sentence in [x.strip() for x in _SENTENCES.split(text) if x.strip()]:
            hit = next(((label, claim) for label, pat, claim in pats if pat.search(sentence)), None)
            if not hit or sentence not in str(holder.get(field) or "") or catalogue_check(sentence, products, brand_words, ask=ask)[0]:
                continue
            why = f"it states the same fact as a dropped claim ({hit[0]}), which the store's own catalogue does not show; so it is dropped too (owner rule 29 Dec 2026)"
            take_out(holder, field, sentence, hit[1], why)
            notes.append(f"same unproven fact dropped from {field if holder is brief else 'a concept ' + field}: \"{sentence[:80]}\" ({hit[0]})")
    kept = []
    for line in brief.get("dos") or []:
        hit = next(((label, claim) for label, pat, claim in pats if pat.search(str(line))), None)
        if hit and not catalogue_check(str(line), products, brand_words, ask=ask)[0]:
            held.append({"where": "dos", "sentence": str(line)[:200], "claim": hit[1], "why": f"it states the same fact as a dropped claim ({hit[0]}), which the store's own catalogue does not show"})
            notes.append(f"same unproven fact dropped from the 'do' lines: \"{str(line)[:80]}\" ({hit[0]})")
            continue
        kept.append(line)
    if "dos" in brief:
        brief["dos"] = kept
    return notes


def gate_violations(brief, reg):
    """The claims gate over every text of the brief: a BLOCKED sentence is an error (the brief needs review), a checkable statement nothing verifies is a warning. Returns [{where, rule, severity, message}]."""
    fields = [(f, brief.get(f, "")) for f in ("title", "objective", "audience", "key_message", "tone", "notes_for_creators")]
    for n, concept in enumerate(brief.get("concepts", []), start=1):
        fields += [(f"concept {n} ({concept.get('name', '')}) {f.replace('_', ' ')}", concept.get(f, "")) for f in ("name", "hook", "alt_hook", "script", "visual_direction", "cta", "angle", "tests")]
        fields += [(f"concept {n} ({concept.get('name', '')}) never", line) for line in concept.get("never") or []]
    if brief.get("offer"):
        fields.append(("offer", brief["offer"]))
    found = []
    proven = {c.get("sentence", "") for c in brief.get("claims_checked") or []}                 # ANSWERS I9: a claim proven from the store's own catalogue is not blocked again
    for where, text in fields:
        if not str(text or "").strip():
            continue
        for f in reg.gate(str(text))["findings"]:
            if f["result"] == "BLOCKED" and str(f.get("sentence", ""))[:200] in proven:
                continue
            found.append({"where": where, "rule": "claims-gate", "severity": "error" if f["result"] == "BLOCKED" else "warning", "message": f"{f['result']}: \"{f['sentence'][:120]}\": {f['why']}"})
    return found


_CONCEPT_NUMBERS = re.compile(r"[Cc]oncepts?\s*\(?\s*((?:\d+(?:\s*(?:,|and|to|-|\u2013)\s*)?)+)")


def _question_text(q):
    return str(q.get("text") if isinstance(q, dict) else q)


def split_open_questions(questions, brief):
    """(kept, dropped_by_shape, dropped_by_topic), all as plain text. A question is either a line of text or {text, only_if: [words]}: the second kind is a brand-level question about one subject (a licence, a held-back idea) and is asked only of a brief whose own text mentions one of those words (Follow-up 13 item 6: BR-0004, a Dad's-gift carousel, carried a Shark Tank licence question and a UFC/giveaway/press question although its one concept names neither). Numbers past the brief's last concept and kinds of concept the brief is not are dropped as before."""
    n, kind = len(brief.get("concepts", [])), brief.get("kind") or "video"
    body = json.dumps({"concepts": brief.get("concepts", []), "audience": brief.get("audience", ""), "title": brief.get("title", "")}, ensure_ascii=False).lower()
    kept, by_shape, by_topic = [], [], []
    for q in questions:
        text = _question_text(q)
        numbers = [int(x) for m in _CONCEPT_NUMBERS.finditer(text) for x in re.findall(r"\d+", m.group(1))]
        low = text.lower()
        about_kinds = {k for k in KINDS if f"{k} concept" in low}
        words = [str(w).lower() for w in (q.get("only_if") or [])] if isinstance(q, dict) else []
        if (numbers and max(numbers) > n) or (about_kinds - {kind}):                      # numbers past the brief's last concept, or a kind of concept this brief is not
            by_shape.append(text)
        elif words and not any(re.search(r"(?<![a-z0-9])" + re.escape(w) + r"(?![a-z0-9])", body) for w in words):      # F14 item 14: whole words only ("ip" is not found inside "ship")
            by_topic.append(text)
        else:
            kept.append(text)
    return kept, by_shape, by_topic


def allowed_offers(ruleset):
    return [str(o) for o in ((ruleset.rules.get("claim_rules") or {}).get("allowed_offers") or []) if str(o).strip()]


_COUNT_WORD = r"(\d+|one|two|three|four|five|six|seven|eight)"
_COUNT_LINE = re.compile(r"\b(?:all\s+)?" + _COUNT_WORD + r"\b(\s+(?:concepts?|ad concepts?|creative concepts?)(?:\(s\))?)\b(?!\s+(?:per|for|from|of|in|each|that|which|to test|already|every|a\b))", re.I)


def fix_concept_counts(lines, count):
    """The deliverable lines with the number of concepts made the real one. Only a line that STATES how many concepts the brief holds ('All 6 concept(s) are made') is changed; a line that mentions concepts in another sense ('five concepts per week') is left exactly as written (F28 R10)."""
    out = []
    for line in lines:
        out.append(_COUNT_LINE.sub(lambda m: m.group(0).replace(m.group(1), str(count), 1), str(line), count=1) if "concept" in str(line).lower() else line)
    return out


FIELDS_SYSTEM = ("You complete the missing top-level fields of a creative brief. You are given the ask and the concepts that were already written. "
                 "Reply with JSON only: {\"concepts\": [{\"id\": the field name (objective, audience or key_message), \"hook\": that field's ONE short sentence}]}, one entry per missing field. "
                 "Each sentence is taken from the ask and the concepts; invent no fact, offer, number or claim that is not in them.")
# ANSWERS M9 (the same fault as the hook repair's, fixed for it in ANSWERS L5): the brief's call goes through a lane that checks every answer against the brief's own shape (an object with a "concepts" list whose
# entries carry a "hook"), and the fields call asked for {"objective": ..., "audience": ..., "key_message": ...}, so EVERY free answer failed that check and only Claude, the last route, could answer. The call now
# asks for its answer in the lane's shape (one "concepts" entry per field: its id and, under "hook", the field's sentence); an older flat answer is still read.
FIELD_IDS = ("objective", "audience", "key_message")


def _field_answers(raw):
    """ANSWERS M9: {field: sentence} from the lane-shaped answer (concepts entries with id + hook) or from the older flat answer."""
    if not isinstance(raw, dict):
        return {}
    got = {}
    for entry in raw.get("concepts") or []:
        if isinstance(entry, dict) and str(entry.get("id") or "").strip().lower().replace(" ", "_") in FIELD_IDS:
            got[str(entry["id"]).strip().lower().replace(" ", "_")] = entry.get("hook") or entry.get("text") or ""
    for f in FIELD_IDS:
        if f not in got and raw.get(f):
            got[f] = raw.get(f)
    return got


def ask_missing_fields(brief, ask, brand_name, claude, budget, per_call=90):
    """FOLLOW-UP 52 (Brief #50: objective, audience and key_message came back empty, and a whole-brief revision then made it WORSE, 17 errors against 3): ONLY the missing fields are asked for, in ONE short call, instead of rewriting the whole brief. What comes back is written ONLY into a field that is still empty and is said in the notes; if the call fails the fields stay empty and stay rule errors (nothing is invented by the tool)."""
    missing = [f for f in ("objective", "audience", "key_message") if not " ".join(str(brief.get(f) or "").split())]
    if not missing:
        return []
    concepts = "\n".join(f"- {str(c.get('name') or '')[:60]}: hook {str(c.get('hook') or '')[:140]}; angle {str(c.get('angle') or c.get('script') or '')[:160]}" for c in (brief.get("concepts") or [])[:6] if isinstance(c, dict))
    user = f"Brand: {brand_name}\nThe ask: {' '.join(str(ask or '').split())}\nMissing: {', '.join(missing)}\nConcepts already written:\n{concepts or '(none)'}"
    try:
        raw = counted_json(claude, budget, FIELDS_SYSTEM, user, 500, per_call=per_call)
    except (BriefError, ProviderError) as exc:
        return [f"missing field(s) {', '.join(missing)}: one short field-level call was tried and failed ({str(exc)[:100]}); they stay empty and stay rule errors"]
    filled = []
    answers = _field_answers(raw)
    for f in missing:
        v = " ".join(str(answers.get(f) or "").split())[:300]
        if v:
            brief[f] = v
            filled.append(f)
    left = [f for f in missing if f not in filled]
    return [f"missing field(s) {', '.join(missing)}: asked for ONLY those in one short call (not a whole-brief revision); filled: {', '.join(filled) or 'none'}" + (f"; still empty: {', '.join(left)}" if left else "")]


def cap_single_reference(brief, items, cap):
    """FOLLOW-UP 57 (BR-0025: one approved item was the base of 3 of 3 concepts): with ONE approved item the brief keeps at most `cap` concepts (0 = no cap; the owner sets it as brief_single_reference_max_concepts). The first concepts are kept, the rest are dropped and
    the note says how many and why; nothing is invented. Returns the notes."""
    concepts = brief.get("concepts") or []
    if not cap or len(items or []) != 1 or len(concepts) <= cap:
        return []
    dropped = len(concepts) - cap
    brief["concepts"] = list(concepts[:cap])
    return [f"single-reference cap: only ONE approved Idea Bank item exists, so the brief keeps {cap} concept(s) and drops {dropped} that would rest on the same reference (variety cannot be proven from one item); approve more items to get more concepts (setting brief_single_reference_max_concepts, 0 = no cap)"]


def fill_from_concepts(brief, ask):
    """FOLLOW-UP 60 item 12 (Brief #65: objective, audience and key_message came back as lines copied from the ask): before the ask-copy label, a field still empty is written from the brief's OWN
    concepts: the key message from the angle most concepts share (the first concept's when none repeats), the audience from the audience the concepts name (else the one the ask names), the objective from
    the ask's own goal sentence plus how many concepts answer it. Every such line is labelled 'written by the tool from the concepts'. Nothing is invented. Returns the notes."""
    concepts = [c for c in (brief.get("concepts") or []) if isinstance(c, dict)]
    if not concepts:
        return []
    one = lambda v: " ".join(str(v or "").split())                                                  # noqa: E731
    angles = [one(c.get("angle") or c.get("big_idea") or c.get("idea")) for c in concepts if one(c.get("angle") or c.get("big_idea") or c.get("idea"))]
    auds = [one(c.get("audience")) for c in concepts if one(c.get("audience"))]
    goal = one(str(ask or "").replace("\n", " ").split(".")[0])[:200]
    tag = "[written by the tool from the concepts] "
    fills = {"key_message": (tag + (max(sorted(set(angles)), key=angles.count) if angles else ""))[:300] if angles else "",
             "audience": (tag + max(sorted(set(auds)), key=auds.count))[:300] if auds else "",
             "objective": f"{tag}{goal}: {len(concepts)} concept(s) answer it" if goal else ""}
    done = []
    for f, v in fills.items():
        if v and not one(brief.get(f)):
            brief[f] = v
            done.append(f)
    return [f"field(s) {', '.join(done)} were still empty after two short field calls: written from the brief's own concepts and labelled (nothing invented)"] if done else []


def label_empty_fields(brief, ask):
    """FOLLOW-UP 57: an objective, audience or key message that is STILL empty after the one short field call is never left blank: the tool writes a plain line from the ask's own words and LABELS it as tool-written, so the brief carries no empty field and a person can see
    which lines the model did not write. Nothing is invented: the line is the ask itself (or the audience the ask names). Returns the notes."""
    a = " ".join(str(ask or "").split())
    who = ask_audience(ask) or ""
    fills = {"objective": f"[written by the tool from the ask] Deliver what the ask requests: {a[:200]}" if a else "",
             "audience": f"[written by the tool from the ask] {who}" if who else (f"[written by the tool from the ask] The people the ask is aimed at: {a[:160]}" if a else ""),
             "key_message": f"[written by the tool from the ask] The one idea the ask names: {a[:200]}" if a else ""}
    done = []
    for f, v in fills.items():
        if not " ".join(str(brief.get(f) or "").split()) and v:
            brief[f] = v
            done.append(f)
    return [f"field(s) {', '.join(done)} were still empty after the short field call: filled from the ask's own words and labelled 'written by the tool' (no model line, nothing invented)"] if done else []


def derive_core_fields(brief, ask, for_person):
    """FOLLOW-UP 50 D4: the top-level framing record is written from the concepts' own framing labels (the most common label, with how many of the concepts carry it) when the model wrote the labels but not the record; returns the notes. The record is marked derived and the brief stays 'needs review' on it.
    An empty objective, audience or key message is NOT filled by the tool: it stays a rule error so the automatic revision (which now has its time, see HOOK_REPAIR_SHARE) asks the model for it."""
    notes = []
    labels = [str((c or {}).get("framing") or "").strip().lower() for c in brief.get("concepts") or [] if isinstance(c, dict)]
    labels = [x for x in labels if x]
    fr = brief.get("framing")
    if labels and (not isinstance(fr, dict) or not str(fr.get("decision") or "").strip() or not str(fr.get("why") or "").strip()):
        top = max(set(labels), key=labels.count)
        brief["framing"] = {"derived": True, "decision": top, "why": f"derived by the tool from the concepts' own framing labels: {labels.count(top)} of {len(brief.get('concepts') or [])} concepts are labelled '{top}'; the model did not write the record itself"}
        notes.append(f"framing record was missing: written from the concepts' labels ('{top}', {labels.count(top)} of {len(brief.get('concepts') or [])})")
    return notes


def finish_brief(brief, kind, for_person, offer, items, ruleset, offer_check=None):
    """What the model does not decide, filled in by code: the kind, who it is for, the ONE offer (only the one given to the brief, never a default and never written into the code) and where it goes, a size for every concept, a link for every reference and the
    'done when' checklist. Returns the findings about the offer (an offer the rules do not allow is an error: the claims gate would flag it too)."""
    kind = kind if kind in KINDS else "video"
    allowed = allowed_offers(ruleset)
    offer = " ".join(str(offer or "").split())                                          # the offer comes from the brief's input each time; allowed_offers in the rules is only the GUARD LIST it is checked against
    brief.update({"kind": kind, "offer": offer, "offer_placement": OFFER_PLACEMENT[kind] if offer else ""})
    who = " ".join(str(for_person or "").split())[:80]
    if who:
        brief["for"] = who
    else:
        brief.pop("for", None)                                                          # F27 2.5: nobody was named, so the record carries no empty 'for' (the Word brief prints it only when it is given)
    count = len(brief["concepts"])
    fixed = fix_concept_counts(brief.get("deliverables") or [], count)                  # F27 2.5: BR-0013's own deliverables said 'All 6 concept(s)' for 5 concepts: the model copied a number; the count is always the real one
    if fixed:
        brief["deliverables"] = fixed
    by_id = {i["id"]: i for i in items}
    for c in brief["concepts"]:
        c["size"] = c.get("size") or DEFAULT_SIZE[kind]
        c["reference_links"] = [{"id": r, "url": (by_id.get(r) or {}).get("url", "")} for r in c.get("references", [])]
    brief["done_when"] = done_when(brief)
    findings = []
    for field in ("objective", "audience", "key_message"):                              # v25 (F26 2.2): BR-0012 came back with these three empty and nothing flagged it; an empty one is a rule ERROR on the finished brief, so the automatic revision is told to fill it
        if not str(brief.get(field) or "").strip():
            findings.append({"where": field, "rule": "brief_field_empty", "severity": "error",
                             "message": f"the brief's {field.replace('_', ' ')} is empty: write it (one or two sentences) so creators and the reviewer know it"})
    if offer_check is not None and not offer_check.get("verified", True):                                  # F26 2.5: the brand's own site, read fresh, did not show this offer: it is not printed, and that is an ERROR the brief carries
        findings.append({"where": "offer", "rule": "offer_unverified", "severity": "error",
                         "message": f"the offer '{offer_check.get('asked', '')}' could not be verified on the brand's own site just now, so it is not in this brief: {offer_check.get('reason', '')}"})
    elif offer and offer_check is not None and offer_check.get("verified"):
        pass                                                                                    # verified against the site today: the site, not a stored list, is the authority
    elif offer and offer.lower() not in {a.lower() for a in allowed}:
        findings.append({"where": "offer", "rule": "offer_not_allowed", "severity": "error",
                         "message": f"the offer '{offer}' is not one of this brief's allowed offers" + (f" ({'; '.join(allowed)})" if allowed else " (the rules allow no offer: add it to claim_rules.allowed_offers once the canon verifies it)")})
    return findings


def done_when(brief):
    """The delivery checklist, built from the brief itself (never model-written): what must be true before the work goes out."""
    n = len(brief["concepts"])
    kind = brief.get("kind", "video")
    out = [f"All {n} concept(s) are made, each with its main hook and its alt hook as a separate version to test",
           "Every concept is delivered at its own size: " + ", ".join(dict.fromkeys(c.get("size") or DEFAULT_SIZE[kind] for c in brief["concepts"]))]
    if brief.get("offer"):
        out.append(f"The offer is stated exactly as written (\"{brief['offer']}\") and shown in one place only: {brief['offer_placement']}")
    out += ["Nothing is said or shown that a concept's own Never list rules out", "Every on-screen text follows the rules: no banned character or word, nothing the claims gate flagged",
            {"video": "Each video is cut to the length its format names, with the hook in the first two seconds", "static": "Each image keeps its layout: headline, subline, call to action, offer in its place",
             "carousel": "Each carousel has its cards in order, the hook on the first card and the call to action on the last",
             "cuts": "Each cut uses only the clips and the parts its shot list names, in that order, with the voiceover and on-screen lines over them"}[kind]]
    return out


def revision_problems(record):
    """The problems a revision must fix, as plain lines: the rule and claim violations, the validator bank's findings and what the independent reviewer said."""
    out = [f"{v['where']}: {v['message']}" + (" (BLOCKED claim: remove it, never restate it)" if v.get("rule") == "claims-gate" or "BLOCKED" in v["message"] else "") for v in record.get("violations", [])]
    out += [f"{f['where']}: {f['message']}" for f in record.get("validator_findings", []) if f["severity"] == "error"]
    out += [f"{p['where']}: {p['issue']} (independent reviewer)" for p in (record.get("review") or {}).get("problems", [])]
    out += [f"{f['where']}: {f['message']} (warning)" for f in record.get("validator_findings", []) if f["severity"] != "error"][:12]
    return out


def _seo_client(claude):
    """The SEO lane's client: only the ROUTED client has lanes (free pool first, Claude last). A plain Claude client is never handed this job directly, so Claude is not asked first."""
    return claude.for_job("seo_terms") if callable(getattr(claude, "for_job", None)) else None


def one_client_per_model(factory):
    """ANSWERS K5 (Brief #79, 30 Dec: the writer used the free pool, but the hook repair, the reviewer and the revision each got a NEW client that started its own gateway, so their pool time ran out
    while it started and Claude answered alone; their spending records also overwrote each other, so the ledger showed none of those calls): the same client for the same model all through one brief.
    A factory that is already shared is returned as it is."""
    if getattr(factory, "_one_per_model", False):
        return factory
    made = {}

    def claude_for(model):
        if model not in made:
            made[model] = factory(model)
        return made[model]
    claude_for._one_per_model = True
    return claude_for


def pool_notes_since(client, seen, limit=3):
    """ANSWERS K5: what the pool client said during one step (why the free pool had no answer), so a step that fell back to Claude says why in the brief's own notes."""
    got = [str(n) for n in list(getattr(getattr(client, "_routed", client), "notes", []) or [])[seen:]]
    return [n[:220] for n in got[:limit]]


def make_brief(brand, store, *, brief_name, ask, ruleset, decisions, claude_for, settings, budget, now, drive=None,
               include_maybe=False, request_id="", revise_of=None, kind="", for_person="", offer="", offer_http=None, idea_ids=()):
    """Write, check and save one brief from the approved items. Returns the saved record. Raises BriefError with the fix if it cannot."""
    minutes = getattr(settings, "brief_budget_minutes", 0) or 0
    claude_for = one_client_per_model(claude_for)                                                   # ANSWERS K5: one pool client (one gateway, one spending ledger) per model for the whole brief
    _CLOCK["deadline"] = (time.monotonic() + minutes * 60) if minutes > 0 else None                # F27 2.4: the whole brief has a wall-clock budget; the job's own limit is never what ends it
    _CLOCK["laps"], _CLOCK["routes"], _CLOCK["step"] = [], [], "writer"
    _CLOCK["repair"] = False
    _CLOCK["hold"] = minutes * 60 * min(90, max(0, int(getattr(settings, "brief_hook_repair_percent", 25)))) / 100 if minutes > 0 else 0          # FOLLOW-UP 54: this share of the budget is held back for hook repair
    state = catalogue_state(brand.slug, store, now)
    if not state["usable"]:
        raise BriefError("the catalogue cannot be used right now: " + " ".join(state["reasons"]))
    if not " ".join(str(ask or "").split()):
        raise BriefError("say what the brief is for (the ask)")
    bank = store.read_ideabank(brand.slug)
    items = approved_items(bank, decisions, include_maybe, request_id, idea_ids)
    named = named_ideas_note(bank, decisions, list(idea_ids or ()), items, include_maybe)
    if named:
        print(named)
    if not items:
        if idea_ids:
            raise BriefError(f"none of the Idea Bank rows named for this brief can be used: {named}; mark them Use in the Decision column, run the sheet update, then this again (or leave the ideas box blank to use every approved row)")
        raise BriefError("no Idea Bank item is approved: mark rows Use in the Decision column of the Idea Bank tab"
                         + (f" (for request {request_id})" if request_id else "") + ", then run the sheet update, then this again")
    products = product_table(store, brand.slug, ruleset)
    if not products:
        raise BriefError("no product in the catalogue is allowed by this brief's rules")
    canon_reg, canon_block, canon_notes = canon_layer(store, brand.slug)
    candidates, notes, calls = [], [], 0
    extras = extras_text(store, brand, items, motion=_motion_for(ask, items), assets=_assets_of(store, brand)) + (("\n\n" + canon_block) if canon_block else "")
    try:                                                                                                       # FOLLOW-UP 46 item 6: the writer sees the hook formulas before it writes
        _shapes = hook_shapes_block(FORMULAS.load_library(CONN.external_dir(), brand=brand.slug), kind)
    except Exception:                                                                                          # noqa: BLE001 - a missing library never stops a brief
        _shapes = ""
    prior = (revise_of or {}).get("content") or {}
    kind = kind or prior.get("kind") or "video"                                                             # a revision keeps the kind, the recipient and the offer of the brief it revises unless told otherwise
    for_person = for_person or prior.get("for", "")
    offer = offer or prior.get("offer", "")
    allowed = allowed_offers(ruleset)
    offer_check = OFFERS.check(getattr(brand, "domain", ""), offer, http=offer_http, now=now) if offer else None                 # F26 2.5: fresh read of the brand's own site, every time an offer is asked for
    if offer_check is not None:
        offer_check["asked"] = " ".join(str(offer).split())
        for _line in offer_check.get("attempt_lines") or []:                                                                  # follow-up 30 4.1: every read attempt (route, result, why it switched) is in the run summary
            print(_line, flush=True)
        if offer_check.get("attempts") and not any(a["ok"] for a in offer_check["attempts"]):
            print(f"offer read: EVERY route failed for '{offer_check['asked']}': the offer is left blank for review, never printed unverified", flush=True)
        if offer_check.get("adopted"):
            print(f"offer read: asked '{offer_check['asked']}', the site says '{offer_check['offer']}': the brief uses the site's phrase ({offer_check['reason']})", flush=True)     # FOLLOW-UP 31 RF12: the brief USES the live offer and says where it came from
        offer = offer_check["offer"]                                                                                          # what is not verified is dropped here: nothing downstream can print it
    import copy
    import dataclasses
    live_rules = copy.deepcopy(ruleset.rules)
    live_rules.setdefault("claim_rules", {})["allowed_offers"] = ([offer_check["site_phrase"], offer] if offer_check and offer_check.get("verified") and offer else [])      # the allowed-offer list of THIS brief is what the site showed today (never a stored one): the claims gate flags any other offer in the copy
    ruleset = dataclasses.replace(ruleset, rules=live_rules)
    allowed = allowed_offers(ruleset)
    extras += KIND_ADDENDA.get(kind, "") and ("\n\n" + KIND_ADDENDA[kind].strip())
    footage_clips = FOOTAGE.load(store, brand.slug).get("clips", []) if kind == "cuts" else []
    if kind == "cuts":
        block = FOOTAGE.prompt_block(footage_clips)
        if not block:
            raise BriefError("a cuts brief needs the footage inventory, and there is none with clip lengths yet: put the brand's clips in the Footage folder (Google Drive: <Idea Bank folder> / <brand> / Footage), run Actions > Footage > scan, then make the brief again")
        extras += "\n\n" + block
    stored_reviews = REVIEWS.load(store, brand.slug).get("reviews", [])
    quote_block = REVIEWS.prompt_block(REVIEWS.pick_for_prompt(stored_reviews, list(products)))
    if quote_block:
        extras += "\n\n" + quote_block
    seo_material, _seo_counts = SEO.gather(brand.name, list(products), stored_reviews, items)                  # F22: the SEO port: terms and a title written into the brief (auto-approved, editable)
    seo_info, seo_note = SEO.ensure(store, brand.slug, _seo_client(claude_for(settings.brief_models[0])), material=seo_material, now=now)
    if SEO.prompt_block(seo_info):
        extras += "\n\n" + SEO.prompt_block(seo_info)
    if offer and (offer_check is not None or " ".join(offer.split()).lower() in {a.lower() for a in allowed}):                  # only an offer the rules allow is ever put in front of the writer; any other is an error finding below
        extras += f"\n\nThe ONE offer for this brief, stated exactly as written and placed once ({OFFER_PLACEMENT.get(kind, OFFER_PLACEMENT['video'])}): {' '.join(offer.split())}"
    revise = {"brief": revise_of["content"], "problems": revision_problems(revise_of)} if revise_of else None
    def finish(brief, violations):
        """Everything done to a written brief before it is assessed: the offer, the customer quotes, the footage cuts. Used for the first version and for every automatic revision."""
        notes.extend(ask_missing_fields(brief, ask, brand.name, SR.for_job(claude_for(settings.brief_models[0]), "brief_revise"), budget))          # FOLLOW-UP 52: only the empty fields, one short call, BEFORE any whole-brief revision
        if any(not " ".join(str(brief.get(f) or "").split()) for f in ("objective", "audience", "key_message")):                       # FOLLOW-UP 60 item 12: ONE more short call before any copy of the ask
            notes.extend(ask_missing_fields(brief, ask, brand.name, SR.for_job(claude_for(settings.brief_models[0]), "brief_revise"), budget))
        notes.extend(fill_from_concepts(brief, ask))
        notes.extend(label_empty_fields(brief, ask))                                                          # FOLLOW-UP 57: still empty after the short call: filled from the ask and labelled, never blank
        notes.extend(cap_single_reference(brief, items, getattr(settings, "brief_single_reference_max_concepts", 0)))                      # FOLLOW-UP 57: one approved item never carries 3 of 3 concepts
        notes.extend(derive_core_fields(brief, ask, for_person))                                              # FOLLOW-UP 50 D4: before the checks, so an empty field the tool can fill honestly is not reported as empty
        offer_findings = finish_brief(brief, kind, for_person, offer, items, ruleset, offer_check)
        by_review = {r["id"]: r for r in stored_reviews}
        notes.extend(enforce_variety(brief, stored_reviews, quotes_used_before(store.list_briefs(brand.slug), (revise_of or {}).get("id", ""))))                   # FOLLOW-UP 32: variety is ENFORCED, every replacement reported
        notes.extend(fill_gaps(brief, stored_reviews, quotes_used_before(store.list_briefs(brand.slug), (revise_of or {}).get("id", "")), footage_clips, kind,
                               fill_quotes=bool(getattr(settings, "brief_fill_quotes", True)), fill_clips=bool(getattr(settings, "brief_fill_clips", True)), ask=ask))                  # FOLLOW-UP 46 item 6: an empty quote or an empty cut is filled from real material and said
        notes.extend(product_fit_notes(brief, products, ask))                                                  # FOLLOW-UP 52: product audience read from the catalogue's own words, a warning only
        for c in brief["concepts"]:
            if c.get("quote") and c["quote"].get("review_id") in by_review:
                c["quote"]["attribution"] = REVIEWS.attribution(by_review[c["quote"]["review_id"]])
        from . import storyboard as SBD
        violations = list(violations) + offer_findings + REVIEWS.check_quotes(brief, stored_reviews) + (FOOTAGE.check_clips(brief, footage_clips, SBD.parse_seconds) if kind == "cuts" else [])
        if kind == "cuts":
            cut_ids = {part["clip"] for c in brief["concepts"] for part in c.get("clips") or []}
            brief["footage_used"] = {x["id"]: {"name": x["name"], "path": x["path"], "seconds": x["seconds"], "url": x["url"]} for x in footage_clips if x["id"] in cut_ids}          # what the Word brief needs to show each cut, kept with the brief              # a customer quote is word for word from one stored review, or an error
        return violations

    for model in settings.brief_models:
        client = claude_for(model)
        seen_calls, seen_notes = len(getattr(client, "calls", [])), len(getattr(client, "notes", []))
        lap_started = time.monotonic()
        _CLOCK["step"], seen_routes = "writer", len(_CLOCK["routes"])
        _CLOCK["repair"] = False
        try:
            brief, violations, model_notes, used = write_brief(client, brand, ask, items, products, ruleset, settings, budget, extras, revise=revise, shapes=_shapes)
            lap("writer", lap_started)
        except BriefError as exc:
            notes.append(f"{model}: {exc}" + "".join(f" [{n}]" for n in list(getattr(client, "notes", []))[seen_notes:][:4]))
            continue
        violations = finish(brief, violations)
        route = list(getattr(client, "calls", []))[seen_calls:]
        answered = [r for st, r in _CLOCK["routes"][seen_routes:] if r]
        actual = answered[-1] if answered else ""                                                          # the provider/model that answered the call whose text was used
        built_by = ("the pool (lane brief_json)" if route and set(route) == {"gateway"} else "Claude (the pool had no usable answer)" if route and "gateway" not in route else "the pool, then Claude" if route else model if not hasattr(client, "calls") else "not recorded (the routed client recorded no call for this draft)")          # a plain Claude client has no router: its configured model IS the writer; a routed client that recorded nothing is said to have recorded nothing
        if actual:
            built_by += f": {actual}"
        model_notes = [f"writer: {built_by}"] + [n for n in list(getattr(client, "notes", []))[seen_notes:]] + model_notes          # why the pool did not write it is in the brief's notes, not only in the log
        calls += used
        candidates.append({"model": model, "brief": brief, "violations": violations, "notes": model_notes, "built_by": built_by})
    if not candidates:
        raise BriefError("no model produced a usable brief: " + "; ".join(notes))
    best, judged = pick_best(candidates, claude_for(settings.brief_models[0]) if len(candidates) > 1 else None, budget,
                             set(settings.brief_models))
    won = candidates[best]
    won["notes"] = list(won["notes"]) + [seo_note]
    notes = list(canon_notes) + notes + won["notes"] + judged             # the canon note is part of a brief that was written, never of the reason none was
    library = FORMULAS.load_library(CONN.external_dir(), brand=brand.slug)                                                    # Stage 5: the validator bank (exact checks) and the independent reviewer, on the brief that won

    def assess(brief_obj, found):
        """The checks that run on the brief that won, and again on every automatic revision of it: the SEO stamp, the claims gate, the typography swap, the validator bank and the independent reviewer. Returns (violations, bank findings, review)."""
        SEO.stamp_brief(brief_obj, seo_info)
        if canon_reg is not None:
            notes.extend(hold_unverified_claims(brief_obj, canon_reg, _hold_enabled(), pending=licence_pending_claims(getattr(brand, "claims", None)), products=products, brand_words=(getattr(brand, "name", "") or "").split(), ask=ask))
            found = list(found) + gate_violations(brief_obj, canon_reg)                                       # every claim in the brief goes through the gate
        else:
            notes.extend(hold_unverified_claims(brief_obj, None, _hold_enabled(), pending=licence_pending_claims(getattr(brand, "claims", None)), ask=ask))     # AUDIT-FIX C17: a licence whose guidelines are not received is held even before the brand has a canon ledger
        notes.extend(review_flags(brief_obj, products, (getattr(brand, "name", "") or "").split(), ask))       # ANSWERS K claim rule: listed for the owner, nothing removed
        swapped = normalise_typography(brief_obj)
        if swapped:
            found = refresh_after_swap(found, brief_obj, ruleset, products, brand.claims)                                  # FOLLOW-UP 55: the findings were counted BEFORE the swap (Brief #56 reported 15 errors, 11 of them dashes already replaced); the character findings are re-checked on the swapped text
            notes.append(f"{swapped} typographic mark(s) that read as AI-written (long dashes, curly quotes, arrows) were swapped for plain ones in the writer's own text; customer quotes are left exactly as written")
        hook_started = time.monotonic()
        _hook_client = claude_for(won["model"])
        _hook_seen = len(getattr(getattr(_hook_client, "_routed", _hook_client), "notes", []) or [])
        try:
            _hn, _hc = repair_hooks(brief_obj, library, ruleset, SR.for_job(claude_for(won["model"]), "brief_revise"), budget, max_seconds=(minutes * 60 * (float(getattr(settings, "brief_hook_repair_percent", HOOK_REPAIR_SHARE * 100)) / 100) if minutes else None), call_seconds=float(float(getattr(settings, "brief_hook_call_seconds", HOOK_CALL_SECONDS))), ask=ask)           # FOLLOW-UP 35 §2.3
            notes.extend(_hn)
            if any("could not be asked" in str(x) or EMPTY_REWRITE in str(x) for x in _hn):                  # ANSWERS L5: an empty answer also says why the free pool did not answer
                notes.extend("hook repair: pool: " + n for n in pool_notes_since(_hook_client, _hook_seen))     # ANSWERS K5: why the free pool did not answer, when Claude had to
            notes.extend(gap_lines(brief_obj, brief_obj.get("kind", ""), bool(stored_reviews)))
        except Exception as exc:                                                                                     # noqa: BLE001 - never stops a brief
            notes.append(f"hook repair: not run ({exc.__class__.__name__}: {str(exc)[:100]})")
        lap("hook repair", hook_started)                                      # FOLLOW-UP 50 D4: the time of each part is recorded on its own, so the next slow brief says which part was slow
        bank = VALIDATORS.brief_bank(brief_obj, library)
        if bank:
            stats = VALIDATORS.summarise(bank)
            notes.append(f"validator bank: {stats['errors']} error(s) and {stats['warnings']} warning(s) ({', '.join(stats['rules'])})")
        _CLOCK["step"] = "reviewer"
        review_started = time.monotonic()
        review_client = claude_for(settings.brief_models[0])
        rev = VALIDATORS.review(brief_obj, bank, SR.for_job(review_client, "brief_review"), rules_note=_rules_text(ruleset),
                                backup=(claude_for(settings.brief_models[-1]) if len(settings.brief_models) > 1 and settings.brief_models[-1] != settings.brief_models[0] else None),
                                ask=" ".join(str(ask or "").split()), facts=reviewer_facts(brief_obj, stored_reviews, found))
        lap("reviewer", review_started)
        _CLOCK["routes"].append(("reviewer", str(getattr(getattr(review_client, "_routed", review_client), "last_route", "") or "")))
        rev, set_aside = drop_contradicted(rev, brief_obj, stored_reviews, found)
        try:
            _before_swaps = check_brief(brief_obj, ruleset, products, brand.claims) if (rev.get("verdict") == "revise" and rev.get("problems")) else None
        except Exception:                                                                                  # noqa: BLE001 - the checks never stop a brief; without a "before" no swap is made
            _before_swaps = None
        rev, swapped = apply_reviewer_word_swaps(rev, brief_obj) if _before_swaps is not None else (rev, [])          # ANSWERS M11: a reviewer problem that is only a word swap it names is made by the tool
        notes.extend(swapped)
        if swapped:                                                                                        # ANSWERS M REVIEW R1: the swapped-in words go through the same exact checks; a NEW finding stays on the brief
            _added, _unchecked = [], []                                                                    # ANSWERS M CHECK (2 Jan 2027): each check is tried on its own, so one that fails never drops what another found
            try:
                _added = findings_added_by_swap(_before_swaps, brief_obj, ruleset, products, brand.claims)
            except Exception as exc:                                                                       # noqa: BLE001
                _unchecked.append(f"the brief rules ({exc.__class__.__name__})")
            if canon_reg is not None:
                try:
                    _known = {(str(v.get("where")), str(v.get("rule")), str(v.get("message"))) for v in list(found) + _added if isinstance(v, dict)}
                    _added += [v for v in gate_violations(brief_obj, canon_reg) if isinstance(v, dict) and (str(v.get("where")), str(v.get("rule")), str(v.get("message"))) not in _known]
                except Exception as exc:                                                                   # noqa: BLE001
                    _unchecked.append(f"the claims gate ({exc.__class__.__name__})")
            try:                                                                                           # ANSWERS M CHECK: the validator bank (hook length, missing fields, invisible characters) also ran before the swaps
                _bank_seen = {(str(v.get("where")), str(v.get("rule"))) for v in errors_of(bank or [])}
                bank = list(VALIDATORS.brief_bank(brief_obj, library))
                _added += [v for v in errors_of(bank) if (str(v.get("where")), str(v.get("rule"))) not in _bank_seen]
            except Exception as exc:                                                                       # noqa: BLE001
                _unchecked.append(f"the validator bank ({exc.__class__.__name__})")
            if _added:
                found = list(found) + [v for v in _added if v not in (bank or [])]
                notes.append(f"a reviewer word swap broke {len(_added)} rule(s) of the brief ({'; '.join(str(v.get('where')) + ': ' + str(v.get('rule')) for v in _added[:3])}): the finding stays, so the brief is not passed")
            if _unchecked:                                                                                 # ANSWERS M CHECK: words nobody checked never make a brief ready
                found = list(found) + [{"where": "reviewer word swaps", "rule": "swap_not_rechecked", "severity": "error",
                                        "message": "the words the tool swapped in at the reviewer's request could not be checked again by " + " and ".join(_unchecked) + ": a person reads them before the brief is used"}]
                notes.append(f"the exact checks could not be repeated after the reviewer's word swaps ({'; '.join(_unchecked)}): the swaps stand and the brief is not passed; it is left for review")
        if set_aside:
            notes.append("reviewer problem(s) set aside because the tool's own exact checks contradict them: " + " | ".join(x[:220] for x in set_aside))
        notes.append(f"independent review: {rev['verdict']}" + ("".join(f"; {p['where']}: {p['issue']}" for p in rev["problems"][:4]) if rev["problems"] else "") + (f" ({rev['why']})" if rev.get("why") else ""))
        return found, bank, rev

    lap_started = time.monotonic()
    won["violations"], bank_findings, review = assess(won["brief"], won["violations"])
    lap("checks and reviewer", lap_started)
    for round_no in range(1, settings.brief_auto_revisions + 1):
        # F24 2.1: a brief the checks or the reviewer still reject is REVISED by the tool itself (the same revise path a person starts with "revise"), up to brief_auto_revisions times, instead of being saved for a person to fix.
        before = _open_problems(won["violations"], bank_findings, review)
        if before == (0, 0):
            break
        if calls >= settings.brief_max_calls:
            notes.append(f"automatic revision {round_no} not run: the {settings.brief_max_calls}-call limit for one brief is used")
            break
        left = time_left()
        if left is not None and left < MIN_REVISION_SECONDS:
            notes.append(f"automatic revision {round_no} not run: only {max(0, round(left))} second(s) are left of this brief's {minutes}-minute time budget (a revision and its review need about {MIN_REVISION_SECONDS // 60} minutes); the brief as it stands is kept and listed as needing review")
            break
        lap_started = time.monotonic()
        _CLOCK["step"], seen_routes2 = f"reviser {round_no}", len(_CLOCK["routes"])
        _CLOCK["repair"] = False
        problem_record = {"violations": won["violations"] + occasion_findings(won["brief"], ask), "validator_findings": bank_findings, "review": review}          # ANSWERS K6: the revision is told which hooks miss the ask's occasion
        try:
            brief2, violations2, model_notes2, used2 = write_brief(claude_for(won["model"]), brand, ask, items, products, ruleset, settings, budget, extras, revise={"brief": won["brief"], "problems": revision_problems(problem_record)}, shapes=_shapes)
        except Exception as exc:                                                                 # noqa: BLE001 - the brief already written is never lost to a failure of its revision
            notes.append(f"automatic revision {round_no} failed ({str(exc)[:160]}); the version before it is kept")
            break
        calls += used2
        violations2 = finish(brief2, violations2)
        saved_notes = len(notes)
        violations2, bank2, review2 = assess(brief2, violations2)
        lap(f"automatic revision {round_no}", lap_started)
        after = _open_problems(violations2, bank2, review2)
        if after <= before and (after < before or len(review2.get("problems") or []) <= len(review.get("problems") or [])):          # F25 2.4: at the same error count and verdict, a revision that leaves MORE reviewer problems is no progress
            won["brief"], won["violations"], bank_findings, review = brief2, violations2, bank2, review2
            revised_by = [r for st, r in _CLOCK["routes"][seen_routes2:] if r and st.startswith("reviser")]
            if revised_by:
                won["built_by"] = f"{won.get('built_by', won['model']).split(':')[0]}, revised by {revised_by[-1]}"          # F27 7.3: built_by names who wrote the brief that WON, including its revisions
            notes.append(f"automatic revision {round_no}: {after[0]} error(s) and {'a revise verdict' if after[1] else 'no revise verdict'} left (was {before[0]} and {'a revise verdict' if before[1] else 'none'})" + (f"; {'; '.join(model_notes2[:3])}" if model_notes2 else ""))
        else:
            del notes[saved_notes:]
            notes.append(f"automatic revision {round_no} was not better and was not used: {after[0]} error(s) against {before[0]}, {'a revise verdict' if after[1] else 'no revise verdict'} against {'a revise verdict' if before[1] else 'none'}, "
                         f"{len(review2.get('problems') or [])} reviewer problem(s) against {len(review.get('problems') or [])}")          # ANSWERS M11 (Brief #81 said 'made the brief worse (0 error(s) against 0)': the reviewer problems decided it, and the note did not say so)
            break
    if _CLOCK["laps"]:
        notes.append("time spent: " + ", ".join(f"{n} {sec}s" for n, sec in _CLOCK["laps"]) + (f"; budget {minutes} minute(s)" if minutes else "; no time budget"))
    rules_version, rules_before = VALIDATORS.note_rules_version(store, brand.slug, ruleset.digest, now)
    if rules_before:
        notes.append(f"the brief rules changed since the last brief: version {rules_before} -> {rules_version}")
    shown = [i for i in items if i["id"] in {r for c in won["brief"]["concepts"] for r in c["references"]}]
    images, picture_notes = saved_pictures(shown, drive, settings.brief_images_per_item)
    notes += picture_notes
    notes += reference_lines(items, shown, images, drive, kind, won["brief"])                       # FOLLOW-UP 51 (Harish: photos/posts check): exactly which posts and pictures this brief used, or why none
    if named:
        notes.append(named)                                                                         # ANSWERS H8: the rows named for this brief, used or left out with why
    record = {"id": store.next_brief_id(brand.slug), "brief": brief_name, "ask": " ".join(ask.split()), "created": now,
              "status": "needs review" if (errors_of(won["violations"]) or errors_of(bank_findings) or review["verdict"] == "revise") else "ready", "items": [i["id"] for i in items],
              "used_items": [i["id"] for i in shown], "violations": won["violations"], "models": [won.get("built_by", won["model"])]
              + [c.get("built_by", c["model"]) for c in candidates if c is not won], "offer_check": offer_check or {}, "claude_models_configured": [c["model"] for c in candidates], "models_note": "models says WHO WROTE each draft (the pool, or Claude when the pool had no usable answer); claude_models_configured is the settings list of Claude models the writer would fall back to, not a statement that one wrote this brief. roles says, per role, the provider/model that answered each call: writer, reviewer and reviser (revision).", "notes": notes, "drive_link": "", "title": won["brief"]["title"],
              "roles": _roles(), "request_id": request_id, "rules_digest": ruleset.digest, "rules_version": rules_version, "review": review, "validator_findings": bank_findings, "content": won["brief"], "framing": won["brief"].get("framing"), "framing_gaps": framing_findings(won["brief"]),
              "built_by": won.get("built_by", won["model"]), "revision": ((revise_of or {}).get("revision") or 0) + 1 if revise_of else 0, "revision_of": (revise_of or {}).get("id", "")}
    record["canon_version"] = (lambda v: {k: v[k] for k in ("version", "digest", "approved", "waiting")})(canon_reg.canon_version()) if canon_reg is not None else None          # ANSWERS-8: the canon this brief was written from, kept with the brief
    if record["status"] == "ready" and any(f.get("severity") == "error" for f in framing_findings(won["brief"])):               # F29 5.5: a brief that does not record which framing was chosen, and why, is not ready
        record["status"] = "needs review"
        notes.append("the brief records no framing decision (who the hooks speak to, in what role, and the evidence): it cannot be ready until it does")
    for why in ready_blockers(review, won["brief"], *_ready_switches()):        # AUDIT-FIX C11: 'ready' only on a reviewer PASS and with core fields the model wrote
        if record["status"] == "ready":
            record["status"] = "needs review"
        notes.append(f"not ready: {why}")
    reconcile_used_items(record)
    last_repair = max([i for i, n in enumerate(record["notes"]) if re.match(r"(one repair pass|repair pass \d+): \d+ rule error", n)] or [-1])
    record["notes"] = [(re.sub(r"^(one repair pass|repair pass \d+):.*", lambda m: f"{m.group(1)}: {checks_text(record)} (the same sentence the summary line gives, after the validator bank and the reviewer ran)", n) if i == last_repair else n) for i, n in enumerate(record["notes"])]          # F15 item 6: the LAST repair note carries the final counts
    meta = {"id": record["id"], "brief": brief_name, "ask": record["ask"], "created": now}
    docx = build_docx(won["brief"], brand, meta, items, images, list(won["violations"]) + bank_findings, ruleset, notes)
    if drive is not None:
        try:
            folder = drive.briefs_folder(drive.brand_folder(brand.name))
            file_id = drive.upload(folder, f"{record['id']} - {safe_name(file_title(record['title'], record['ask']), 60)}.docx", docx, DOCX)          # ANSWERS L1: never the held-claim placeholder
            record["drive_link"] = file_url(file_id)
        except DriveError as exc:
            record["notes"].append(f"the file was not saved in Drive ({exc}); the copy in the repository is the only one")
    store.write_brief(brand.slug, record, docx)
    try:                                                                                                            # AUDIT-FIX L05: written AFTER the brief record is saved, so Batch 3 never points at a BR id that a failed write left missing
        store.write_extra(brand.slug, "last_brief", {"id": record["id"], "title": record["title"], "status": record["status"], "created": now, "violations": record["violations"], "brief": won["brief"]})     # the storyboard stage and the draft-video step read the latest brief from here
    except OSError:
        pass
    return record
