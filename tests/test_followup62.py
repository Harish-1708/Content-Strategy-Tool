"""FOLLOW-UP 62 (Update 114 / v61): agent-browser open-before-read script, the Apify cap from the live keys, catch-map workflow outside the catalogue lock, the queue verdict, the DSR and the audit map."""
import os
import subprocess
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / ".github/scripts/agent-browser-read.sh"


def _fake(tmp_path, openfail=False, getok=False):
    d = tmp_path / "bin"
    d.mkdir()
    st = tmp_path / "state"
    (d / "agent-browser").write_text(f"""#!/bin/sh
case "$1" in
 open) if [ "{int(openfail)}" = "0" ]; then touch {st}; echo opened; else echo "Error: nav"; exit 1; fi;;
 wait) exit 0;;
 get) if [ -f {st} ] && [ "{int(getok)}" = "1" ]; then echo "<html>REAL</html>"; else echo 'No active page. Use "open" to navigate to a page first.'; exit 1; fi;;
 eval) if [ -f {st} ]; then echo "<html>EVAL</html>"; else echo "No active page"; exit 1; fi;;
 close) rm -f {st};;
esac
""")
    (d / "agent-browser").chmod(0o755)
    return {**os.environ, "PATH": f"{d}:{os.environ['PATH']}"}


def _run(env):
    return subprocess.run(["bash", str(SCRIPT), "http://x"], capture_output=True, text=True, env=env)


def test_agent_browser_is_opened_first_and_reread_when_it_says_no_active_page(tmp_path):
    r = _run(_fake(tmp_path, getok=True))
    assert r.returncode == 0 and r.stdout == "<html>REAL</html>"
    r = _run(_fake(tmp_path / "b" if (tmp_path / "b").mkdir() is None else tmp_path, getok=False))
    assert r.returncode == 0 and r.stdout == "<html>EVAL</html>" and "opening the page again, then reading with eval" in r.stderr


def test_a_page_that_cannot_be_opened_stops_with_the_named_class_and_no_html(tmp_path):
    r = _run(_fake(tmp_path, openfail=True))
    assert r.returncode == 3 and r.stdout == "" and "no_active_page: the page could not be opened" in r.stderr


def test_the_engine_command_calls_the_script_and_the_script_ships():
    cfg = yaml.safe_load((ROOT / "bakeoff.yaml").read_text())
    assert cfg["engines"]["agent_browser"]["command"] == "bash .github/scripts/agent-browser-read.sh {url}"
    assert SCRIPT.is_file() and "agent-browser open" not in cfg["engines"]["agent_browser"]["command"]


def test_the_cap_comes_from_the_live_keys_and_ended_keys_count_nothing(monkeypatch):
    from contentintel import apify_gateway as GW
    __import__("conftest").reset_live()
    cfg = GW.load_config()
    cfg["keys"] = [{"name": "k1", "secret": "T1"}, {"name": "k2", "secret": "T2"}, {"name": "k3", "secret": "T3"}]

    class C:
        def __init__(self, t):
            self.t = t

        def usage(self):
            return {"T1": {"used": 1.0, "limit": 5.0, "ends": "2027-01-10"}, "T2": {"used": 0.0, "limit": 10.0, "ends": "2026-12-19"}, "T3": {"used": 2.0, "limit": 5.0, "ends": "2027-01-02"}}[self.t]
    usage = {}
    live = GW.live_total(cfg, usage, "2026-12", "2026-12-20", environ={"T1": "T1", "T2": "T2", "T3": "T3"}, client_factory=C)
    assert live == int((4.0 + 3.0) * 145) and live != cfg["total"]                                              # k2's cycle ended: its $10 is not counted
    assert GW._LIVE["keys"] == 3 and GW._LIVE["ended"] == 1
    __import__("conftest").reset_live()
    used_before = {"months": {"2026-12": {"apify_items": 300}}}
    assert GW.live_total(cfg, used_before, "2026-12", "2026-12-20", environ={"T1": "T1", "T2": "T2", "T3": "T3"}, client_factory=C) == 300 + int(7.0 * 145)   # items already used stay inside the cap
    __import__("conftest").reset_live()
    assert GW.live_total(cfg, usage, "2026-12", "2026-12-20", environ={}, client_factory=C) is None            # nothing readable: the configured total stands
    __import__("conftest").reset_live()
    cfg["live_total"] = False
    assert GW.live_total(cfg, usage, "2026-12", "2026-12-20", environ={"T1": "T1"}, client_factory=C) is None
    __import__("conftest").reset_live()


def test_preflight_uses_the_live_cap_and_says_which_cap_it_used(monkeypatch):
    from contentintel import apify_gateway as GW
    __import__("conftest").reset_live()
    GW._LIVE.update({"done": True, "left_usd": 2.0, "keys": 1, "ended": 0, "used0": 0})
    d = GW.preflight("collect", 100000, {}, "2026-12", "2026-12-20", GW.load_config(), 3625)
    assert d.allowed == 290 and "cap from the LIVE keys: 1 key(s) read, $2.00 left" in d.line and "the configured 3625 is only the fallback" in d.line
    __import__("conftest").reset_live()
    GW._LIVE.update({"done": True, "left_usd": None})
    d2 = GW.preflight("collect", 100000, {}, "2026-12", "2026-12-20", GW.load_config(), 3625)
    assert "cap from the configured total 3625" in d2.line
    __import__("conftest").reset_live()


