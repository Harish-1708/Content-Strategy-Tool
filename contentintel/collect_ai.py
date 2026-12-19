"""FOLLOW-UP 58 (Harish order 2026-12-19 12:26): the AI collect method as its own entry point, stage by stage (scout, bring into the Idea Bank, quality layer). It never imports collect_primary.py or the collectors'
run path, takes no part in the primary's save, and each stage's failure is printed and does not stop the next stage or touch the primary's data. Shared utilities only through the stable interfaces: the duplicate
gate (dupgate), the route ladder, the provider pool and the Sheet export. The workflow calls `python -m contentintel.collect_ai --stage scout|intake|quality`; `method` (primary / ai / both) comes from COLLECT_METHOD."""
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

STAGES = {"scout": "inspire", "intake": "secondary-intake", "quality": "quality"}


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    stage = "scout"
    if "--stage" in argv:
        i = argv.index("--stage")
        stage = argv[i + 1] if i + 1 < len(argv) else "scout"
        del argv[i:i + 2]
    method = chosen_method()
    on = method in ("ai", "both")
    print(f"collect method chosen: {method} (AI stage '{stage}': {'RUNS' if on else 'switched off for this run'})")
    if not on:
        return 0
    if stage not in STAGES:
        print(f"collect_ai: unknown stage {stage!r}; choose from {', '.join(STAGES)}")
        return 2
    from .cli import main as cli_main
    try:
        code = cli_main(["intel", "--action", STAGES[stage]] + argv)
    except SystemExit as exc:                                                              # a stage that exits never stops the others
        code = int(exc.code or 0) if isinstance(exc.code, int) else 1
    print(f"AI method stage {stage}: {'finished' if not code else 'reported problems (exit ' + str(code) + ')'}; the PRIMARY method's data is not touched by this stage")
    return code


if __name__ == "__main__":
    sys.exit(main())
