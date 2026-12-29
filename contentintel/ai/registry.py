"""The provider registry (ai_providers.yaml) and the approved-model allowlist: what exists, what is on, what each may receive.

Nothing is on by default. A provider carries the terms found when it was checked, and a ceiling set by those terms. A person
may raise the ceiling only through an explicit, dated owner_override naming who decided and why; that choice is the owner's,
it is recorded in version control, and the loader refuses an override that has no author, date or reason. Restricted data may
reach Claude only. A model is routable only if it is listed and approved for its provider: the remote gateway catalogue can
add models, but it can never make one routable.
"""
from dataclasses import dataclass, field
from pathlib import Path

import yaml

from . import data_class as dc

DEFAULT_PATH = "ai_providers.yaml"
# endpoints a provider may be called at directly (everything else goes through the local gateway); a prompt is never sent to an address typed into a file
DIRECT_ENDPOINTS = ("https://openrouter.ai/api/v1", "https://oai.endpoints.kepler.ai.cloud.ovh.net/v1", "https://aihorde.net/api/v2", "https://api.anyapi.ai/v1")
TERMS_STATUS = ("verified", "verified_secondary", "upstream_documented", "declared_only", "unverified", "owner_decision")
CLAUDE = "claude"
DEFAULT_PACING = {"fast_wait_seconds": 2, "max_wait_seconds": 120}                      # how long a call may wait for a free slot at one provider before another is tried first, and before it gives up


class RegistryError(Exception):
    pass


@dataclass(frozen=True)
class Model:
    id: str
    approved: bool
    capabilities: tuple
    price: dict
    note: str = ""
    internal: bool = True                     # the owner's per-route switch: false takes Internal data off this one model (Public is unaffected)
    auto_removed: str = ""                    # ANSWERS-19/22: why the daily health run took this model OFF the approved list (ai_removed_models.json, "unapproved": true); "" = not removed. It comes back by itself when it answers again


@dataclass(frozen=True)
class Provider:
    id: str
    label: str
    enabled: bool
    experimental: bool
    paid: bool
    ceiling: str
    override: dict
    approved_classes: tuple
    credential_env: tuple
    gateway_platform: str
    terms: dict
    limits: dict
    price_per_million: dict
    models: tuple
    direct: dict = field(default_factory=dict)      # a provider called straight from this tool (not through the gateway): {base_url}
    omniroute: dict = field(default_factory=dict)   # {provider}: held by OmniRoute (the second gateway) under that provider id; its model ids are `provider/model`
    timeout_seconds: int = 0                        # 0 = the client's own default (90 s); a provider whose free endpoint queues (NVIDIA's) can ask for more
    retired: dict = field(default_factory=dict)     # {date, source, reason}: withdrawn by its provider for good. The record is kept; it is never enabled, routed to or called
    owner_skip: dict = field(default_factory=dict)  # ANSWERS-12: {date, reason}: the owner decided NOT to use this provider (Cerebras: paid). Reported as "skipped by owner", never as "no key" or broken; never switched on

    @property
    def effective_ceiling(self):
        return self.override.get("ceiling", self.ceiling) if self.override else self.ceiling

    def can_receive(self, data_class):
        return data_class in self.approved_classes and dc.within(self.effective_ceiling, data_class)

    def model(self, model_id):
        return next((m for m in self.models if m.id == model_id), None)

    def price_for(self, model_id):
        m = self.model(model_id)
        return (m.price if m and m.price else None) or self.price_per_million


