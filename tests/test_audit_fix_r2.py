"""AUDIT-FIX round 2, group R2 (Content Strategy Tool audit, 2026-12-21): the password backup's real browser path (the AttributeError of 2026-11-24), the stealth identities' add-on safety (C31), the
browser-accounts audit telling a wired lane from a yaml switch (C27, L14), the last uncounted Serper search (C05 round 2), every carousel slide and the TikTok link refresh in the Idea Bank (S03), the AI Gateway
Health failure rate and missing keys (S08), removed models still approved (L02), the three-way counter merge (L08), provider/model in the job report (L10) and the brand review values moved to the brand folders
(L12). Every outside service is faked: nothing here touches the network, a real browser, Drive or a sheet."""
import importlib.util
import json
import random
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from contentintel import browser_accounts as BA  # noqa: E402
from contentintel import collectors as C  # noqa: E402
from contentintel import contract as K  # noqa: E402
from contentintel import ideabank as IB  # noqa: E402
from contentintel import providers as P  # noqa: E402
from contentintel import session_live as SL  # noqa: E402
from contentintel import session_password as SP  # noqa: E402
from contentintel import stealth as ST  # noqa: E402
from contentintel.store import Store  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
FIX = Path(__file__).resolve().parent / "fixtures" / "audit_r2"
NOW = "2026-12-21T12:00:00Z"


# --- the password backup: the login runs through the REAL open_browser (the 2026-11-24 AttributeError) -----------------------------------------------------------

class _Loc:
    def __init__(self, page, sel):
        self.page, self.sel = page, sel

    def count(self):
        return 1 if ("input" in self.sel or "submit" in self.sel) else 0                    # the login boxes and the button exist; no warning, wall or challenge is on the page

    @property
    def first(self):
        return self

    @property
    def last(self):
        return self

    def click(self, **k):
        self.page.log.append(("click", self.sel))

    def fill(self, text, **k):
        self.page.log.append(("fill", self.sel, len(text)))

    def focus(self, **k):
        pass

    def inner_text(self, **k):
        return ""


class _Ctx:
    def __init__(self):
        self.added = []

    def add_cookies(self, c):
        self.added += c

    def new_page(self):
        return _Page(self)

    def cookies(self):
        return [{"name": "sessionid", "value": "FRESH", "domain": ".instagram.com", "path": "/"}]


class _Page:
    def __init__(self, ctx):
        self.context, self.log, self.url = ctx, [], "about:blank"

    def on(self, *a):
        pass

    def set_default_timeout(self, t):
        pass

    def goto(self, url, **k):
        self.url = url
        self.log.append(("goto", url))

    def locator(self, sel):
        return _Loc(self, sel)

    def wait_for_timeout(self, ms):
        pass

    def content(self):
        return "<html></html>"

    def evaluate(self, *a, **k):
        return None


class _Chromium:
    def __init__(self, seen):
        self.seen = seen

    def launch(self, **k):
        seen = self.seen

        class _B:
            def new_context(self, **kw):
                seen["context"] = kw
                return _Ctx()

            def close(self):
                seen["closed"] = True
        return _B()


def _fake_playwright(monkeypatch, tmp_path):
    from contentintel import browser as B
    import contentintel.browser as browser_mod
    seen = {}
    pw = type("PW", (), {"chromium": _Chromium(seen)})()
    monkeypatch.setattr(B._SHARED, "acquire", lambda start: pw)
    monkeypatch.setattr(B._SHARED, "release", lambda: None)
    monkeypatch.setattr(B, "_try_stealth_engines", lambda *a, **k: (None, None, None))      # no stealth engine in the sandbox: the plain path, as on a runner without Camoufox
    monkeypatch.setattr(ST, "resolve_egress_ip", lambda *a, **k: "")
    monkeypatch.setattr(browser_mod.time, "sleep", lambda s: None)
    text = (ROOT / "browser.yaml").read_text(encoding="utf-8").replace("data/_shared/stealth-identities.json", str(tmp_path / "identities.json"))
    cfg = tmp_path / "browser.yaml"
    cfg.write_text(text, encoding="utf-8")
    return str(cfg), seen


