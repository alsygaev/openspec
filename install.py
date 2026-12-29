"""Install only the OpenSpec toolkit and requested adapters, without replacing files."""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

SOURCE = Path(__file__).resolve().parent
PRESERVE = {"openspec/config.yaml", "openspec/README.md", ".qwen/INSTRUCTIONS.md",
            ".gigacode/openspec-rules.md", "openspec/harness.local.example.json"}


def payload(client):
    for name in sorted(p for p in PRESERVE if p.startswith("openspec/")):
        yield SOURCE / name, Path(name)
    for sub in ("openspec/changes/archive", "openspec/specs"):
        yield SOURCE / sub / ".gitkeep", Path(sub) / ".gitkeep"
    for src in sorted((SOURCE / "openspec/harness").rglob("*")):
        if src.is_file() and src.suffix in {".json", ".md", ".py"} and "__pycache__" not in src.parts:
            yield src, src.relative_to(SOURCE)
    if client == "codex":
        for src in sorted((SOURCE / ".qwen/skills").glob("openspec-*/SKILL.md")):
            yield src, Path(".agents/skills") / src.parent.name / src.name
    for tool, rules in (("qwen", "INSTRUCTIONS.md"), ("gigacode", "openspec-rules.md")):
        if client not in {tool, "both"}:
            continue
        folder = SOURCE / f".{tool}"
        for src in [folder / rules, *sorted(folder.glob("commands/opsx-*.md")),
                    *sorted(folder.glob("skills/openspec-*/SKILL.md"))]:
            yield src, src.relative_to(SOURCE)


def install(root, client, dry_run):
    root = root.resolve(strict=True)
    if not root.is_dir() or root == SOURCE or root.is_relative_to(SOURCE):
        raise ValueError("Укажите отдельный существующий каталог целевого проекта")
    pending, conflicts, kept = [], [], []
    for src, relative in payload(client):
        dest = root / relative
        if not src.is_file() or src.is_symlink() or not src.resolve().is_relative_to(SOURCE):
            raise ValueError(f"Недоступен исходный файл {src}")
        for parent in reversed(relative.parents):
            path = root / parent
            if path.is_symlink() or path.exists() and not path.is_dir():
                raise ValueError(f"Небезопасный или занятый путь {parent}")
        if dest.is_symlink() or dest.exists() and not dest.is_file():
            raise ValueError(f"Недопустимый путь назначения {relative}")
        if not dest.exists():
            pending.append((src, dest))
        elif src.read_bytes() != dest.read_bytes():
            (kept if relative.as_posix() in PRESERVE else conflicts).append(relative)
    for relative in kept:
        print(f"Сохранён локальный файл {relative}. Сверьте правила с одноимённым файлом набора.")
    if conflicts:
        print("Установка отменена до записи. Сначала согласуйте различающиеся файлы:", file=sys.stderr)
        for relative in conflicts:
            print(relative, file=sys.stderr)
        return 1
    for src, dest in pending:
        if dry_run:
            print(f"+ {dest.relative_to(root)}")
        else:
            dest.parent.mkdir(parents=True, exist_ok=True)
            with dest.open("xb") as f:
                f.write(src.read_bytes())
    print(("Будет добавлено" if dry_run else "Добавлено") + f" файлов — {len(pending)}")
    return 0


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("project", type=Path)
    parser.add_argument("--client", choices=["core", "both", "qwen", "gigacode", "codex"], default="both")
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()
    try:
        return install(args.project, args.client, args.dry_run)
    except (OSError, ValueError) as error:
        print(f"Ошибка установки: {error}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
