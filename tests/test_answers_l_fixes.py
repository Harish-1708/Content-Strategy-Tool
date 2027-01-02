"""ANSWERS L (1 Jan 2027), part lc: (1) the brief claims check no longer reads the ask's occasion ("New Year") as a product fact, (2) the Sessions check never keeps a readable picture or the HTML
of a logged-in page in the public debug artifact, (3) the picture-model probe score, checked against the real shape of an answer. Made-up store, brief and names only."""
import copy
import json
import sys
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from contentintel import brief as BR                                                                 # noqa: E402
from contentintel import debug_scrub as DS                                                           # noqa: E402

FIX = json.loads((ROOT / "tests" / "fixtures" / "answers_l" / "new_year_brief.json").read_text(encoding="utf-8"))
ASK, PRODUCTS = FIX["ask"], FIX["products"]
KEY = FIX["brief"]["key_message"]


class _Reg:
    """A ledger whose gate BLOCKS the sentences it is given (as BR-0014's key message was matched to an uncleared claim)."""

    def __init__(self, blocked):
        self.blocked = list(blocked)

    def gate(self, text):
        return {"findings": [{"result": "BLOCKED", "sentence": s, "claim": "cl-9", "why": "the ledger says conflicted"} for s in self.blocked if s in text]}


def _brief():
    return copy.deepcopy(FIX["brief"])


# ---- L1: the occasion the ask names is not a catalogue fact ----------------------------------------------------------------------------------------------------------------

def test_l1_the_new_year_key_message_is_judged_on_its_real_facts_and_kept():
    ok, why, missing = BR.catalogue_check(KEY, PRODUCTS, ["Brandx"], ask=ASK)
    assert ok and missing == [] and "95%" in why and "New" not in why and "Year" not in why
    assert BR.catalogue_check(KEY, PRODUCTS, ["Brandx"])[0] is True                                  # without the ask too: "New Year" is an occasion name, never a product fact


def test_l1_months_days_and_a_clause_opener_after_a_colon_are_not_facts_but_a_colour_still_is():
    assert BR._fact_words("Shop Brandx for yourself: This one is Navy on a Monday in January.", ["Brandx"]) == ["Navy"]
    assert BR._fact_words("Colours: Purple and Navy.", ["Brandx"]) == ["Purple", "Navy"]            # a colour after a colon is still checked
    ok, why, missing = BR.catalogue_check("This New Year, try Brandx in Purple: 95% cotton.", PRODUCTS, ["Brandx"], ask=ASK)
    assert not ok and missing == ["Purple"]                                                          # a real missing fact still fails, and only it is named
    assert BR._fact_words("Santa loves Brandx in Navy.", ["Brandx"], ask="A Christmas gift push") == ["Navy"]          # the ask's occasion's own words are not facts either


def test_l1_the_whole_brief_keeps_its_title_concepts_hooks_and_scripts():
    brief = _brief()
    notes = BR.hold_unverified_claims(brief, _Reg([KEY]), True, products=PRODUCTS, brand_words=["Brandx"], ask=ASK)
    assert brief["key_message"] == KEY and brief["title"] == FIX["brief"]["title"]
    assert [c["name"] for c in brief["concepts"]] == ["New Year Reset", "Fresh Start"]
    assert brief["concepts"][0]["hook"] == "New Year, new one-piece." and brief["concepts"][1]["alt_hook"] == "New Year, softer mornings."
    assert brief["concepts"][0]["script"] == FIX["brief"]["concepts"][0]["script"] and brief["dos"] == FIX["brief"]["dos"]
    assert not brief.get("held_claims") and not any("same unproven fact" in n for n in notes)
    assert any("kept" in n for n in notes) and brief["claims_checked"][0]["sentence"] == KEY


def test_l1_an_unproven_real_fact_drops_only_its_sentences_never_every_new():
    bad = "This New Year, try Brandx for yourself: a one-piece made from 97% cotton."
    brief = _brief()
    brief["key_message"] = bad
    brief["concepts"][0]["script"] = "New year, same couch. It is 97% cotton. I finally tried Brandx."
    notes = BR.hold_unverified_claims(brief, _Reg([bad]), True, products=PRODUCTS, brand_words=["Brandx"], ask=ASK)
    assert bad not in brief["key_message"]                                                           # dropped: the store does not show 97%
    assert brief["title"] == FIX["brief"]["title"] and brief["concepts"][0]["name"] == "New Year Reset"
    assert brief["concepts"][0]["hook"] == "New Year, new one-piece." and brief["concepts"][1]["hook"] == "My New Year comfort pick."
    assert brief["concepts"][0]["script"] == "New year, same couch. I finally tried Brandx."            # J2 kept: the same unproven fact (97% cotton) goes, the "New year" sentence stays
    assert [h["where"] for h in brief["held_claims"]] == ["key_message", "concept New Year Reset script"] and brief["dos"] == FIX["brief"]["dos"]
    assert not any("same unproven fact" in n and "New" in n.split("(")[-1] for n in notes)