def test_the_password_backup_login_runs_through_the_real_open_browser_and_returns_cookies_not_an_attribute_error(tmp_path, monkeypatch):
    cfg, seen = _fake_playwright(monkeypatch, tmp_path)
    monkeypatch.setattr(C, "session_state", lambda br, site_cfg: "ok")                      # the page after the login: logged in
    ledger = SP.AttemptLedger(tmp_path / "session_password.json")
    entry = {"state": "CANNOT CHECK", "cannot_check_streak": 3, "unconfirmed_streak": 0, "proved_on": ""}
    proved = []
    res = SP.attempt("instagram", entry, {"username": "dummy", "password": "pw-not-kept"}, ledger, NOW, login_fn=SP.real_login(cfg, str(tmp_path / "debug")),
                     prove_fn=lambda platform, cookies: proved.append(cookies) or {"state": "ACCEPTED", "why": "markers found"})
    assert res["status"] == "proved", res                                                     # was: stopped, "the login ended at AttributeError" (the context manager itself was used as the browser)
    assert "AttributeError" not in json.dumps(ledger.data) and ledger.attempts("instagram")[-1]["outcome"] == "proved"
    assert proved and json.loads(proved[0])[0]["name"] == "sessionid" and seen.get("closed") is True      # the fresh cookies reached the proof, and the browser was closed
    text = (tmp_path / "session_password.json").read_text(encoding="utf-8")
    assert "pw-not-kept" not in text and "FRESH" not in text and "dummy" not in text


def test_a_challenge_after_the_real_login_steps_still_ends_the_attempt_and_rests_two_days(tmp_path, monkeypatch):
    cfg, _seen = _fake_playwright(monkeypatch, tmp_path)
    monkeypatch.setattr(C, "session_state", lambda br, site_cfg: "challenge")
    ledger = SP.AttemptLedger(tmp_path / "sp.json")
    entry = {"state": "REJECTED", "cannot_check_streak": 0, "unconfirmed_streak": 0, "proved_on": ""}
    res = SP.attempt("tiktok", entry, {"username": "u", "password": "p"}, ledger, NOW, login_fn=SP.real_login(cfg, str(tmp_path / "debug")), prove_fn=lambda *a: pytest.fail("never proved"))
    assert res["status"] == "stopped" and "Challenge" in res["detail"] and ledger.rest_until("tiktok") == "2026-12-23T12:00:00Z"


# --- C31: the stealth identities file: a damaged file is kept and said, the last good copy is used ---------------------------------------------------------------

def _cfg(tmp_path):
    return {**ST.resolve(None), "profiles_root": str(tmp_path / "profiles")}


def test_a_damaged_identities_file_is_read_from_its_last_good_copy_so_the_account_keeps_its_fingerprint(tmp_path, capsys):
    path = str(tmp_path / "identities.json")
    first = ST.resolve_identity("instagram", _cfg(tmp_path), env={}, identities_path=path, rng=random.Random(1))
    assert json.loads(Path(path + ".bak").read_text(encoding="utf-8"))["instagram"]["user_agent"] == first["user_agent"]       # the last good copy is kept beside the file
    Path(path).write_text("{ damaged", encoding="utf-8")
    capsys.readouterr()
    again = ST.resolve_identity("instagram", _cfg(tmp_path), env={}, identities_path=path, rng=random.Random(99))
    out = capsys.readouterr().out
    assert again["user_agent"] == first["user_agent"] and again["viewport"] == first["viewport"] and again["timezone_id"] == first["timezone_id"]
    assert "::warning title=Stealth identities unreadable::" in out and "instagram" in out and ".bak was used" in out
    assert Path(path).read_text(encoding="utf-8") == "{ damaged"                              # nothing was overwritten for an account the copy holds


