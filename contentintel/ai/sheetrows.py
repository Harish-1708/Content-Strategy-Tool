"""The AI Gateway Health tab: one row per provider that is switched on or has been used, showing free quota used, failures, last success, any rest period,
and (for Claude) spending against the caps. It is the same on every brand's sheet, like Collector Health."""
import os

TAB = "AI Gateway Health"
# AUDIT-FIX S08: failure_rate_this_month (failures / requests this month, a percent) stands beside the two counts it is made of.
COLUMNS = ["provider", "label", "status", "cost", "data_classes", "approved_models", "requests_today", "daily_limit", "left_today", "requests_this_month", "failures_this_month",
           "failure_rate_this_month", "tokens_today", "spend_this_month_usd", "last_success", "last_error", "resting_until", "terms", "note"]


def _month(usage, pid, now):
    req = fail = 0
    spend = 0.0
    for day, providers in usage.data["days"].items():
        if day[:7] == now[:7] and pid in providers:
            b = providers[pid]
            req, fail, spend = req + b["requests"], fail + b["failures"], spend + b["cost_usd"]
    return req, fail, round(spend, 4)


def failure_rate(requests, failures):
    """AUDIT-FIX S08: failures_this_month / requests_this_month as a percent with one decimal ("12.5%"), or "" when nothing was asked this month."""
    return f"{100.0 * failures / requests:.1f}%" if requests else ""


def key_missing(provider, environ):
    """AUDIT-FIX S08: True when the provider needs a key (credentials.env in ai_providers.yaml) and this run's environment holds none it can use: every name for a gateway provider (as gateway._credential
    reads them), any one of them for a direct provider (as the client set-up reads them), never for a keyless one. Only read, never changes routing."""
    names = tuple(provider.credential_env or ())
    if not names or (provider.direct or {}).get("keyless") or getattr(provider, "owner_skip", None):          # ANSWERS-12: a provider the owner decided to skip (Cerebras: paid) is never "no key"
        return False
    have = [bool(str(environ.get(n, "") or "").strip()) for n in names]
    return not (any(have) if provider.direct else all(have))


def owner_skip_status(provider):
    """ANSWERS-12: 'skipped by owner (paid)' for a paid provider the owner decided not to use (Cerebras), else 'skipped by owner'."""
    why = str((getattr(provider, "owner_skip", None) or {}).get("reason", "")).lower()
    return "skipped by owner (paid)" if "paid" in why else "skipped by owner"


def secret_lines(registry, environ=None):
    """ANSWERS-12: the Provider health summary's secrets block, NAMES only (never a value): every EMPTY key secret of an enabled provider by its exact name, and every provider the owner decided to skip, said as
    'skipped by owner (paid)' (never 'no key' or broken). A run given no AI secret at all cannot tell an empty secret from one it was not passed, and says so instead."""
    environ = os.environ if environ is None else environ
    given = any(str(environ.get(n, "") or "").strip() for p in registry.providers.values() for n in (p.credential_env or ()))
    out = []
    skipped = [p for p in registry.providers.values() if getattr(p, "owner_skip", None)]
    for p in sorted(skipped, key=lambda p: p.id):
        out.append(f"provider secrets: {' / '.join(p.credential_env) or p.id}: {owner_skip_status(p)} on {p.owner_skip.get('date', '?')} ({p.owner_skip.get('reason', '')[:120]}); not a missing key and not broken")
    if not given:
        out.append("provider secrets: not checked: this run was given no AI provider secret")
        return out
    empty = []
    for p in sorted(registry.providers.values(), key=lambda p: p.id):
        if p.enabled and not p.retired and p.id != "claude" and key_missing(p, environ):
            empty += [f"{n} ({p.id})" for n in p.credential_env if not str(environ.get(n, "") or "").strip()]
    out.append("provider secrets EMPTY in this run (names only; the provider is skipped until its secret is added): " + ", ".join(empty) if empty
               else "provider secrets: every enabled provider's key secret is set in this run")
    return out


def succeeded_lately(last_success, now, days=31):
    """H7 check of the review fix: True when the health ledger's last success (UTC, ISO) is within `days` days before now. A rolling window, so a key that answered on 28 Dec still counts on 2 Jan, and one
    that last answered in August does not. An unreadable time is not a success."""
    from datetime import datetime, timedelta
    try:
        ok = datetime.fromisoformat(str(last_success).replace("Z", "+00:00"))
        at = datetime.fromisoformat(str(now).replace("Z", "+00:00"))
    except (TypeError, ValueError):
        return False
    return at - timedelta(days=days) <= ok <= at + timedelta(minutes=5)