def test_l1_the_same_fact_sweep_never_keys_on_a_common_short_word_or_a_calendar_word():
    labels = [label for label, _pat in BR._fact_patterns("New Brandx in Purple for March.", ["New", "March", "Christmas", "Purple"])]
    assert labels == ["Purple"]
    brief = {"key_message": "Brandx now come in Purple.", "concepts": [{"name": "c", "script": "I love the Purple one. It is soft.", "hook": "New Year, new colour."}]}
    BR.hold_unverified_claims(brief, _Reg(["Brandx now come in Purple."]), True, products=PRODUCTS, brand_words=["Brandx"], ask=ASK)
    assert brief["concepts"][0]["script"] == "It is soft." and brief["concepts"][0]["hook"] == "New Year, new colour."          # J2 kept: the real unproven fact is still chased


def test_l1_an_emptied_title_keeps_the_asks_words_and_the_file_name_never_carries_the_placeholder():
    title = "Brandx are made from 97% cotton."
    brief = {"title": title, "key_message": KEY, "concepts": []}
    BR.hold_unverified_claims(brief, _Reg([title]), True, products=PRODUCTS, brand_words=["Brandx"], ask=ASK)
    assert brief["title"] == ASK and "[claim held" not in brief["title"]
    brief2 = {"title": title, "concepts": []}
    BR.hold_unverified_claims(brief2, _Reg([title]), True, products=PRODUCTS, brand_words=["Brandx"])
    assert brief2["title"] == BR.HELD_PLACEHOLDER                                                    # no ask known: as before
    assert BR.file_title(BR.HELD_PLACEHOLDER, ASK) == ASK and BR.file_title("", "") == "brief" and BR.file_title("My title", ASK) == "My title"
    src = (ROOT / "contentintel" / "brief.py").read_text(encoding="utf-8")
    line = next(ln for ln in src.splitlines() if "drive.upload(folder" in ln and ".docx" in ln)
    assert "file_title(record['title'], record['ask'])" in line


def test_l1_an_ask_that_names_a_held_claim_never_becomes_the_title():
    title = "Brandx are made from 97% cotton."
    brief = {"title": title, "concepts": []}
    BR.hold_unverified_claims(brief, _Reg([title, "Push the 97% cotton claim"]), True, products=PRODUCTS, brand_words=["Brandx"], ask="Push the 97% cotton claim")
    assert brief["title"] == BR.HELD_PLACEHOLDER


# ---- L2: a logged-in page's debug files -------------------------------------------------------------------------------------------------------------------------------------

def _text_picture(path, w=320, h=160):
    """A made-up picture with fine black-on-white stripes standing in for small text."""
    from PIL import Image, ImageDraw
    im = Image.new("RGB", (w, h), "white")
    d = ImageDraw.Draw(im)
    for x in range(0, w, 3):
        d.line([(x, 20), (x, 34)], fill="black")
    d.text((10, 60), "Made Up Person", fill="black")
    im.save(path, "PNG")
    return path


def _readable(path, block=DS.LOGGED_IN_PIXEL_BLOCK):
    """True when some block of the picture is not one flat colour (so detail, such as text, could be read)."""
    from PIL import Image
    with Image.open(path) as im:
        rgb = im.convert("RGB")
        w, h = rgb.size
        for y in range(0, h - h % block, block):
            for x in range(0, w - w % block, block):
                colours = rgb.crop((x, y, x + block, y + block)).getcolors(block * block)
                if colours is None or len(colours) > 1:
                    return True
    return False


def test_l2_the_whole_picture_is_pixelated_and_a_broken_picture_is_not_kept(tmp_path):
    pic = _text_picture(tmp_path / "a.png")
    assert _readable(pic)
    ok, said = DS.pixelate_whole_picture(pic)
    from PIL import Image
    assert ok and "pixelated" in said and Image.open(pic).size == (320, 160) and not _readable(pic)
    bad = tmp_path / "b.png"
    bad.write_bytes(b"not a picture")
    ok, said = DS.pixelate_whole_picture(bad)
    assert not ok and not bad.exists() and "not saved" in said


class _Page:
    def __init__(self, html):
        self._html = html

    def screenshot(self, path, full_page=False):
        _text_picture(path)

    def content(self):
        return self._html

    def evaluate(self, *a):
        return 0


def _browser(tmp_path, html):
    from contentintel import browser as B
    b = B.PlaywrightBrowser.__new__(B.PlaywrightBrowser)
    b.page, b.debug_dir = _Page(html), tmp_path / "dbg"
    return b


def test_l2_the_browser_keeps_no_html_and_no_readable_picture_of_a_logged_in_page(tmp_path):
    b = _browser(tmp_path, "<html><a href='/made.up.friend/'>made.up.friend</a> Made Up Town</html>")
    pic = b.screenshot("sessions-check-instagram-accepted", logged_in=True, signs=["a[href='/direct/inbox/']"])
    d = tmp_path / "dbg"
    assert pic.endswith("sessions-check-instagram-accepted.png") and not (d / "sessions-check-instagram-accepted.html").exists()
    note = (d / "sessions-check-instagram-accepted.page-left-out.txt").read_text(encoding="utf-8")
    assert "left out of the debug file on purpose" in note and "a[href='/direct/inbox/']" in note and "made.up.friend" not in note
    assert not _readable(d / "sessions-check-instagram-accepted.png")
    assert json.loads((d / "sessions-check-instagram-accepted.mask.json").read_text())["whole_picture"] == "pixelated"
    b.screenshot("sessions-check-instagram-rejected")                                               # a login wall: saved as before
    assert (d / "sessions-check-instagram-rejected.html").exists() and _readable(d / "sessions-check-instagram-rejected.png")


