"""F28 R9: the no-card Cloudflare Worker variant of the write API, run under node (built, tested, NOT deployed)."""
import json
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
pytestmark = pytest.mark.skipif(shutil.which("node") is None, reason="node is not installed")


@pytest.fixture(scope="module")
def r():
    done = subprocess.run(["node", str(ROOT / "tests" / "fixtures" / "cf_worker_test.mjs")], capture_output=True, text=True, timeout=60)
    assert done.returncode == 0, done.stderr[-800:]
    return json.loads(done.stdout.strip().splitlines()[-1])


def test_a_valid_write_reaches_the_sheet_layer_and_a_wrong_or_short_token_does_not(r):
    assert r["write"] == [200, 1, ["BR-1", "approve", "", ""]]
    assert r["wrong"] == 401 and r["short_token"] == 401


def test_the_lock_out_is_per_caller(r):
    assert r["locked"] == 429 and r["other_caller"] == 200


def test_the_whitelist_and_the_formula_neutraliser_match_the_cloud_run_service(r):
    assert "not writable" in r["bad_tab"] and "column(s) not writable" in r["bad_col"]
    assert r["formula"] == ["'=1", "'+1", "'-1", "'@x", "ok"]


def test_the_read_view_needs_a_listed_tab_and_health_says_which_lock_out_it_has(r):
    assert r["read"] == 200 and r["read_bad"] == 400
    assert r["health"]["reads"] == ["Decisions", "Controls"] and "per instance" in r["health"]["lockout"]


def test_the_sheet_calls_sign_a_real_jwt_create_the_missing_tab_and_append_raw(r):
    assert r["sheets_calls"][0].startswith("POST TOKEN") and r["created_tab"] and r["append_raw"]
    assert "different header" in r["other_shape"]
