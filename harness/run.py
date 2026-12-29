"""Portable OpenSpec assistant. Commands only read the selected project."""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

from detect import OPENSPEC, PROJECT, analyze, describe, safe_relative
from quality import check_change, check_spec


def skills():
    """Discover each operation from its single SKILL.md, without an extra registry."""
    found = {}
    folder = safe_relative(OPENSPEC, "skills")
    for path in sorted(folder.glob("*/SKILL.md")):
        source = safe_relative(OPENSPEC, path.relative_to(OPENSPEC)).read_text(encoding="utf-8")
        name = path.parent.name
        header = re.search(r"^# /opsx-([a-z0-9-]+)$", source, re.M)
        desc = re.search(r"^description: (.+)$", source, re.M)
        if not header or not desc or not source.startswith(f"---\nname: {name}\n"):
            raise ValueError(f"Проверьте заголовок {name}/SKILL.md")
        key = header[1]
        if key in found:
            raise ValueError(f"Повтор команды /opsx-{key}")
        found[key] = (name, desc[1].strip('"'), path, source)
    if not found:
        raise ValueError("В openspec/skills/ отсутствуют навыки")
    return found


def show_skills(request=None):
    for key, (name, description, path, source) in skills().items():
        if request is None:
            print(f"/opsx-{key}  {name}  {description}")
        elif request in (key, name, f"opsx-{key}", f"/opsx-{key}"):
            print(path.relative_to(PROJECT).as_posix())
            print(source)
            return
    if request is not None:
        raise ValueError(f"Неизвестный навык {request}. Список доступен через skills")


def main():
    parser = argparse.ArgumentParser(description="Анализ границ проекта и проверка OpenSpec")
    sub = parser.add_subparsers(dest="action", required=True)
    sub.add_parser("skills", help="Показать доступные навыки")
    skill = sub.add_parser("skill", help="Показать инструкцию для агента")
    skill.add_argument("name", help="Краткое имя, название навыка или /opsx-команда")
    inspect = sub.add_parser("inspect", help="Предложить профили и проверки")
    inspect.add_argument("paths", nargs="*", help="Файлы и каталоги от корня проекта")
    inspect.add_argument("--topology")
    inspect.add_argument("--add", action="append", default=[], metavar="PROFILE")
    inspect.add_argument("--drop", action="append", default=[], metavar="PROFILE")
    inspect.add_argument("--json", action="store_true")
    check = sub.add_parser("check", help="Проверить изменение или основную спецификацию")
    item = check.add_mutually_exclusive_group(required=True)
    item.add_argument("--spec", help="Путь к основной спецификации от корня проекта или набора")
    item.add_argument("--change", help="Имя активного изменения")
    check.add_argument("--complete", action="store_true", help="Потребовать закрытия всех задач")
    check.add_argument("--expect", action="append", default=[], metavar="PROFILE")
    args = parser.parse_args()
    try:
        root = PROJECT
        if args.action in ("skills", "skill"):
            show_skills(getattr(args, "name", None))
            return 0
        if args.action == "inspect":
            result = analyze(root, args.paths, topology=args.topology, add=args.add, drop=args.drop)
            print(json.dumps(result, indent=2, ensure_ascii=False) if args.json else describe(result))
            return 0
        if args.spec:
            if args.complete or args.expect:
                parser.error("--complete и --expect применимы только к --change")
            relative = Path(args.spec)
            if relative.parts[:1] == ("openspec",):
                relative = relative.relative_to("openspec")
            path = safe_relative(OPENSPEC, relative)
            if not path.is_file():
                raise ValueError(f"Файл спецификации отсутствует в каталоге набора: {relative}")
            errors = check_spec(path)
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
