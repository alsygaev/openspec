"""Check an isolated reverse-spec review before submitting it for reconciliation."""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from check_capabilities import load_manifest_ids
from quality import check_spec, requirements
from detect import safe_relative

SIDES = {"aligned": ("doc", "code"), "conflict": ("doc", "code"),
         "doc-only": ("doc",), "code-only": ("code",), "unclear": ()}


def check(root: Path) -> list[str]:
    errors, ids, matches = [], set(), set()
    caps = load_manifest_ids(safe_relative(root, "artifacts/manifest.json"))
    report = json.loads(safe_relative(root, "reports/drift.json").read_text(encoding="utf-8"))
    if not isinstance(report, dict) or not isinstance(report.get("findings"), list) or not report["findings"]:
        raise ValueError("Отсутствуют результаты сверки")
    for item in report["findings"]:
        cap, fid, verdict = item.get("capability"), item.get("id"), item.get("verdict")
        if cap not in caps or not fid or fid in ids or verdict not in SIDES:
            errors.append(f"Некорректное наблюдение {cap} / {fid} / {verdict}")
            continue
        ids.add(fid)
        for side in SIDES[verdict]:
            obj = item.get(side) or {}
            if not obj.get("statement") or not (obj.get("source") or {}).get("path"):
                errors.append(f"{fid}: отсутствует свидетельство {side}")
        if verdict in ("aligned", "code-only", "conflict") and item.get("requirement"):
            if verdict == "conflict" and not item.get("recommendation"):
                errors.append(f"{fid}: нужна рекомендация по конфликту")
            matches.add((cap, item["requirement"]))
    files = ["reports/drift.md", "reports/drift.html"]
    files += [f"context/{name}.md" for name in
              ("product", "glossary", "architecture", "stop-factors", "code-owners")]
    required = set()
    for cap in caps:
        path = safe_relative(root, f"specs/{cap}/spec.md")
        errors.extend(check_spec(path))
        files.append(f"artifacts/verify/{cap}.md")
        if path.is_file():
            required.update((cap, req) for req in requirements(path.read_text(encoding="utf-8")))
    for item in sorted(required - matches):
        errors.append(f"Нет подтверждения из реализации для {item}")
    for item in sorted(matches - required):
        errors.append(f"Ссылка на отсутствующее требование {item}")
    for name in files:
        if not safe_relative(root, name).read_text(encoding="utf-8").strip():
            errors.append(f"Пустой файл {name}")
    return errors


def main():
    parser = argparse.ArgumentParser(description="Проверка комплекта восстановления")
    parser.add_argument("--review", type=Path, required=True)
    args = parser.parse_args()
    try:
        errors = check(args.review.resolve(strict=True))
    except (OSError, ValueError, TypeError, AttributeError) as error:
        errors = [str(error)]
    for error in errors:
        print(f"FAIL • {error}", file=sys.stderr)
    if errors:
        return 1
    print("OK • структура комплекта и связь требований с наблюдениями проверены")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
