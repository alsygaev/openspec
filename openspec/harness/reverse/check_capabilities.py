"""Validate the selected capabilities before collecting or merging evidence."""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from quality import CAP


def load_manifest_ids(path):
    data = json.loads(path.read_text(encoding="utf-8"))
    rows = data.get("capabilities") if isinstance(data, dict) else None
    if not isinstance(rows, list) or not rows:
        raise ValueError("Нужен непустой массив capabilities")
    ids = []
    for row in rows:
        name = row.get("id") if isinstance(row, dict) else None
        if not isinstance(name, str) or not re.fullmatch(CAP, name) or name in ids:
            raise ValueError(f"Недопустимый или повторный id {name}")
        sources = row.get("code_files")
        if not isinstance(sources, list) or not sources or not all(
            isinstance(s, str) and s and not re.search(r"^/|\\|:|(^|/)\.\.(/|$)", s) for s in sources
        ):
            raise ValueError(f"{name}: нужны относительные пути code_files")
        ids.append(name)
    return ids


def main():
    parser = argparse.ArgumentParser(description="Проверка уникальности и путей возможностей")
    parser.add_argument("--manifest", type=Path, default=Path("artifacts/manifest.json"))
    args = parser.parse_args()
    try:
        ids = load_manifest_ids(args.manifest)
    except (OSError, ValueError) as error:
        print(f"FAIL • {error}", file=sys.stderr)
        return 1
    print(f"OK • {', '.join(ids)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