def test_no_fixed_dollar_allowance_or_key_count_is_left_in_the_bounds_check():
    text = (ROOT / "contentintel/apify.py").read_text()
    assert "KEY_ALLOWANCE_USD" not in text and "TOTAL_ALLOWANCE_USD" not in text and "typical" in text


def test_the_catch_map_workflow_has_its_own_group_and_the_queue_watch_names_what_a_waiting_run_waits_for():
    wf = yaml.safe_load((ROOT / ".github/workflows/sabotage-catch-map.yml").read_text())
    assert wf["concurrency"] == {"group": "sabotage-catch-map", "cancel-in-progress": False}
    qw = (ROOT / ".github/workflows/queue-watch.yml").read_text()
    assert "HOLDER FOUND" in qw and "NO HOLDER: no run in this repository is in progress" in qw and "waits for a free runner" in qw and "Stalled queue verdict" in qw


def test_an_unknown_brand_is_refused_before_any_work(tmp_path, capsys):
    import argparse
    from contentintel import intel_cli as IC
    brands = tmp_path / "brands"
    (brands / "real").mkdir(parents=True)
    (brands / "real" / "brand.yaml").write_text("slug: real\nname: Real\nplatform: shopify\ndomain: r.com\ncategory_schema: x\n")
    assert "brand 'prabhat' is not a brand of this repository (brands/ holds: real)" in IC.unknown_brand(argparse.Namespace(brand="prabhat", brands_dir=str(brands)))
    assert IC.unknown_brand(argparse.Namespace(brand="real", brands_dir=str(brands))) == "" and IC.unknown_brand(argparse.Namespace(brand="all", brands_dir=str(brands))) == ""
    rc = IC.run_inspiration(argparse.Namespace(brand="prabhat", brands_dir=str(brands), data_dir=str(tmp_path / "d"), inspiration_config="inspiration.yaml", research_config="research.yaml"), None, "2026-12-20T00:00:00Z")
    out = capsys.readouterr().out
    assert rc == 1 and "::error title=Unknown brand::" in out and not (tmp_path / "d").exists()


def _run_queue_step(tmp_path, running, jobs_per_run, queued, minutes_old):
    """Runs the REAL 'Name what every waiting run is waiting for' step of queue-watch.yml with a fake gh that answers from the given data."""
    import datetime as dt
    import os
    import subprocess
    wf = yaml.safe_load((ROOT / ".github/workflows/queue-watch.yml").read_text())
    step = next(s for s in wf["jobs"]["watch"]["steps"] if s.get("name", "").startswith("Name what every waiting run"))
    old = (dt.datetime.now(dt.timezone.utc) - dt.timedelta(minutes=minutes_old)).strftime("%Y-%m-%dT%H:%M:%SZ")
    tmp_path.mkdir(parents=True, exist_ok=True)
    fake = tmp_path / "bin"
    fake.mkdir()
    (fake / "gh").write_text("#!/usr/bin/env python3\nimport sys\na=' '.join(sys.argv[1:])\n"
                             f"running={running!r}\nqueued={queued!r}\njobs={jobs_per_run!r}\nold={old!r}\n"
                             "if 'status=in_progress' in a and '.id' in a and '@tsv' not in a:\n    print('\\n'.join(str(i+1) for i in range(len(running))))\n"
                             "elif 'status=in_progress' in a:\n    print('\\n'.join(f'{n}\\t{i+1}\\tworkflow_dispatch' for i,n in enumerate(running)))\n"
                             "elif '/jobs' in a:\n    print(jobs)\n"
                             "elif 'status=queued' in a:\n    print('\\n'.join(f'{900+i}\\t{n}\\t{50+i}\\tworkflow_dispatch\\t{old}' for i,n in enumerate(queued)))\n")
    (fake / "gh").chmod(0o755)
    tmp = tmp_path / "rt"
    tmp.mkdir()
    summary = tmp_path / "summary.md"
    env = {**os.environ, "PATH": f"{fake}:{os.environ['PATH']}", "RUNNER_TEMP": str(tmp), "GITHUB_STEP_SUMMARY": str(summary), "REPO": "o/r", "GH_TOKEN": "x"}
    r = subprocess.run(["bash", "-c", step["run"]], cwd=ROOT, env=env, capture_output=True, text=True, timeout=60)
    return r.stdout + r.stderr, summary.read_text() if summary.exists() else ""


def test_the_stalled_queue_step_names_runner_capacity_a_lock_holder_or_github(tmp_path):
    out, summ = _run_queue_step(tmp_path / "a", ["Tests"], 20, ["Collect"], 90)
    assert "RUNNER CAPACITY" in out and "20 job(s) are in progress" in out and "STALLED: Collect" in out and "Stalled queue verdict" in summ
    out, _ = _run_queue_step(tmp_path / "b", ["Observatory"], 2, ["Collect"], 90)
    assert "HOLDER FOUND" in out and "Observatory #1" in out and "catalogue-data queue" in out
    out, _ = _run_queue_step(tmp_path / "c", [], 0, ["Collect"], 90)
    assert "NO HOLDER: no run in this repository is in progress" in out and "RUNNER CAPACITY" not in out
    out, _ = _run_queue_step(tmp_path / "d", ["Observatory"], 2, ["Collect"], 5)
    assert "normal wait" in out and "STALLED" not in out