def test_a_damaged_file_with_no_good_copy_is_kept_as_damaged_and_the_new_identity_is_named_in_a_warning(tmp_path, capsys):
    path = str(tmp_path / "identities.json")
    Path(path).write_text('{"instagram": {"user_agent": "UA-1", "viewport": [1, 2]', encoding="utf-8")      # cut short
    got = ST.resolve_identity("tiktok", _cfg(tmp_path), env={}, identities_path=path, rng=random.Random(3))
    out = capsys.readouterr().out
    assert Path(path + ".damaged").read_text(encoding="utf-8").startswith('{"instagram": {"user_agent": "UA-1"')          # the damaged bytes are kept before the overwrite
    assert "::warning title=Stealth identity re-drawn::tiktok:" in out and "NEW identity" in out and ".damaged" in out
    assert json.loads(Path(path).read_text(encoding="utf-8"))["tiktok"]["user_agent"] == got["user_agent"]
    assert ST._DAMAGED_IDENTITIES.get(path) is None                                            # whole again after the save


def test_a_healthy_file_prints_no_warning_and_the_identity_is_unchanged(tmp_path, capsys):
    path = str(tmp_path / "identities.json")
    a = ST.resolve_identity("instagram", _cfg(tmp_path), env={}, identities_path=path, rng=random.Random(1))
    b = ST.resolve_identity("instagram", _cfg(tmp_path), env={}, identities_path=path, rng=random.Random(2))
    assert a["user_agent"] == b["user_agent"] and "::warning" not in capsys.readouterr().out and not Path(path + ".damaged").exists()


# --- C27 + L14: the browser-accounts audit tells a wired lane from a yaml switch; the decision date comes from the yaml ------------------------------------------------

def test_a_lane_that_is_on_but_has_no_stored_session_reader_is_reported_as_not_wired_not_as_built(capsys, tmp_path):
    # ANSWERS-18 (owner decision 22 Dec 2026): Lightpanda and Obscura now HAVE a stored-session reader (contentintel/logged_in_lanes.py), so all four lanes are wired; the rule itself (a lane with no reader is
    # "ON but not wired yet", never "built") is still proven below with a browser whose reader is taken away
    cfg = BA.load(str(ROOT / "browser_accounts.yaml"))
    ls = {ln.split(":")[0]: ln for ln in BA.lines(cfg)[1:5]}
    assert all("status: built route" in ls[f"browser account {b}"] for b in ("agent-browser", "lightpanda", "obscura", "chrome"))
    assert all("dummy accounts ON" in ln for ln in ls.values())                                # the owner's switches stay ON
    wl = BA.wiring_lines(cfg, root=ROOT)
    assert not any(ln.startswith("::warning title=Browser accounts: lanes not wired") for ln in wl) and wl[-1] == "browser accounts wiring: 4 of 4 logged-in lanes that are ON are wired"
    assert BA.main([str(ROOT / "browser_accounts.yaml")]) == 0
    out = capsys.readouterr().out
    assert "6 of 6 checks pass" in out and "ON but not wired yet" not in out and "browser accounts evidence: obscura:" in out
    saved = dict(BA.SESSION_READERS)
    try:
        BA.SESSION_READERS.pop("obscura")
        ls2 = {ln.split(":")[0]: ln for ln in BA.lines(cfg)[1:5]}
        assert "status: ON but not wired yet (no stored-session reader for obscura)" in ls2["browser account obscura"]
        wl2 = BA.wiring_lines(cfg, root=ROOT)
        assert any(ln.startswith("::warning title=Browser accounts: lanes not wired::obscura") for ln in wl2) and wl2[-1].endswith("3 of 4 logged-in lanes that are ON are wired; ON but not wired yet: obscura")
    finally:
        BA.SESSION_READERS.clear()
        BA.SESSION_READERS.update(saved)
    assert BA.wiring("chrome", root=Path("/nonexistent"))[0] is False                         # a reader that is not in the code is not wired, whatever the yaml says


