"""Portable OpenSpec assistant. Commands only read the selected project."""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from detect import analyze, describe, safe_relative
from quality import check_change, check_spec


def main():
    parser = argparse.ArgumentParser(description="Анализ границ проекта и проверка OpenSpec")
    parser.add_argument("--root", type=Path, default=Path.cwd(), help="Корень целевого проекта")
    sub = parser.add_subparsers(dest="action", required=True)
    inspect = sub.add_parser("inspect", help="Предложить профили и проверки")
    inspect.add_argument("paths", nargs="*", help="Файлы и каталоги от корня проекта")
    inspect.add_argument("--topology")
    inspect.add_argument("--add", action="append", default=[], metavar="PROFILE")
    inspect.add_argument("--drop", action="append", default=[], metavar="PROFILE")
    inspect.add_argument("--json", action="store_true")
    check = sub.add_parser("check", help="Проверить изменение или основную спецификацию")
    item = check.add_mutually_exclusive_group(required=True)
    item.add_argument("--spec", help="Относительный путь к основной спецификации")
    item.add_argument("--change", help="Имя активного изменения")
    check.add_argument("--complete", action="store_true", help="Потребовать закрытия всех задач")
    check.add_argument("--expect", action="append", default=[], metavar="PROFILE")
    args = parser.parse_args()
    try:
        root = args.root.resolve(strict=True)
        if not root.is_dir():
            raise ValueError("Укажите корневой каталог проекта")
        if args.action == "inspect":
            result = analyze(root, args.paths, topology=args.topology, add=args.add, drop=args.drop)
            print(json.dumps(result, indent=2, ensure_ascii=False) if args.json else describe(result))
            return 0
        if args.spec:
            if args.complete or args.expect:
                parser.error("--complete и --expect применимы только к --change")
            errors = check_spec(safe_relative(root, args.spec))
        else:
            errors = check_change(root, args.change, args.complete, args.expect)
        if errors:
            print("\n".join(f"FAIL • {e}" for e in errors), file=sys.stderr)
            return 1
        print("OK • структура и ссылки проверены. Отдельно проверьте смысл и фактическое поведение.")
        return 0
    except (OSError, ValueError, TypeError) as error:
        print(f"Ошибка ввода: {error}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
