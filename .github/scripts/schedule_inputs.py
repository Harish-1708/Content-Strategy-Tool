"""ANSWERS H2 (Queue watch #37 and #42: restarting a lost scheduled Batch 3 run failed with HTTP 422 "Required input 'action' not provided").

Prints the `-f name=value` arguments that start a workflow by hand exactly as its schedule would, one token per line, for `gh workflow run`.
A scheduled run carries no inputs, so each REQUIRED input gets what the workflow itself uses when the input is empty: its `default`, else the
fallback written in the workflow as `inputs.<name> || '<value>'`. A required input with neither is printed as `MISSING <name>`: the watcher then
says it cannot start that workflow the way its schedule does, instead of failing on GitHub's refusal. Never guesses a value.
"""
import re
import sys


def _inputs_without_yaml(text):
    """The workflow_dispatch inputs read from the text alone, for a runner with no PyYAML (Queue watch sets up no Python): {name: {required, default}}."""
    out, lines, inside, base, name = {}, text.splitlines(), False, None, None
    for i, line in enumerate(lines):
        stripped = line.strip()
        if not inside:
            if stripped == "workflow_dispatch:" and i + 1 < len(lines) and lines[i + 1].strip() == "inputs:":
                inside, base = True, None
            continue
        if stripped == "inputs:" or not stripped or stripped.startswith("#"):
            continue
        indent = len(line) - len(line.lstrip())
        if base is None:
            base = indent
        if indent < base:
            break
        if indent == base and stripped.endswith(":"):
            name = stripped[:-1].strip()
            out[name] = {}
        elif name and ":" in stripped:
            key, _, val = stripped.partition(":")
            val = val.split(" #")[0].strip().strip('"').strip("'")
            if key.strip() == "required":
                out[name]["required"] = val.lower() == "true"
            elif key.strip() == "default":
                out[name]["default"] = val
    return out


def schedule_args(path):
    text = open(path, encoding="utf-8").read()
    try:
        import yaml
        wf = yaml.safe_load(text) or {}
        on = wf.get(True) or wf.get("on") or {}
        inputs = ((on.get("workflow_dispatch") or {}) if isinstance(on, dict) else {}).get("inputs") or {}
    except ImportError:
        inputs = _inputs_without_yaml(text)
    out = []
    for name, spec in inputs.items():
        spec = spec or {}
        if not spec.get("required"):
            continue
        if spec.get("default") not in (None, ""):
            value = spec["default"]
        else:
            m = re.search(r"inputs\." + re.escape(str(name)) + r"\s*\|\|\s*'([^']*)'", text)
            if not m:
                out.append(f"MISSING {name}")
                continue
            value = m.group(1)
        value = str(value).lower() if isinstance(value, bool) else str(value)
        out += ["-f", f"{name}={value}"]
    return out


if __name__ == "__main__":
    print("\n".join(schedule_args(sys.argv[1])))
