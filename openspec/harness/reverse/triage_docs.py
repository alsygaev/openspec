"""Узкий helper: triage страниц raw/docs + батчи для Claim Extractor.

Детерминированный отсев мусора (архив, шаблоны, пустые, дубликаты содержания)
без потери поведенческих страниц.
"""

from __future__ import annotations

import argparse
import json
import re
from pathlib import Path

from review_paths import PROJECT, review_args, output_file, safe_relative

SKIP_TITLE_RE = re.compile(
    r"(?i)\b("
    r"archive|archived|архив|черновик|draft|template|шаблон|"
    r"sandbox|песочница|todo|tbd|page\s*not\s*found|"
    r"untitled|без\s*названия"
    r")\b"
)
SKIP_PATH_RE = re.compile(
    r"(?i)(^|/)(archive|archived|архив|drafts?|templates?|шаблон|trash|_trash)(/|$)"
)
FRONTMATTER_TITLE = re.compile(r"(?im)^title:\s*(.+)$")
MIN_BODY_CHARS = 120

# Не путать деплой/слой с продуктовым доменом спек
FORBIDDEN_DOMAIN_HINTS = {
    "backend",
    "frontend",
    "front",
    "back",
    "api",
    "web",
    "app",
    "apps",
    "service",
    "services",
    "server",
    "client",
    "mobile",
    "infra",
    "common",
    "shared",
    "lib",
    "libs",
    "packages",
    "src",
    "general",
    "gateway",
    "bff",
    "monorepo",
}

REPO_LIKE_RE = re.compile(
    r"(?i)^(.+)-(service|svc|api|web|app|frontend|backend|ms|server|client)$"
)


def capability_hint(md_rel: str) -> str:
    """Продуктовый сегмент пути → id capability; не backend/frontend/имя репо."""
    parts = Path(md_rel).parts
    if len(parts) <= 1:
        return "unassigned"
    for part in parts[:-1]:
        key = part.lower().replace("_", "-")
        if key in FORBIDDEN_DOMAIN_HINTS:
            continue
        if REPO_LIKE_RE.match(key) or key.endswith("-service") or key.endswith("-svc"):
            continue
        return key
    return "unassigned"


def load_index(raw_root: Path) -> list[dict]:
    index_path = raw_root / "index.json"
    if index_path.is_file() and not index_path.is_symlink():
        data = json.loads(index_path.read_text(encoding="utf-8"))
        if isinstance(data, dict) and isinstance(data.get("pages"), list):
            return data["pages"]
    pages: list[dict] = []
    for path in sorted(raw_root.rglob("*.md")):
        if path.name == "index.json":
            continue
        rel = path.relative_to(raw_root).as_posix()
        pages.append({"md": rel, "title": path.stem, "html": ""})
    return pages


def page_title_and_body(raw_root: Path, md_rel: str) -> tuple[str, str]:
    path = raw_root / md_rel
    if path.is_symlink() or not path.resolve().is_relative_to(raw_root.resolve()) or not path.is_file():
        return "", ""
    text = path.read_text(encoding="utf-8", errors="ignore")
    title = ""
    m = FRONTMATTER_TITLE.search(text)
    if m:
        title = m.group(1).strip().strip('"').strip("'")
    body = text
    if text.startswith("---"):
        end = text.find("\n---", 3)
        if end != -1:
            body = text[end + 4 :]
    return title, body.strip()


def reason_skip(md_rel: str, title: str, body: str) -> str | None:
    if SKIP_PATH_RE.search(md_rel):
        return "path_archive_or_template"
    if title and SKIP_TITLE_RE.search(title):
        return "title_noise"
    if len(body) < MIN_BODY_CHARS:
        return "too_short"
    return None


def triage(raw_root: Path, batch_size: int) -> dict:
    pages = load_index(raw_root)
    kept: list[dict] = []
    skipped: list[dict] = []
    seen_titles: dict[str, str] = {}

    for page in pages:
        md = page.get("md") or ""
        title_idx = (page.get("title") or "").strip()
        title, body = page_title_and_body(raw_root, md)
        title = title or title_idx or Path(md).stem
        why = reason_skip(md, title, body)
        entry = {
            "path": md,
            "title": title,
            "source_html": page.get("html") or "",
        }
        if why:
            skipped.append({**entry, "reason": why})
            continue
        key = title + "\n" + body
        if key and key in seen_titles:
            skipped.append({**entry, "reason": f"duplicate_content:{seen_titles[key]}"})
            continue
        if key:
            seen_titles[key] = md
        kept.append({**entry, "capability": capability_hint(md)})

    batches: list[dict] = []
    for i in range(0, len(kept), batch_size):
        chunk = kept[i : i + batch_size]
        batches.append(
            {
                "id": f"batch-{len(batches) + 1:03d}",
                "paths": [p["path"] for p in chunk],
            }
        )

    return {
        "docs_text_root": str(raw_root).replace("\\", "/"),
        "page_batch_size": batch_size,
        "kept_count": len(kept),
        "skipped_count": len(skipped),
        "pages": kept,
        "skipped": skipped,
        "batches": batches,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Triage raw/docs → batches + skip list")
    parser.add_argument("--raw", help="Каталог Markdown от корня проекта")
    parser.add_argument("--out", default="artifacts/triage.json")
    parser.add_argument("--manifest", default="artifacts/pages.json")
    parser.add_argument("--batch-size", type=int, default=12)
    args = review_args(parser, argv, source=("raw",), local=("out", "manifest"))

    if args.batch_size < 1:
        parser.error("--batch-size должен быть больше нуля")
    try:
        raw_root = args.raw or safe_relative(args.review, "artifacts/raw/docs")
    except ValueError as exc:
        parser.error(str(exc))
    if not raw_root.is_dir():
        print(f"Нет raw/docs: {raw_root}")
        return 2

    result = triage(raw_root, args.batch_size)
    result["docs_text_root"] = raw_root.relative_to(PROJECT).as_posix()
    out = output_file(args.review, args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    manifest = {
        "pages": result["pages"],
        "batches": result["batches"],
        "page_batch_size": result["page_batch_size"],
        "docs_text_root": result["docs_text_root"],
        "triage": args.out.relative_to(PROJECT).as_posix(),
        "skipped_count": result["skipped_count"],
    }
    man = output_file(args.review, args.manifest)
    man.parent.mkdir(parents=True, exist_ok=True)
    man.write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    print(
        f"OK: kept={result['kept_count']} skipped={result['skipped_count']} "
        f"batches={len(result['batches'])} → {out} + {man}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