@dataclass(frozen=True)
class Registry:
    providers: dict
    daily_usd: float
    monthly_usd: float
    pacing: dict = field(default_factory=lambda: dict(DEFAULT_PACING))
    owner_off: frozenset = frozenset()                       # ANSWERS I3: providers the owner switched off (services.ai_gateway.channels.<provider> = off, from the Controls tab); never routed to

    def provider(self, pid):
        try:
            return self.providers[pid]
        except KeyError:
            raise RegistryError(f"{pid!r} is not in ai_providers.yaml") from None

    def model_ok(self, pid, model_id):
        m = self.provider(pid).model(model_id)
        return bool(m and m.approved)

    def auto_removed(self, pid, model_id):
        """ANSWERS-19/22: why the daily health run took this model OFF the approved list ('' when it did not). The model stays listed (lane files load, the gateway keeps it on so its daily probe can bring it
        back), but eligibility refuses to ROUTE to it."""
        m = self.provider(pid).model(model_id)
        return str(getattr(m, "auto_removed", "") or "") if m else ""

    def eligibility(self, pid, data_class, *, experimental_ok=False, model=None):
        """(ok, reason): may this provider and model be used for data of this class, by configuration alone."""
        p = self.provider(pid)
        if p.retired:
            return False, f"RETIRED: {p.label} was withdrawn by its provider on {p.retired['date']}; it is never called"
        if pid in self.owner_off:                                                          # ANSWERS I3 (Provider health #48, 29 Dec 2026: groq answered twice right after the Controls tab switched it off)
            return False, f"switched off by the owner (services.ai_gateway.channels.{pid})"
        if not p.enabled:
            return False, "disabled (a person has not approved it)"
        if model is not None and not self.model_ok(pid, model):
            return False, f"model {model!r} is not in the approved-model allowlist"
        if model is not None and self.auto_removed(pid, model):                             # ANSWERS-19/22: owner rule 2026-12-22
            return False, f"model {model!r} was taken off the approved list by the daily health run ({self.auto_removed(pid, model)}); it comes back by itself when it answers again"
        if model is not None and data_class == dc.INTERNAL and not p.model(model).internal:
            return False, f"Internal data is switched off for model {model!r} by the owner (internal: false in ai_providers.yaml)"
        if not p.can_receive(data_class):
            return False, f"not approved for {data_class} data"
        return True, ""


def _only(data, allowed, where):
    extra = sorted(set(data) - set(allowed))
    if extra:
        raise RegistryError(f"{where}: unknown setting(s) {', '.join(extra)} (allowed: {', '.join(allowed)})")


def _num(value, where):
    if isinstance(value, bool) or not isinstance(value, (int, float)) or value < 0:
        raise RegistryError(f"{where} must be a number of 0 or more")
    return value


def _prices(price, where):
    _only(price, ("input", "output"), where)
    for k, v in price.items():
        _num(v, f"{where}.{k}")
    return dict(price)


REMOVED_FILE = "ai_removed_models.json"                                                 # ANSWERS-19/22: the daily health run's removed list, beside ai_providers.yaml


def removed_overlay(path):
    """ANSWERS-19/22: {(provider, model): reason} of every entry of ai_removed_models.json that the health run took OFF the approved list ("unapproved": true). A missing or unreadable file gives {}."""
    import json
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    out = {}
    for e in data if isinstance(data, list) else []:
        if isinstance(e, dict) and e.get("unapproved") is True and e.get("provider") and e.get("model"):
            out[(str(e["provider"]), str(e["model"]))] = f"auto-removed {e.get('date', '?')}: {str(e.get('reason', 'dead'))[:120]}"
    return out


def _mark_auto_removed(providers, removed_file):
    """ANSWERS-19/22: mark (in memory only; nothing is written) every approved model the removed list says the health run took off the approved list."""
    marks = removed_overlay(removed_file)
    if not marks:
        return
    import dataclasses as _dc
    for pid, prov in list(providers.items()):
        if any((pid, m.id) in marks for m in prov.models):
            providers[pid] = _dc.replace(prov, models=tuple(_dc.replace(m, auto_removed=marks[(pid, m.id)]) if (pid, m.id) in marks and m.approved else m for m in prov.models))