def rows(registry, usage, health_state, now, environ=None):
    """{provider id: row}. Order: Claude first, then the rest by name."""
    state = (health_state or {}).get("routes", {})
    out = {}
    environ = os.environ if environ is None else environ
    # AUDIT-FIX S08: a provider whose key secret is empty is shown as "no key", not "ready". That can only be judged in a run that was given the AI secrets (at least one provider's key is set): a run
    # given none of them (the Sheets-only workflow) cannot tell a missing secret from one it was not passed, so the status is left as it was and the note says the key was not checked.
    keys_given = any(str(environ.get(n, "") or "").strip() for p in registry.providers.values() for n in (p.credential_env or ()))
    for pid, p in sorted(registry.providers.items(), key=lambda kv: (kv[0] != "claude", kv[0])):
        req_m, fail_m, spend_m = _month(usage, pid, now)
        skip = getattr(p, "owner_skip", None) or {}
        if not p.enabled and not req_m and not skip:                                          # ANSWERS-12: an owner-skipped provider keeps its row, so it reads "skipped by owner", not missing or broken
            continue
        today = usage.day(pid, now)
        entry = state.get(f"ai:{pid}|gateway") or state.get(f"{pid}|api") or {}
        pause = entry.get("pause") or {}
        resting = pause.get("until") if pause.get("until", "") > now else ""
        daily = p.limits.get("requests_per_day")
        note = []
        if p.retired:
            note.append(f"RETIRED: {p.label} was withdrawn by its provider on {p.retired['date']}; it is never called (history only)")
        elif pid == "claude":
            note.append(f"spent ${usage.spend(now):.2f} of ${registry.daily_usd:.2f} today and ${usage.spend(now, month=True):.2f} of ${registry.monthly_usd:.2f} this month; a call is refused before it is made if it would cross a cap")
        elif p.paid:
            note.append("paid provider: spending counts against the caps")
        else:
            note.append("free plan: when the quota runs out this provider stops until it renews; nothing is bought or upgraded")
            if p.limits.get("model_requests_per_day") is not None:
                note.append(f"free cap is PER MODEL: {p.limits['model_requests_per_day']:g} requests a day and {p.limits.get('model_requests_per_minute', 0):g} a minute for each model" + (f"; Whisper audio {p.limits['audio_minutes_per_hour']:g} minutes an hour and {p.limits['audio_minutes_per_day']:g} a day" if p.limits.get("audio_minutes_per_day") is not None else "") + " (read by the pool from ai_providers.yaml)")
            elif daily is None:
                note.append("free quota not known: no request ceiling is set here, and the provider stops by itself when it runs out")
        if p.direct:
            note.append("called directly, not through the gateway")
        if resting:
            note.append("resting: " + str(pause.get("message", ""))[:120])
        no_key = bool(p.enabled and not p.retired and keys_given and key_missing(p, environ))
        worked = req_m > fail_m or succeeded_lately(entry.get("last_success"), now)          # REVIEW H7: not a success EVER (a key removed long ago would read "key set"); H7 check: not this calendar month either (Claude's first December call was on 10 Dec, so 1 to 9 Dec would read "no key" again)
        if no_key and worked:                                                                # ANSWERS H7 (the AI Gateway Health tab read Claude "no key" on 25 to 28 Dec, though Claude answered calls those days): the run that wrote the tab
            no_key = False                                                                   # was not given this key, but calls this month succeeded with it, so it is set; said as such, never "no key"
            note.append("key set: calls with it succeeded in the last 31 days; this run (the one writing the sheet) was not given that secret, so it was not re-checked here")
        if no_key:
            note.append("no key: the secret " + " / ".join(p.credential_env) + " is empty in this run, so the router cannot call it until it is added")
        elif p.enabled and not p.retired and not keys_given and p.credential_env and not (p.direct or {}).get("keyless"):
            note.append("key not checked: this run was given no AI secrets")
        out[pid] = {"provider": pid, "label": p.label, "status": "retired" if p.retired else ("resting" if resting else ("ready" if p.enabled else "off")), "cost": "paid, capped" if p.paid else "free",
                    "data_classes": ", ".join(p.approved_classes) or "none", "approved_models": sum(1 for m in p.models if m.approved), "requests_today": today["requests"],
                    "daily_limit": daily, "left_today": (max(0, daily - today["requests"]) if daily is not None else None), "requests_this_month": req_m, "failures_this_month": fail_m,
                    "failure_rate_this_month": failure_rate(req_m, fail_m), "tokens_today": today["tokens_in"] + today["tokens_out"], "spend_this_month_usd": spend_m, "last_success": entry.get("last_success") or "",
                    "last_error": ((entry.get("last_error") or {}).get("code", "") + (" at " + (entry.get("last_error") or {}).get("at", "")[:16] if entry.get("last_error") else "")).strip(),
                    "resting_until": resting, "terms": p.terms.get("status", ""), "note": "; ".join(note)}
        if no_key and out[pid]["status"] == "ready":                                          # AUDIT-FIX S08: switched on, but its key secret is empty: it cannot be called, so it is not "ready"
            out[pid]["status"] = "no key"
        if out[pid]["status"] == "ready" and not out[pid]["approved_models"] and req_m <= fail_m and not p.direct:          # ANSWERS H7 (NVIDIA and xKiro read "ready" with 0 approved models); H7 check (28 Dec sheet: both show 3 calls this month, all failed): no ANSWERED call, not no call
            out[pid]["status"] = "no model"
            out[pid]["note"] += "; no model of this provider is approved in ai_providers.yaml and none answered a call this month, so nothing of it is in use"
        if skip:                                                                              # ANSWERS-12: the owner's decision, said as such (never "no key", "off" or broken)
            out[pid]["status"] = owner_skip_status(p)
            out[pid]["note"] = f"skipped by owner on {skip.get('date', '?')}: {skip.get('reason', '')}; its key ({' / '.join(p.credential_env) or 'none'}) is deliberately not set and is not asked for"
    return out


def tab(registry, usage, health_state, now, environ=None):
    """The tab appears once the AI layer has actually been used (a call recorded, or a provider's health seen), like Collector Health: no activity, no tab."""
    ever_used = bool(usage.data["days"]) or any(k.startswith("ai:") for k in (health_state or {}).get("routes", {}))
    if not ever_used:
        return None
    data = rows(registry, usage, health_state, now, environ)
    return {"title": TAB, "columns": COLUMNS, "rows_by_key": data, "key_col": "provider", "starter_manual": []} if data else None