def test_the_decision_date_is_read_from_the_yaml_not_a_date_written_in_the_code():
    import copy
    cfg = BA.load(str(ROOT / "browser_accounts.yaml"))
    text = (ROOT / "browser_accounts.yaml").read_text(encoding="utf-8")
    later = copy.deepcopy(cfg)
    later["decision"]["date"] = "2027-02-01"
    res = BA.check(later, text)
    assert res[4][0] is True and "owner's decision of 2027-02-01" in res[1][1]
    bad = copy.deepcopy(cfg)
    bad["decision"]["date"] = "soon"
    assert BA.check(bad, text)[4][0] is False


# --- C05 round 2: the sessions discovery fallback (and the social-profile search) charge the shared Serper cap -----------------------------------------------------

class _SerperHttp:
    def __init__(self):
        self.calls = []

    def __call__(self, method, url, *, params=None, json_body=None, headers=None, timeout=30):
        self.calls.append(json_body)
        return 200, {"organic": [{"title": "Brand (@brand) on Instagram", "link": "https://www.instagram.com/brand/", "snippet": "1,000 followers", "position": 1}]}, None


def test_the_sessions_discovery_search_is_charged_to_the_shared_serper_cap(tmp_path):
    http = _SerperHttp()
    store = Store(tmp_path / "data")
    rows = SL.discovery_rows("https://www.instagram.com/brand/", {}, providers=[("serper_dev", P.SerperDev("k", http=http, sleep=lambda s: None))], store=store)
    assert rows and len(http.calls) == 1
    usage = store.load_usage()
    assert usage["lifetime"]["serper_dev"] == 1 and sum(m.get("serper_dev", 0) for m in usage["months"].values()) == 1


def test_with_no_room_under_the_cap_the_discovery_search_is_not_made_and_says_rate_limited(tmp_path):
    http = _SerperHttp()
    store = Store(tmp_path / "data")
    store.save_usage({"lifetime": {"serper_dev": 999999}, "months": {}})
    with pytest.raises(K.Failure) as err:
        SL.discovery_rows("https://www.instagram.com/brand/", {}, providers=[("serper_dev", P.SerperDev("k", http=http, sleep=lambda s: None))], store=store)
    assert err.value.code == K.RATE_LIMITED and "no credits left under the cap" in str(err.value) and http.calls == []


# --- S03: every carousel slide is saved; an expired TikTok picture link is refreshed ------------------------------------------------------------------------------

def test_the_collectors_keep_every_slide_of_a_meta_and_an_instagram_carousel():
    ad = {"adArchiveID": "7", "pageName": "P", "snapshot": {"body": {"text": "t"}, "cards": [{"originalImageUrl": f"https://scontent.example/s{n}.jpg", "title": "x"} for n in (1, 2, 3)]}}
    row = C.NORMALIZERS["meta_ads"](ad)
    assert row["media_url"] == "https://scontent.example/s1.jpg" and row["media_urls"] == [f"https://scontent.example/s{n}.jpg" for n in (1, 2, 3)]
    single = C.NORMALIZERS["meta_ads"]({"adArchiveID": "8", "snapshot": {"images": [{"originalImageUrl": "https://scontent.example/one.jpg"}]}})
    assert "media_urls" not in single and "media_urls" not in C.normalize_meta_ad(ad)          # a single picture keeps exactly its old fields; the pinned primary function itself is unchanged
    ig = C.NORMALIZERS["instagram"]({"code": "ABC", "caption": "c", "displayUrl": "https://cdn.example/1.jpg", "childPosts": [{"displayUrl": "https://cdn.example/1.jpg"}, {"displayUrl": "https://cdn.example/2.jpg"}, {"videoUrl": "https://cdn.example/3.mp4"}]})
    assert ig["media_urls"] == ["https://cdn.example/1.jpg", "https://cdn.example/2.jpg", "https://cdn.example/3.mp4"]
    rows = C.collected_rows([{"at": NOW, "seeds": "s", "items": [row]}])
    assert rows[row["item_id"]]["media_urls"] == row["media_urls"]
    item = IB._new_item("IB-0001", "meta_ads", row["item_id"], rows[row["item_id"]], NOW, None)
    assert item["media_urls"] == row["media_urls"] and "media_urls" not in IB._new_item("IB-0002", "meta_ads", "x", {"media_url": "https://a/b.jpg"}, NOW, None)


