"""Keep every reverse-spec run inside this installation's openspec/review/ directory."""
from __future__ import annotations

import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
from detect import PROJECT, safe_relative


def review_args(parser, argv=None, *, source=(), local=()):
    parser.add_argument("--review", default="default", metavar="ID",
                        help="Имя прогона в openspec/review/ (по умолчанию default)")
    args = parser.parse_args(argv)
    if not re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*", args.review):
        parser.error("--review требует имя в kebab-case")
    try:
        args.review = safe_relative(PROJECT, f"openspec/review/{args.review}")
        for key in source:
            value = getattr(args, key)
            if value is not None:
                if not value:
                    parser.error(f"Укажите путь для {key}")
                setattr(args, key, safe_relative(PROJECT, value))
        for key in local:
            value = getattr(args, key)
            if not value and key != "drift_html":
                parser.error(f"Укажите путь для {key}")
            if value:
                setattr(args, key, safe_relative(args.review, value))
    except ValueError as exc:
        parser.error(str(exc))
    return args


def output_file(root: Path, path: Path) -> Path:
    """Check derived file names too, including existing links inside output folders."""
    try:
        dest = safe_relative(root, path.relative_to(root))
        if dest.exists() and (not dest.is_file() or dest.stat().st_nlink > 1):
            raise ValueError(f"Недопустимый выходной файл {dest}")
        return dest
    except ValueError as exc:
        raise SystemExit(str(exc)) from exc
