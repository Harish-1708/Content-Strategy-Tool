"""STRICT JSON OUTPUT on the pool's JSON lanes (a lane whose name ends in _json).

Where a provider is known to accept a response format, the request asks for it: the answer is then a syntactically valid JSON OBJECT by construction, instead of text that has to be repaired. Two levels:
  json_schema  the provider enforces a schema (we send the plain object schema: the lanes' own field checks stay in force, because a lane's shape is checked by validate.py, not here);
  json_object  the provider guarantees valid JSON, with no schema.
The table below is each vendor's documented support, NOT a live result: no call to any provider was made to write it (see `report()`; the first live run shows which providers refuse it). A provider that refuses the
field (HTTP 400/422 naming response_format) is asked again WITHOUT it, once, and its refusal is remembered for the run: validation plus the retry in validate.py remain the fallback for every provider and every lane."""
import re

SUPPORT = {
    "openrouter": ("json_object", "depends on the routed model; models that do not support it are skipped by the provider"),
    "groq": ("json_object", "json_schema only on some models; json_object works on all chat models"),
    "cerebras": ("json_schema", "documented structured outputs"),
    "mistral": ("json_schema", "json_object and json_schema both documented"),
    "google": ("json_schema", "Gemini's OpenAI-compatible endpoint accepts response_format json_schema"),
    "cloudflare": ("json_schema", "Workers AI JSON mode takes a schema"),
    "nvidia": ("json_object", "NIM accepts response_format json_object on most chat models"),
    "sambanova": ("json_object", "documented JSON mode"),
    "cohere": ("json_object", "documented response_format json_object"),
    "huggingface": ("json_schema", "inference providers: depends on the routed provider"),
    "github": ("json_schema", "retired by GitHub on 30 July 2026: never called"),
}
OBJECT_SCHEMA = {"name": "answer", "strict": False, "schema": {"type": "object"}}
LANE_SCHEMAS = {                                          # F14 item 14: the JSON lanes whose shape is fixed by their own prompt send THAT shape (required fields and their types), not just "an object"; the lane's own checks stay in force
    "brief_json": {"name": "brief", "strict": False, "schema": {"type": "object", "required": ["title", "concepts"], "properties": {"title": {"type": "string"}, "concepts": {"type": "array", "items": {"type": "object"}}}}},
    "brief_review_json": {"name": "review", "strict": False, "schema": {"type": "object", "required": ["verdict"], "properties": {"verdict": {"type": "string", "enum": ["pass", "revise"]}, "problems": {"type": "array", "items": {"type": "object"}}}}},
    "idea_score_json": {"name": "scores", "strict": False, "schema": {"type": "object", "required": ["items"], "properties": {"items": {"type": "array", "items": {"type": "object", "required": ["id", "summary"]}}}}},
    "conflict_check_json": {"name": "relations", "strict": False, "schema": {"type": "object", "required": ["relations"], "properties": {"relations": {"type": "array", "items": {"type": "object"}}}}},
}
REFUSED = re.compile(r"response_format|json_schema|json mode|json_object|structured output", re.I)


def is_json_lane(lane):
    return bool(lane) and str(lane).endswith("_json")


def response_format_for(provider, lane, refused=()):
    """The `response_format` field for this provider and lane, or None (a lane that is not a JSON lane, a provider not in the table, or one that refused it earlier in this run)."""
    if not is_json_lane(lane) or provider in refused or provider not in SUPPORT or provider == "github":
        return None
    kind = SUPPORT[provider][0]
    return {"type": "json_schema", "json_schema": LANE_SCHEMAS.get(str(lane), OBJECT_SCHEMA)} if kind == "json_schema" else {"type": "json_object"}


def refusal(message):
    """True when a provider's error says it did not accept the response format."""
    return bool(REFUSED.search(str(message or "")))


def report():
    """Plain lines: which providers are asked for strict output, at which level, and what is NOT known."""
    lines = ["Strict JSON output on the pool's JSON lanes (from each vendor's documentation, not measured live):"]
    for pid, (kind, note) in sorted(SUPPORT.items()):
        if pid != "github":
            lines.append(f"  {pid}: {kind} ({note})")
    lines.append("  schemas sent to the json_schema providers: " + ", ".join(sorted(LANE_SCHEMAS)) + " (their own required fields); every other JSON lane sends a plain object")
    lines.append("  every other provider: not asked (support unknown); its answers are checked and retried by validate.py, as before")
    lines.append("  a provider that refuses the field is asked again without it, once, and not asked again in the run")
    return lines