def _drive():
    from contentintel.drive import DriveClient
    from fake_drive import EMAIL, ROOT as DRIVE_ROOT, FakeDrive
    return DriveClient(FakeDrive(), DRIVE_ROOT, EMAIL, sleep=lambda s: None)


def _carousel_bank(urls, media=None):
    from test_ideabank import kept_bank
    bank = kept_bank("A")
    item = bank["items"]["IB-0001"]
    item.update({"platform": "instagram", "url": "https://www.instagram.com/p/ABC/", "media_url": media or urls[0], "media_urls": list(urls), "format": "carousel", "assets": [], "asset_note": ""})
    return bank, item


def test_every_slide_of_a_carousel_is_saved_numbered_in_the_same_folder_and_the_label_counts_them():
    from media_fixtures import jpeg_for
    from test_ideabank import Media, getter
    client = _drive()
    urls = [f"https://cdn.example/slide{n}.jpg" for n in (1, 2, 3)]
    bank, item = _carousel_bank(urls)
    get = getter(responses={u: Media(content=jpeg_for(u)) for u in urls})
    saved, lines = IB.save_assets(bank, ["IB-0001"], "Swoveralls", client, get, IB.IdeaBankSettings(), now=NOW)
    names = [a["name"] for a in item["assets"]]
    assert saved == 1 and names[0].startswith("IB-0001-") and names[1:] == ["IB-0001-slide02-image.jpg", "IB-0001-slide03-image.jpg"]
    assert {a["source"] for a in item["assets"][1:]} == {"slide"} and get.calls == urls
    assert item["asset_note"] == "carousel: 3 of 3 slides saved" and IB.preview_label(item) == "carousel: all 3 slides saved"
    assert any("carousel: 2 more slide(s) saved, 3 of 3 in its folder" in ln for ln in lines)
    assert not IB.needs_slides(item)


def test_a_carousel_saved_with_its_first_slide_only_gets_the_others_on_the_next_run_and_an_expired_slide_is_said():
    from media_fixtures import jpeg_for
    from test_ideabank import Media, getter
    client = _drive()
    past = format(1760000000, "x")
    urls = ["https://cdn.example/a1.jpg", "https://cdn.example/a2.jpg", f"https://cdn.example/a3.jpg?oe={past}&x=1"]
    bank, item = _carousel_bank(urls)
    item["assets"] = [{"name": "IB-0001-image.jpg", "drive_id": "d0", "kind": "image", "sha256": "0" * 64, "source": "media", "width": 640, "height": 960, "verified": True}]
    assert IB.needs_slides(item) and not IB.needs_assets(item)
    get = getter(responses={u: Media(content=jpeg_for(u)) for u in urls})
    IB.save_assets(bank, ["IB-0001"], "Swoveralls", client, get, IB.IdeaBankSettings(), now=NOW)
    assert [a["name"] for a in item["assets"]][1:] == ["IB-0001-slide02-image.jpg"] and get.calls == [urls[1]]
    assert item["asset_note"].startswith("carousel: 2 of 3 slides saved (slide 3: the link expired on") and IB.preview_label(item) == "carousel: 2 of 3 slides saved, the other slides were not"
    assert item["slide_tries"] == 1