def load_registry(path=DEFAULT_PATH, removed_path=None):
    p = Path(path)
    if not p.is_file():
        raise RegistryError(f"{path} is missing. It lists the AI providers, which are on, and what each may receive.")
    try:
        raw = yaml.safe_load(p.read_text(encoding="utf-8")) or {}
    except yaml.YAMLError as exc:
        raise RegistryError(f"{path} could not be read: {exc}") from None
    if not isinstance(raw, dict):
        raise RegistryError(f"{path} must be a list of settings")
    _only(raw, ("version", "budgets", "providers", "pacing"), path)
    if raw.get("version") != 1:
        raise RegistryError(f"{path}: version must be 1")
    budgets = raw.get("budgets") or {}
    _only(budgets, ("daily_usd", "monthly_usd"), f"{path} budgets")
    pacing = dict(DEFAULT_PACING)
    given_pacing = raw.get("pacing") or {}
    if not isinstance(given_pacing, dict):
        raise RegistryError(f"{path} pacing must be a list of settings")
    _only(given_pacing, tuple(DEFAULT_PACING), f"{path} pacing")
    for k, v in given_pacing.items():
        pacing[k] = _num(v, f"{path} pacing.{k}")
    out = {}
    for pid, d in (raw.get("providers") or {}).items():
        where = f"providers.{pid}"
        if not isinstance(d, dict):
            raise RegistryError(f"{where} must be a list of settings")
        _only(d, ("label", "enabled", "experimental", "paid", "ceiling", "owner_override", "approved_classes", "credentials", "gateway_platform",
                  "terms", "limits", "price_per_million", "models", "direct", "retired", "omniroute", "timeout_seconds", "owner_skip"), where)
        owner_skip = d.get("owner_skip") or {}                                                                 # ANSWERS-12: the owner's recorded decision not to use this provider
        if owner_skip:
            _only(owner_skip, ("date", "reason"), f"{where}.owner_skip")
            if not all(str(owner_skip.get(k, "")).strip() for k in ("date", "reason")):
                raise RegistryError(f"{where}.owner_skip needs date and reason: it is a recorded owner decision")
            if d.get("enabled"):
                raise RegistryError(f"{where}: a provider the owner decided to skip cannot be enabled (remove owner_skip first)")
        retired = d.get("retired") or {}
        if retired:
            _only(retired, ("date", "source", "reason"), f"{where}.retired")
            if not all(str(retired.get(k, "")).strip() for k in ("date", "source", "reason")):
                raise RegistryError(f"{where}.retired needs date, source and reason: a retirement is a recorded fact")
            if d.get("enabled") or d.get("direct") or (d.get("credentials") or {}).get("env"):
                raise RegistryError(f"{where}: a retired provider cannot be enabled and keeps no endpoint or credential name (the record stays, the integration is gone)")
        ceiling = d.get("ceiling", dc.PUBLIC)
        try:
            dc.validate(ceiling)
            approved = tuple(dc.validate(c) for c in (d.get("approved_classes") or []))
        except dc.DataClassError as exc:
            raise RegistryError(f"{where}: {exc}") from None
        terms = d.get("terms") or {}
        _only(terms, ("trains_on_data", "retention", "business_use", "status", "date", "note"), f"{where}.terms")
        status = terms.get("status", "unverified")
        if status not in TERMS_STATUS:
            raise RegistryError(f"{where}.terms.status must be one of {', '.join(TERMS_STATUS)}")
        override = d.get("owner_override") or {}
        if override:
            _only(override, ("ceiling", "approved_by", "date", "reason"), f"{where}.owner_override")
            if not all(str(override.get(k, "")).strip() for k in ("ceiling", "approved_by", "date", "reason")):
                raise RegistryError(f"{where}.owner_override needs ceiling, approved_by, date and reason: an override is a recorded decision")
            try:
                dc.validate(override["ceiling"])
            except dc.DataClassError as exc:
                raise RegistryError(f"{where}.owner_override: {exc}") from None
            if status in ("unverified", "declared_only"):
                raise RegistryError(f"{where}: terms that are {status} cannot be overridden: check the provider's terms first")
        eff = override.get("ceiling", ceiling) if override else ceiling
        too_high = [c for c in approved if not dc.within(eff, c)]
        if too_high:
            raise RegistryError(f"{where}: approved_classes {too_high} are above the ceiling ({eff}); raise it only with an owner_override")
        if dc.RESTRICTED in approved and pid != CLAUDE:
            raise RegistryError(f"{where}: Restricted data may be approved for claude only")
        for flag in ("enabled", "experimental", "paid"):
            if flag in d and not isinstance(d[flag], bool):
                raise RegistryError(f"{where}.{flag} must be true or false")
        if d.get("enabled") and status in ("unverified", "declared_only"):
            raise RegistryError(f"{where}: a provider whose terms are {status} cannot be enabled")
        limits = d.get("limits") or {}
        _only(limits, ("requests_per_day", "tokens_per_day", "requests_per_minute", "requests_per_hour", "requests_per_month", "concurrency", "model_requests_per_day", "model_requests_per_minute", "audio_minutes_per_hour", "audio_minutes_per_day"), f"{where}.limits")      # FOLLOW-UP 75: a provider whose free cap is PER MODEL (Groq) and one that caps audio minutes (Groq Whisper) state it here, read by the pool, not hardcoded in lane logic
        for k, v in limits.items():
            _num(v, f"{where}.limits.{k}")
        if "concurrency" in limits and (isinstance(limits["concurrency"], float) or limits["concurrency"] < 1):
            raise RegistryError(f"{where}.limits.concurrency must be a whole number of 1 or more (calls at the same time)")
        price = _prices(d.get("price_per_million") or {}, f"{where}.price_per_million")
        models = []
        for i, m in enumerate(d.get("models") or []):
            if not isinstance(m, dict) or not m.get("id"):
                raise RegistryError(f"{where}.models[{i}] needs an id")
            _only(m, ("id", "approved", "capabilities", "price_per_million", "note", "internal"), f"{where}.models[{i}]")
            for flag in ("approved", "internal"):
                if flag in m and not isinstance(m[flag], bool):
                    raise RegistryError(f"{where}.models[{i}].{flag} must be true or false")
            models.append(Model(id=str(m["id"]), approved=bool(m.get("approved", False)), capabilities=tuple(m.get("capabilities") or ()), internal=bool(m.get("internal", True)),
                                price=_prices(m.get("price_per_million") or {}, f"{where}.models[{i}].price_per_million"), note=str(m.get("note", ""))))
        ids = [m.id for m in models]
        if len(ids) != len(set(ids)):
            raise RegistryError(f"{where}: a model is listed twice")
        direct = d.get("direct") or {}
        if direct:
            _only(direct, ("base_url", "keyless", "kind", "discover_free", "discover_all"), f"{where}.direct")
            if direct.get("kind", "openai") not in ("openai", "horde") or not isinstance(direct.get("keyless", False), bool) or not isinstance(direct.get("discover_free", False), bool) or not isinstance(direct.get("discover_all", False), bool):
                raise RegistryError(f"{where}.direct.kind must be openai or horde and keyless true or false")
            base = str(direct.get("base_url", ""))
            if not any(base == ok or base.startswith(ok + "/") for ok in DIRECT_ENDPOINTS):
                raise RegistryError(f"{where}.direct.base_url must be one of the endpoints this tool knows: {', '.join(DIRECT_ENDPOINTS)}")
            if pid == CLAUDE:
                raise RegistryError(f"{where}: Claude has its own client")
        omni = d.get("omniroute") or {}
        if omni:
            _only(omni, ("provider",), f"{where}.omniroute")
            if not str(omni.get("provider", "")).strip() or direct:
                raise RegistryError(f"{where}.omniroute needs the OmniRoute provider id, and a provider is either direct or held by OmniRoute, not both")
        paid = bool(d.get("paid", False))
        if paid and not (price or all(m.price for m in models if m.approved)):
            raise RegistryError(f"{where}: a paid provider needs price_per_million, for the provider or for every approved model")
        out[pid] = Provider(id=pid, label=str(d.get("label") or pid), enabled=bool(d.get("enabled", False)), experimental=bool(d.get("experimental", False)),
                            paid=paid, ceiling=ceiling, override=override, approved_classes=approved,
                            credential_env=tuple((d.get("credentials") or {}).get("env", [])), gateway_platform=str(d.get("gateway_platform") or pid),
                            terms=terms, limits=limits, price_per_million=price, models=tuple(models), direct=dict(direct), omniroute=dict(omni), retired=dict(retired), timeout_seconds=int(d.get("timeout_seconds") or 0),
                            owner_skip=dict(owner_skip))
    if not out:
        raise RegistryError(f"{path}: providers must name at least one provider")
    _mark_auto_removed(out, Path(removed_path) if removed_path else p.parent / REMOVED_FILE)                    # ANSWERS-19/22: what the health run took off the approved list is not routed (it stays listed, and comes back when it answers)
    return Registry(providers=out, daily_usd=_num(budgets.get("daily_usd", 0), "budgets.daily_usd"), monthly_usd=_num(budgets.get("monthly_usd", 0), "budgets.monthly_usd"), pacing=pacing)
