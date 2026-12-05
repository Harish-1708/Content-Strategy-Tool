"""Follow-up 16 (v15): what an MPT draft is made from (draft_media.py) and the storyboard gate before drafting."""
from contentintel import draft_media as DM
from contentintel import mpt as M


class Store:
    def __init__(self, **extras):
        self.extras = extras

    def read_extra(self, slug, name):
        return self.extras.get(name)


def test_the_spoken_script_is_the_values_of_the_card_never_its_labels():
    c = {"script": "Headline: Men's robes that last. Subline: Soft cotton. Offer: 30% off any amount Badge: As seen on TV CTA: Shop now"}
    out = DM.clean_script(c)
    for label in ("Headline", "Subline", "Offer", "Badge", "CTA"):
        assert label.lower() not in out.lower()
    assert "Men's robes that last" in out and "Shop now" in out and "As seen on TV" in out
    assert DM.clean_script({"script": "Just a plain spoken line."}) == "Just a plain spoken line."          # no labels: kept as it is


def test_curly_quotes_become_plain_so_the_apostrophe_is_not_split():
    assert DM.plain("men\u2019s \u201Crobe\u201D") == 'men\'s "robe"'


def test_seo_terms_are_read_each_call_with_their_age():
    run = {"at": "2026-11-20T00:00:00Z", "proposals": {"keyword_research": {"text": "Target keywords: Men's Robe, cotton robe, men's robe"}}}
    store = Store(stage_seo_lens={"runs": [run]})
    terms, stamp = DM.seo_terms(store, "b", "2026-12-05T00:00:00Z")
    assert terms == ["men's robe", "cotton robe"] and stamp["age_days"] == 15
    run["proposals"]["keyword_research"]["text"] = "Target keywords: linen shirt"
    assert DM.seo_terms(store, "b", "2026-12-05T00:00:00Z")[0] == ["linen shirt"]                          # nothing cached
    none_terms, none_stamp = DM.seo_terms(Store(), "b", "2026-12-05T00:00:00Z")
    assert none_terms == [] and none_stamp["made_at"] == ""


def test_freshness_note_flags_stale_and_missing_keywords():
    assert "STALE" in DM.freshness_note({"made_at": "2026-11-01T00:00:00Z", "age_days": 30}, 14)
    assert "fresh" in DM.freshness_note({"made_at": "2026-12-01T00:00:00Z", "age_days": 4}, 14)
    assert "no SEO keywords" in DM.freshness_note({"made_at": "", "age_days": None}, 14)


def test_terms_are_phrases_that_follow_the_product_and_seo_overlap():
    t = DM.terms_for({"product": "linen-lounge-shirt", "visual_direction": "man relaxing on a sofa"}, seo=["linen shirt"])
    phrases = [p.strip() for p in t.split(",")] if isinstance(t, str) else list(t)
    assert any(len(p.split()) >= 2 for p in phrases) and any("linen" in p for p in phrases)


def test_a_blocked_concept_is_named_with_the_gate_reason_and_other_briefs_are_ignored():
    sb = {"brief": "BR-0005", "blocked": [2], "boards": [{"concept_no": 2, "findings": [{"severity": "error", "message": "claim not verified"}]}]}
    assert DM.blocked_concepts(Store(storyboard=sb), "b", "BR-0005") == {2: "claim not verified"}
    assert DM.blocked_concepts(Store(storyboard=sb), "b", "BR-0009") == {}
    assert DM.blocked_concepts(Store(), "b", "BR-0005") == {}


def test_jobs_from_brief_does_not_render_a_blocked_concept_and_says_so():
    brief = {"concepts": [{"name": "a", "script": "Headline: One"}, {"name": "b", "script": "Headline: Two"}, {"name": "c", "script": "Headline: Three"}]}
    cfg = M.load_config("mpt.yaml") if hasattr(M, "load_config") else None
    skipped = []
    jobs = M.jobs_from_brief(brief, cfg, blocked={2: "claim not verified"}, skipped=skipped)
    assert [label for label, _ in jobs] == ["concept 1", "concept 3"] and skipped == [("concept 2", "claim not verified")]


def test_brand_pictures_become_local_materials_and_filler_is_marked():
    mats = DM.materials_for([("/t/a.jpg", "brand-own")], [("/t/f.jpg", "pollinations")])
    assert [m["url"] for m in mats] == ["/t/a.jpg", "/t/f.jpg"] and all(m["provider"] == "local" for m in mats)
    url = DM.ai_filler_url("cozy room")
    assert "nologo=true" in url and "1080" in url


class FakeDrive:
    def __init__(self, fail_verify=False):
        self.up, self.fail_verify = [], fail_verify

    def brand_folder(self, name):
        return "root"

    def ensure_folder(self, parent, name):
        return f"{parent}/{name}"

    def list_files(self, folder):
        return {}

    def upload(self, folder, name, data, mime):
        self.up.append((folder, name))
        return "FID" + str(len(self.up))

    def verify(self, fid, data):
        if self.fail_verify:
            from contentintel import drive as D
            raise D.DriveError("size differs")


def test_finished_drafts_are_copied_to_the_brands_drafts_folder_and_verified():
    d = FakeDrive()
    links, errors = DM.keep_in_drive(d, "Brand", [{"label": "concept 1", "path": "/x/v1.mp4", "passed": True}, {"label": "concept 3", "path": "/x/v3.mp4", "passed": False}], lambda p: b"bytes", "2026-12-05T00:00:00Z")
    assert d.up == [("root/Drafts", "2026-12-05 v1.mp4")] and links == {"concept 1": "https://drive.google.com/file/d/FID1/view"} and errors == {}


def test_a_failed_verification_is_reported_not_linked():
    links, errors = DM.keep_in_drive(FakeDrive(fail_verify=True), "Brand", [{"label": "concept 1", "path": "/x/v1.mp4"}], lambda p: b"b", "2026-12-05T00:00:00Z")
    assert links == {} and "size differs" in errors["concept 1"]