def test_an_expired_tiktok_picture_link_is_queued_for_a_fresh_thumbnail_at_most_twice():
    from test_ideabank import kept_bank
    bank = kept_bank("A")
    item = bank["items"]["IB-0001"]
    item.update({"platform": "tiktok", "url": "https://www.tiktok.com/@a/video/123", "media_url": "https://p16.tiktokcdn.example/old.jpg", "assets": [], "asset_tries": 3,
                 "asset_note": "the site answered 403 (the link may have expired)"})
    asked = []

    class Resp:
        status_code = 200

        def __init__(self, n):
            self.n = n

        def json(self):
            return {"thumbnail_url": f"https://p16.tiktokcdn.example/fresh{self.n}.jpg"}

    def get(url, params=None, timeout=None, headers=None):
        asked.append(params["url"])
        return Resp(len(asked))
    found, lines = IB.resolve_covers(bank, get, IB.IdeaBankSettings())
    assert found == 1 and item["media_url"].endswith("fresh1.jpg") and (item["asset_tries"], item["asset_note"], item["link_refreshes"]) == (0, "", 1)
    assert "1 TikTok picture link(s) that had expired or been refused were refreshed from TikTok, so their files can be saved" in lines and IB.needs_assets(item)
    item.update({"asset_note": "the site answered 403 (the link may have expired)", "asset_tries": 3})
    IB.resolve_covers(bank, get, IB.IdeaBankSettings())
    item.update({"asset_note": "the site answered 403 (the link may have expired)", "asset_tries": 3})
    IB.resolve_covers(bank, get, IB.IdeaBankSettings())
    assert len(asked) == 2 and item["link_refreshes"] == 2                                     # the same limit as the Meta link refresh: asked at most twice


# --- S08: the AI Gateway Health tab: failure rate, and "no key" for a provider whose key secret is empty -----------------------------------------------------------

def _health_rows(environ):
    from contentintel.ai import registry as AR
    from contentintel.ai import sheetrows as SR
    from contentintel.ai import usage as U
    reg = AR.load_registry(ROOT / "ai_providers.yaml")
    u = U.UsageLedger(Path("/nonexistent/ai_usage.json"))
    g = reg.provider("groq")
    for n in range(8):
        u.record(g, "brief_json", "2026-11-03T12:00:00Z", ok=n < 6)
    return reg, SR.rows(reg, u, {}, "2026-11-03T12:00:00Z", environ=environ)


def test_the_health_tab_shows_the_failure_rate_and_no_key_for_an_empty_secret():
    from contentintel.ai import sheetrows as SR
    reg, rows = _health_rows({"GROQ_API_KEY": "x"})
    assert "failure_rate_this_month" in SR.COLUMNS and SR.COLUMNS.index("failure_rate_this_month") == SR.COLUMNS.index("failures_this_month") + 1
    assert rows["groq"]["failure_rate_this_month"] == "25.0%" and rows["groq"]["status"] == "ready"
    keyed = [pid for pid, p in reg.providers.items() if p.enabled and not p.retired and p.credential_env and pid != "groq" and "GROQ_API_KEY" not in p.credential_env and not (p.direct or {}).get("keyless")]
    assert keyed and all(rows[pid]["status"] in ("no key", "resting") for pid in keyed if pid in rows)
    assert rows[keyed[0]]["status"] == "no key" and "no key: the secret" in rows[keyed[0]]["note"]
    assert SR.failure_rate(0, 0) == "" and SR.failure_rate(3, 1) == "33.3%"


def test_a_run_given_no_ai_secrets_keeps_ready_and_says_the_key_was_not_checked():
    _reg, rows = _health_rows({})
    assert rows["groq"]["status"] == "ready" and "key not checked: this run was given no AI secrets" in rows["groq"]["note"]
    assert not any(r["status"] == "no key" for r in rows.values())


# --- L02: a removed model that is still approved is flagged by the lane clean-up ------------------------------------------------------------------------------------

