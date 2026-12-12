"""Follow-up 29 (v28): one test group per item, pinned to the real code."""
import json
from pathlib import Path

from contentintel import bakeoff, engines

ROOT = Path(__file__).resolve().parent.parent

SHOP_SCRIPTS = ('<script>window.grecaptcha=1;var t="recaptcha-v3-token";</script><form data-nocaptcha="true"></form>'
                '<style>.captcha{display:none}</style>')
SHOP = "<html><head><title>Overalls for everyone</title>" + SHOP_SCRIPTS + "</head><body>" + " ".join(f"product{n}z" for n in range(500)) + "</body></html>"
CHECK = "<html><head><title>Just a moment...</title></head><body>Verify you are human to continue</body></html>"
CHECK_BIG = "<html><head><title>Shop</title></head><body>" + " ".join(f"w{n}q" for n in range(100)) + " please complete the captcha to continue</body></html>"
FOOTER = "<html><head><title>Shop</title></head><body>" + " ".join(f"item{n}y" for n in range(900)) + " This site is protected by reCAPTCHA and the Google Privacy Policy.</body></html>"


# ---- RF2 captcha detector ---------------------------------------------------------------------------------------------------------------------------------------------------
def test_check_words_inside_scripts_styles_and_attributes_do_not_make_a_normal_shop_page_a_check():
    ok, why = engines.usable(SHOP, 150)
    assert ok and why == ""
    assert [h["word"] for h in engines.raw_hits(SHOP)] == ["captcha"]                   # still reported as a source-only word, so the diagnosis shows it


def test_a_real_challenge_page_is_still_rejected_by_title_or_by_a_stub_of_visible_text():
    assert engines.check_hit(CHECK)[1] == "title"
    assert engines.check_hit(CHECK_BIG)[0] == "captcha" and engines.check_hit(CHECK_BIG)[1] == "visible text"
    ok, why = engines.usable(CHECK_BIG, 50)
    assert not ok and "shows a check" in why


def test_a_long_page_with_a_recaptcha_footer_line_is_a_page():
    assert engines.usable(FOOTER, 150) == (True, "")


def test_visible_text_drops_scripts_and_tags():
    assert engines.visible_text("<p>Hello <b>there</b></p><script>captcha()</script>") == "Hello there"


def test_the_proof_saves_a_debug_file_with_words_and_source_check_words(tmp_path, monkeypatch):
    monkeypatch.setattr(bakeoff.shutil, "which", lambda _x: "/bin/x")

    class Done:
        def __init__(self, out):
            self.stdout, self.returncode, self.stderr = out, 0, ""
    lines = []
    ok, _ = engines.run_proof(["https://x.test/"], str(ROOT / "bakeoff.yaml"), out=lines.append, runner=lambda argv, **kw: Done(SHOP), debug_dir=str(tmp_path / "dbg"))
    saved = json.loads((tmp_path / "dbg" / "engine-proof.json").read_text())
    assert ok and saved["https://x.test/"]["proven"] is True
    first = saved["https://x.test/"]["normal"][0]
    assert first["words_visible"] >= 500 and first["source_check_words"][0]["word"] == "captcha" and "product0z" in first["text_start"]
    assert any("source-only check words: captcha" in l for l in lines) and any("debug saved to" in l for l in lines)


def test_the_stage_tools_workflow_uploads_the_engine_proof_debug():
    wf = (ROOT / ".github/workflows/stage-tools.yml").read_text()
    assert "name: engine-proof-debug" in wf and "debug/engine-proof/" in wf


def test_a_thin_plain_read_is_re_read_through_the_engine_chain_and_the_record_says_which_engine(monkeypatch):
    from contentintel.observatory import scrapling_worker as W
    worker = W.__dict__[[n for n in dir(W) if isinstance(W.__dict__[n], type) and hasattr(W.__dict__[n], "_rendered")][0]]
    obj = worker.__new__(worker)
    obj.job = {}
    page = {"text": "loading", "title": "", "description": "", "h1": "", "headings": [], "announcements": [], "alternates": [], "jsonld": [], "chars": 7}
    monkeypatch.setattr(engines, "load_chain", lambda *a, **k: ([("lightpanda", {})], 150))
    monkeypatch.setattr(engines, "read_page", lambda url, chain, floor, **k: {"html": "<html><body>" + " ".join(f"w{n}r" for n in range(200)) + "</body></html>", "engine": "lightpanda", "seconds": 1.0, "fell_back": True,
                                                                              "tried": [{"engine": "agent_browser", "ok": False, "seconds": 0.1, "why": "x"}, {"engine": "lightpanda", "ok": True, "seconds": 1.0, "why": ""}]})
    out = {}
    got = obj._rendered("https://x.test/", out, page)
    assert out["read_by"] == "lightpanda" and out["fell_back"] is True and out["engine_tried"][0]["engine"] == "agent_browser" and len(got["text"].split()) >= 200
    monkeypatch.setattr(engines, "read_page", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("boom")))
    out2 = {}
    assert obj._rendered("https://x.test/", out2, page) is page and out2["engine_error"] == "RuntimeError"
