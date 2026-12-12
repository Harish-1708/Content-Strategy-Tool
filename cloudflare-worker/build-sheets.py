"""Writes cloudflare-worker/sheets.generated.json from the repository's own sheets.yaml, so the Worker never needs a hand-filled SHEETS_JSON (F29 5.1).
Run by the Update workflow step or by hand: python cloudflare-worker/build-sheets.py [--check]. --check exits 1 when the generated file is out of date."""
import json
import re
import sys
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent


def sheet_id(text):
    """The spreadsheet id from a pasted link or a bare id (the same rule the Sheets sync uses)."""
    m = re.search(r"/d/([A-Za-z0-9_-]{20,})", str(text or ""))
    return m.group(1) if m else str(text or "").strip()


def build(root=ROOT):
    data = yaml.safe_load((Path(root) / "sheets.yaml").read_text(encoding="utf-8")) or {}
    return {brand: sheet_id(v) for brand, v in sorted((data.get("sheets") or {}).items()) if sheet_id(v)}


def main(argv):
    want = json.dumps(build(), indent=1, sort_keys=True) + "\n"
    out = Path(__file__).with_name("sheets.generated.json")
    if "--check" in argv:
        return 0 if out.is_file() and out.read_text(encoding="utf-8") == want else 1
    out.write_text(want, encoding="utf-8")
    print(f"wrote {out.name}: {len(json.loads(want))} brand(s) from sheets.yaml")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
