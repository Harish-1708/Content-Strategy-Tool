"""FOLLOW-UP 58 (Harish order 2026-12-19 12:26): the PRIMARY collect method as its own entry point. The proven collectors (collectors.py, pinned to ad177f9) are untouched: this file only runs them, saves nothing
the old command did not, and reports its OWN verdict. It imports nothing from collect_ai.py, so a change or failure in the AI loop can never reach it. The workflow calls `python -m contentintel.collect_primary`
for the collect step; `method` (primary / ai / both) is the workflow input, printed here so the run says which method(s) were asked for."""
import os
import sys


def chosen_method(env=None, path="collect_methods.yaml"):
    """primary / ai / both / none: the workflow input when given, else the configured default (collect_methods.yaml: each method ON unless the owner turned it off there)."""
    env = os.environ if env is None else env
    given = (env.get("COLLECT_METHOD") or "").strip().lower()
    if given in ("primary", "ai", "both"):
        return given
    try:
        import yaml
        with open(path, encoding="utf-8") as fh:
            cfg = (yaml.safe_load(fh) or {}).get("methods") or {}
    except (OSError, ImportError, ValueError):
        cfg = {}
    p, a = bool(cfg.get("primary", True)), bool(cfg.get("ai", True))
    return "both" if p and a else "primary" if p else "ai" if a else "none"


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    method = chosen_method()
    print(f"collect method chosen: {method} (primary runs here: {'YES' if method in ('primary', 'both') else 'NO, switched off for this run'})")
    if method not in ("primary", "both"):
        return 0
    from .cli import main as cli_main
    code = cli_main(["collect"] + argv)
    print(f"PRIMARY method verdict: {'step finished' if not code else 'step reported problems (exit ' + str(code) + ')'}; its result is saved by the step after this one before the AI method starts")
    return code


if __name__ == "__main__":
    sys.exit(main())
