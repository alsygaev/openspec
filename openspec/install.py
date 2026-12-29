"""Установить единственный каталог openspec/ без замены локальных файлов."""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

SOURCE = Path(__file__).resolve().parent
PRESERVE = {".gitignore", "config.yaml", "README.md", "harness.local.example.json"}


def payload():
    # Keep mutable project state, reviews and local profile settings out of a transfer.
    for name in sorted(PRESERVE | {"install.py", "changes/archive/.gitkeep", "specs/.gitkeep"}):
        yield SOURCE / name
    for folder in ("harness", "skills", "tests", "examples"):
        base = SOURCE / folder
        if not base.is_dir() or base.is_symlink():
            raise ValueError(f"Недоступен каталог поставки {folder}")
        for src in sorted(base.rglob("*")):
            if src.is_file() and (src.suffix in {".json", ".md", ".py"} or src.name == ".openspec.yaml"):
                yield src


def install(root, dry_run):
    root = root.resolve(strict=True)
    if not root.is_dir() or (root.name == "openspec" and (root / "harness/run.py").is_file()):
        raise ValueError("Укажите корень целевого проекта, содержащий каталог openspec/")
    if root.is_relative_to(SOURCE) or root / "openspec" == SOURCE:
        raise ValueError("Укажите отдельный существующий каталог целевого проекта")
    pending, conflicts, kept = [], [], []
    for src in payload():
        relative = Path("openspec") / src.relative_to(SOURCE)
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
            (kept if src.relative_to(SOURCE).as_posix() in PRESERVE else conflicts).append(relative)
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
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()
    try:
        return install(args.project, args.dry_run)
    except (OSError, ValueError) as error:
        print(f"Ошибка установки: {error}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
