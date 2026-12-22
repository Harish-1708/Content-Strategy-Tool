"""Update 127 (v74), Reviews #26: a run of all brands printed a RESULT block with only DeFi Snacks' product lines. Every per-product accounting line ends in 'tolerance=0', which the block's
filter reads as a count, so 17 of them filled the 12 lines and nothing of DudeRobe or Swoveralls reached it. Each brand now prints ONE line that starts with RESULT, a run of several brands ends with
one line for all of them, and the block puts those lines first and leaves the accounting lines to the full log. Synthetic data only."""
import os
import subprocess
from pathlib import Path
from types import SimpleNamespace

from contentintel import reviews_cli
from contentintel.store import Store

ROOT = Path(__file__).resolve().parents[1]
TEE = ROOT / ".github" / "scripts" / "result-first-tee.sh"
NOW = "2026-12-22T09:00:00Z"
BRANDS = ("defi_snacks", "duderobe", "swoveralls")


def _roll(slug, **over):
    base = {"slug": slug, "products": 4, "of": 5, "pages": 9, "found": 120, "new": 3, "held": 130, "full": 3, "short": 1, "unread": 17}
    base.update(over)
    return base


def test_the_brand_line_carries_every_figure_for_every_brand():
    line = reviews_cli.rollup_line(_roll("alpha"))
    assert line.startswith("RESULT reviews alpha: 4 of 5 product(s) read, 9 page(s), 120 review(s) found, 3 new, the store holds 130;")
    assert "3 of 4 product(s) read in full; 1 product(s) short of the review app's own total; 17 review(s) still unread" in line


def test_the_unread_figure_is_the_stated_total_minus_what_is_held_and_never_negative():
    ledger = [{"claimed": 10, "held": 4}, {"claimed": None, "held": 3}, {"claimed": 5, "held": 9}, {"claimed": 7, "held": 7}, {"claimed": 20, "held": 11}]
    assert reviews_cli.unread_total(ledger) == 15 and reviews_cli.unread_total([]) == 0


def test_the_all_brands_line_adds_the_brands_up_and_names_them():
    line = reviews_cli.combined_rollup_line([_roll("alpha"), _roll("beta", products=6, of=6, pages=20, found=300, new=0, held=310, full=6, short=0, unread=0)])
    assert line.startswith("RESULT reviews all brands (2: alpha, beta): 10 of 11 product(s) read, 29 page(s), 420 review(s) found, 3 new, the stores hold 440;")
    assert "9 of 10 product(s) read in full; 1 product(s) short of the review app's own total; 17 review(s) still unread" in line


def _args(**over):
    base = dict(action="collect", brand="all", file="", brands_dir=str(ROOT / "brands"), max_products=0, pause=0.0, per_page=10, time_budget=150, topup_days=28, force=False)
    base.update(over)
    return SimpleNamespace(**base)


def test_a_run_of_all_brands_prints_one_result_line_per_brand_and_one_for_all(tmp_path, capsys):
    store = Store(tmp_path / "data")
    for slug in BRANDS:
        store.promote_latest(slug, {"brand": slug, "products": {"0": {"handle": f"{slug}-a"}, "1": {"handle": f"{slug}-b"}}})
    reviews_cli.run_reviews(_args(), store, NOW, get=lambda url: (404, ""), sleep=lambda s: None)
    out = capsys.readouterr().out.splitlines()
    mine = [ln for ln in out if ln.startswith("RESULT reviews ")]
    assert len(mine) == 4 and [ln.split(":")[0] for ln in mine[:3]] == [f"RESULT reviews {s}" for s in BRANDS]
    assert all(f"RESULT reviews {s}: 0 of 2 product(s) read" in "\n".join(mine) for s in BRANDS)
    assert mine[-1].startswith("RESULT reviews all brands (3: defi_snacks, duderobe, swoveralls): 0 of 6 product(s) read")


def test_one_brand_alone_prints_its_own_line_and_no_all_brands_line(tmp_path, capsys):
    store = Store(tmp_path / "data")
    store.promote_latest("duderobe", {"brand": "duderobe", "products": {"0": {"handle": "a"}}})
    reviews_cli.run_reviews(_args(brand="duderobe"), store, NOW, get=lambda url: (404, ""), sleep=lambda s: None)
    out = capsys.readouterr().out
    assert "RESULT reviews duderobe: 0 of 1 product(s) read" in out and "all brands" not in out


def test_the_result_block_shows_every_brand_and_leaves_the_accounting_lines_to_the_full_log(tmp_path):
    log = [f"defi_snacks:   p{i}: held 0, the app stated no total, this run read 0 on 0 page(s) [claimed_total=0, browser_checked=True, tolerance=0]" for i in range(17)]
    log += [reviews_cli.rollup_line(_roll(s)) for s in BRANDS] + [reviews_cli.combined_rollup_line([_roll(s) for s in BRANDS])]
    summary = tmp_path / "summary.md"
    subprocess.run(["bash", str(TEE)], input="\n".join(log) + "\n", text=True, capture_output=True, env={**os.environ, "GITHUB_STEP_SUMMARY": str(summary)}, check=True)
    text = summary.read_text(encoding="utf-8")
    block = text.split("----- full log -----")[0]
    assert all(f"RESULT reviews {s}:" in block for s in BRANDS) and "RESULT reviews all brands (3:" in block
    assert "tolerance=0" not in block and text.count("tolerance=0") == 17                       # the accounting lines are in the full log, all 17


def test_engine_breaker_counts_leaked_by_one_test_part_one():
    from contentintel import engines as en
    st = en._stat("lightpanda")
    st["streak"] = 5                       # a test that makes an engine fail leaves this behind (test_observatory_worker did)
    assert en.STATS["lightpanda"]["streak"] == 5


def test_engine_breaker_counts_leaked_by_one_test_part_two_starts_clean():
    from contentintel import engines as en
    assert en.STATS == {}, "tests/conftest.py must clear the engine counts before every test"