class _ProofBrowser:
    """A made-up browser with only the old screenshot(name) shape: it writes a readable picture and the HTML, as a browser without the switch would."""

    def __init__(self, d, logged_in):
        self.debug_dir, self.url, self.logged_in = d, "https://www.instagram.com/", logged_in
        self.page = SimpleNamespace(title=lambda: "Instagram")

    def exists(self, sels):
        return self.logged_in and sels == ["svg[aria-label='Home']"]

    def screenshot(self, name):
        self.debug_dir.mkdir(parents=True, exist_ok=True)
        _text_picture(self.debug_dir / f"{name}.png")
        (self.debug_dir / f"{name}.html").write_text("<html>made.up.friend</html>", encoding="utf-8")
        return str(self.debug_dir / f"{name}.png")


def test_l2_the_sessions_proof_makes_an_accepted_page_private_and_keeps_a_rejected_one_as_before(tmp_path):
    from contentintel import session_live as SL
    site = {"logged_in_any": ["svg[aria-label='Home']"], "login_wall_any": ["input[name='username']"]}
    d = tmp_path / "proof"
    ev = SL._proof_look("instagram", _ProofBrowser(d, True), site, {}, "accepted")
    assert not (d / "sessions-check-instagram-accepted.html").exists() and (d / "sessions-check-instagram-accepted.page-left-out.txt").exists()
    assert not _readable(d / "sessions-check-instagram-accepted.png") and "pixelated" in ev["look"]["picture"]
    SL._proof_look("instagram", _ProofBrowser(d, False), site, {}, "rejected")
    assert (d / "sessions-check-instagram-rejected.html").exists() and _readable(d / "sessions-check-instagram-rejected.png")
    assert not (d / "sessions-check-instagram-rejected.page-left-out.txt").exists()


def test_l2_the_scrub_step_leaves_out_any_leftover_accepted_html(tmp_path):
    root = tmp_path / "debug"
    (root / "sessions-proof").mkdir(parents=True)
    (root / "sessions-proof" / "sessions-check-tiktok-accepted.html").write_text("<html>made.up.friend</html>", encoding="utf-8")
    _text_picture(root / "sessions-proof" / "sessions-check-tiktok-accepted.png")
    (root / "sessions-proof" / "sessions-check-tiktok-rejected.html").write_text("<html>please log in</html>", encoding="utf-8")
    said = []
    counts = DS.scrub_tree(root, environ={}, out=said.append)
    assert not (root / "sessions-proof" / "sessions-check-tiktok-accepted.html").exists()
    assert (root / "sessions-proof" / "sessions-check-tiktok-accepted.page-left-out.txt").exists()
    assert not _readable(root / "sessions-proof" / "sessions-check-tiktok-accepted.png")
    assert (root / "sessions-proof" / "sessions-check-tiktok-rejected.html").exists() and counts["logged_in_pages_left_out"] == 1
    assert "logged-in page(s) found still saved as HTML" in said[-1]


# ---- L3: the picture-model probe score ---------------------------------------------------------------------------------------------------------------------------------------

def _visual_score():
    from contentintel.ai import ranking as RK
    return RK.probes()["visual_review_json"][0][2]


def test_l3_an_answer_of_the_real_shape_with_the_pictures_own_id_scores():
    score = _visual_score()
    assert score({"items": [{"id": "p1", "visual_hook": "A plain red square on a white ground, no text.", "look": "graphic", "quality": "good"}]}) == 1.0
    assert score({"items": [{"id": "p1", "visual_hook": "A plain square, no text.", "look": "graphic", "quality": "ok"}]}) == 0.5


def test_l3_pool_retest_21s_answers_named_the_prompts_example_id_and_are_now_matched_by_position_in_the_probe_and_the_real_job():
    from contentintel import ideabank as IBK
    score = _visual_score()
    copied = {"items": [{"id": "IB-0001", "visual_hook": "A red square.", "look": "graphic", "quality": "good"}]}          # the shape Pool retest #21 and #22 printed for Qwen2.5-VL and glm-4.6v-flash
    assert score(copied) == 1.0 and IBK.clean_visuals(copied, ["p1"])["p1"]["visual_hook"] == "A red square."          # ANSWERS M12: one picture, one entry, no id of its own: matched by position, in the probe AND the real job
    assert IBK.clean_visuals(copied, {"p1"}) == {}                                                   # a set (no order known) keeps the old rule
    assert '"id": "IB-0001"' in IBK.VISION_SYSTEM                                                    # where that id came from: the prompt's own example
    assert score({}) == 0.0 and score({"items": [{"id": "p1", "look": "graphic"}]}) == 0.0 and score("nothing") == 0.0