def test_removed_models_still_approved_in_the_registry_are_flagged_every_run_not_kept_silently(tmp_path):
    from types import SimpleNamespace
    from contentintel.ai import lane_clean as LC
    from contentintel.ai import registry as AR
    reg = AR.load_registry(ROOT / "ai_providers.yaml")
    removed = json.loads((ROOT / "ai_removed_models.json").read_text(encoding="utf-8"))
    lanes = tmp_path / "ai_lanes.yaml"
    lanes.write_text("jobs:\n  a_json:\n    chain:\n      - {provider: groq, model: x}\n", encoding="utf-8")
    rpath = tmp_path / "ai_removed_models.json"
    rpath.write_text(json.dumps(removed), encoding="utf-8")
    res = LC.clean({}, SimpleNamespace(registry=reg), {}, NOW, lanes_path=lanes, dead_path=tmp_path / "dead.json", removed_path=rpath, probe=lambda *a: {})
    # ANSWERS-22 (owner decision 2026-12-22): the three flagged models were taken OFF the approved list in ai_providers.yaml, so Provider health stops flagging them
    assert res["still_approved"] == [] and not any(ln.startswith("  FLAG: ") or "Removed models still approved" in ln for ln in res["lines"]) and res["written"] == []
    # the flag itself still works: a removed model that the owner's file still approves (and that the health run did not take off itself) is flagged every run
    import dataclasses
    nv = reg.providers["nvidia"]
    back = dataclasses.replace(reg, providers={**reg.providers, "nvidia": dataclasses.replace(nv, models=tuple(dataclasses.replace(m, approved=True) if m.id == "google/gemma-4-31b-it" else m for m in nv.models))})
    res2 = LC.clean({}, SimpleNamespace(registry=back), {}, NOW, lanes_path=lanes, dead_path=tmp_path / "dead.json", removed_path=rpath, probe=lambda *a: {})
    assert [f"{e['provider']}/{e['model']}" for e in res2["still_approved"]] == ["nvidia/google/gemma-4-31b-it"] and any(ln.startswith("::warning title=Removed models still approved::1 model(s)") for ln in res2["lines"])


# --- L08: the three-way counter merge ---------------------------------------------------------------------------------------------------------------------------------

