"""Узкий helper: Преобразование HTML-документации в текст."""

from __future__ import annotations

import argparse
import json
import re
from html import unescape
from pathlib import Path

from review_paths import review_args, output_file

SKIP_DIRS = {".git", "__pycache__", "node_modules"}

TAG_RE = re.compile(r"<[^>]+>", re.S)
SCRIPT_STYLE_RE = re.compile(
    r"<(script|style|noscript)[^>]*>.*?</\1>", re.I | re.S
)
TITLE_RE = re.compile(r"<title[^>]*>(.*?)</title>", re.I | re.S)
H1_RE = re.compile(r"<h1[^>]*>(.*?)</h1>", re.I | re.S)
WS_RE = re.compile(r"[ \t]+\n", re.M)
MULTI_NL = re.compile(r"\n{3,}")


def html_to_text(html: str) -> tuple[str, str]:
    title = ""
    m = TITLE_RE.search(html) or H1_RE.search(html)
    if m:
        title = TAG_RE.sub("", m.group(1))
        title = unescape(re.sub(r"\s+", " ", title)).strip()

    body = SCRIPT_STYLE_RE.sub(" ", html)
    # Keep some structure
    body = re.sub(r"<br\s*/?>", "\n", body, flags=re.I)
    body = re.sub(r"</p>", "\n\n", body, flags=re.I)
    body = re.sub(r"</(h[1-6]|li|tr)>", "\n", body, flags=re.I)
    body = re.sub(r"<li[^>]*>", "- ", body, flags=re.I)
    text = TAG_RE.sub(" ", body)
    text = unescape(text)
    text = WS_RE.sub("\n", text)
    text = re.sub(r"[ \t]{2,}", " ", text)
    text = MULTI_NL.sub("\n\n", text).strip()
    return title, text


def iter_html(root: Path) -> list[Path]:
    files: list[Path] = []
    for path in root.rglob("*"):
        if path.is_symlink() or not path.is_file():
            continue
        if any(p in SKIP_DIRS or p == "openspec" for p in path.relative_to(root).parts):
            continue
        if path.suffix.lower() in {".html", ".htm"}:
            files.append(path)
    return sorted(files)


def prepare(docs_root: Path, out_root: Path) -> dict:
    pages: list[dict] = []
    out_root.mkdir(parents=True, exist_ok=True)
    for src in iter_html(docs_root):
        rel = src.relative_to(docs_root)
        try:
            raw = src.read_text(encoding="utf-8", errors="ignore")
        except OSError:
            continue
        title, text = html_to_text(raw)
        dest = output_file(out_root, out_root / rel.with_name(rel.name + ".md"))
        dest.parent.mkdir(parents=True, exist_ok=True)
        header_title = title or src.stem
        dest.write_text(
            f"---\nsource_html: {rel.as_posix()}\ntitle: {json.dumps(header_title, ensure_ascii=False)}\n---\n\n"
            f"# {header_title}\n\n{text}\n",
            encoding="utf-8",
        )
        pages.append(
            {
                "html": rel.as_posix(),
                "md": rel.with_name(rel.name + ".md").as_posix(),
                "title": header_title,
            }
        )

    index = {"count": len(pages), "pages": pages}
    output_file(out_root, out_root / "index.json").write_text(
        json.dumps(index, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    return index


def is_fresh(docs_root: Path, out_root: Path) -> bool:
    """True если index.json новее всех HTML и count совпадает."""
    index_path = out_root / "index.json"
    if index_path.is_symlink() or not index_path.is_file():
        return False
    try:
        index = json.loads(index_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return False
    html_files = iter_html(docs_root)
    if {p.relative_to(docs_root).as_posix() for p in html_files} != {p["html"] for p in index["pages"]}:
        return False
    if not all((out_root / p["md"]).is_file() for p in index["pages"]):
        return False
    if index.get("count") != len(html_files):
        return False
    idx_mtime = index_path.stat().st_mtime
    for src in html_files:
        if src.stat().st_mtime > idx_mtime:
            return False
    return True


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="HTML-документация проекта → текст в artifacts/raw/docs"
    )
    parser.add_argument("--docs", default="docs", help="Папка с HTML-выгрузкой")
    parser.add_argument(
        "--out",
        default="artifacts/raw/docs",
        help="Куда писать очищенный markdown",
    )
    parser.add_argument(
        "--skip-if-fresh",
        action="store_true",
        help="Не перегонять, если index.json свежее всех HTML и count совпадает",
    )
    args = review_args(parser, argv, source=("docs",), local=("out",))

    docs_root = Path(args.docs)
    if not docs_root.is_dir():
        print(f"Нет каталога доки: {docs_root}")
        return 2

    out_root = Path(args.out)
    if args.skip_if_fresh and is_fresh(docs_root, out_root):
        index = json.loads((out_root / "index.json").read_text(encoding="utf-8"))
        print(f"SKIP prepare (fresh): {index.get('count', '?')} pages → {args.out}")
        return 0

    index = prepare(docs_root, out_root)
    print(f"OK: {index['count']} HTML → {args.out} (+ index.json)")
    if index["count"] == 0:
        md_count = len(list(docs_root.rglob("*.md")))
        if md_count:
            print(f"Замечание: HTML не найден, но есть {md_count} .md — можно читать Markdown напрямую.")
        else:
            print("Замечание: в папке нет .html/.htm — положите HTML-документацию сюда.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