def _mjc():
    spec = importlib.util.spec_from_file_location("mjc_r2", ROOT / ".github" / "scripts" / "merge-json-conflict.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _run_main(mod, monkeypatch, tmp_path, name, base, other, mine):
    stages = {1: base, 2: other, 3: mine}
    monkeypatch.setattr(mod, "stage", lambda path, n: stages[n])
    path = tmp_path / "data" / "_shared" / name
    path.parent.mkdir(parents=True, exist_ok=True)
    assert mod.main(str(path)) == 0
    return json.loads(path.read_text(encoding="utf-8"))


def _load(name):
    return json.loads((FIX / name).read_text(encoding="utf-8"))


def test_two_runs_that_both_counted_calls_keep_both_counts_in_the_usage_ledgers(tmp_path, monkeypatch):
    mod = _mjc()
    got = _run_main(mod, monkeypatch, tmp_path, "ai_usage.json", _load("ai_usage_base.json"), _load("ai_usage_other.json"), _load("ai_usage_mine.json"))
    kilo = got["days"]["2026-12-20"]["kilo"]
    assert (kilo["requests"], kilo["failures"], kilo["tokens_in"], kilo["latency_ms"]) == (18, 2, 1800, 9000) and kilo["by_lane"]["brief_json"] == {"requests": 18, "tokens": 2160, "cost_usd": 0.0}
    assert got["days"]["2026-12-20"]["claude"]["cost_usd"] == 0.0125                                      # only this run had it: kept as it is
    groq = got["days"]["2026-12-21"]["groq"]
    assert (groq["requests"], groq["failures"], groq["latency_ms"]) == (5, 1, 1500)                         # a day both runs added: both runs' calls
    assert _run_main(mod, monkeypatch, tmp_path, "claude_usage.json", {"2026-12": 300}, {"2026-12": 304}, {"2026-12": 302}) == {"2026-12": 306}
    assert _run_main(mod, monkeypatch, tmp_path, "claude_usage.json", {"2026-12": 300}, {"2026-12": 301}, {"2026-12": 301}) == {"2026-12": 302}   # the same figure in both runs is still two increments


def test_a_snapshot_a_value_that_went_down_and_other_files_keep_the_old_rule(tmp_path, monkeypatch):
    mod = _mjc()
    got = _run_main(mod, monkeypatch, tmp_path, "research_usage.json", _load("research_usage_base.json"), _load("research_usage_other.json"), _load("research_usage_mine.json"))
    assert got["lifetime"] == {"serper_dev": 303, "apify_items": 4150} and got["months"]["2026-12"] == {"serper_dev": 243, "claude_calls": 10}
    assert got["apify_billed_last"]["items"] == 4050 and got["apify_billed_last"]["at"] == "2026-12-21"     # a reading, not a count: this run's value, as before
    assert _run_main(mod, monkeypatch, tmp_path, "ai_usage.json", {"n": 10}, {"n": 0}, {"n": 12}) == {"n": 12}          # a reset is not a counter
    assert _run_main(mod, monkeypatch, tmp_path, "collector_health.json", {"n": 1}, {"n": 2}, {"n": 3}) == {"n": 3}      # not a counter file: this run's value, as before
    assert _run_main(mod, monkeypatch, tmp_path, "ai_usage.json", None, {"n": 2}, {"n": 3}) == {"n": 3}                 # no common ancestor: an increment cannot be told from a total


# --- L10: the job report names provider/model --------------------------------------------------------------------------------------------------------------------------

def test_the_job_report_order_shows_provider_and_model_so_two_models_of_one_provider_do_not_read_as_a_duplicate(tmp_path):
    from contentintel.ai import job_report as JR
    (tmp_path / "ai_usage.json").write_text(json.dumps({"days": {"2026-12-21": {"kilo": {"failures": 0, "by_lane": {"voice_json": {"requests": 6}}}, "cloudflare": {"failures": 0, "by_lane": {"voice_json": {"requests": 4}}}}}}))
    (tmp_path / "ai_rankings.json").write_text(json.dumps({"jobs": {"voice_json": {"generated_at": "2026-12-20T00:00:00Z", "ranking": [
        {"provider": "kilo", "model": "kilo-auto/free"}, {"provider": "cloudflare", "model": "@cf/meta/llama"}, {"provider": "kilo", "model": "nvidia/nemotron:free"}]}}}))
    line = JR.job_lines(tmp_path, NOW)[0]
    assert "(kilo/kilo-auto/free > cloudflare/@cf/meta/llama > kilo/nvidia/nemotron:free)" in line and "kilo > cloudflare > kilo" not in line
    assert JR.route_name({"provider": "groq"}) == "groq"


# --- L12: the brand review values live in the brand folders ---------------------------------------------------------------------------------------------------------

def test_the_brand_review_values_are_read_from_the_brand_folders_with_the_same_values_and_no_brand_is_named_in_the_code(tmp_path):
    from contentintel import review_sniff as RS
    from contentintel import reviews as RV
    assert RV.counter_corrections() == {"duderobe": {"was": {"widget_labels_stripped": 345}, "now": {"widget_labels_stripped": 0, "whitespace_only_changed": 345}},
                                        "swoveralls": {"was": {"widget_labels_stripped": 212}, "now": {"widget_labels_stripped": 188, "whitespace_only_changed": 24}},
                                        "defi_snacks": {"was": {"widget_labels_stripped": 4}, "now": {"widget_labels_stripped": 0, "whitespace_only_changed": 4}}}
    assert RS.REVIEW_BOXES == ("#defi-reviews", "[id*='review' i]", "[class*='reviews' i]", "[data-reviews]", "[itemtype*='Review' i]")
    code = (ROOT / "contentintel" / "review_sniff.py").read_text(encoding="utf-8") + (ROOT / "contentintel" / "reviews.py").read_text(encoding="utf-8")
    assert "#defi-reviews" not in code and '"duderobe": {' not in code and '"swoveralls": {' not in code
    other = tmp_path / "brands" / "newbrand"
    other.mkdir(parents=True)
    (other / "reviews.yaml").write_text("review_boxes: ['#new-reviews']\ncounter_correction: {was: {widget_labels_stripped: 9}, now: {widget_labels_stripped: 1, whitespace_only_changed: 8}}\n", encoding="utf-8")
    assert RS.brand_review_boxes(tmp_path / "brands") == ["#new-reviews"] and RV.counter_corrections(tmp_path / "brands")["newbrand"]["now"]["whitespace_only_changed"] == 8

