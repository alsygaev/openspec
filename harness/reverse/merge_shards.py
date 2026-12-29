"""Узкий helper: склейка JSON-шардов claims/findings → drift.md.

Только merge/de-dupe. Семантических вердиктов не выставляет.
"""

from __future__ import annotations

import argparse
import html
import json
from collections import Counter
from pathlib import Path

from review_paths import review_args, output_file
from typing import Any

from render_html import render_html


def load_json_shards(folder: Path, pattern: str) -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = []
    if not folder.is_dir():
        return items
    for path in sorted(folder.glob(pattern)):
        if path.is_symlink() or path.name.startswith("_"):
            continue
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            raise SystemExit(f"Нельзя прочитать {path}: {exc}") from exc
        if isinstance(data, list):
            for row in data:
                if isinstance(row, dict):
                    items.append(row)
        elif isinstance(data, dict):
            for key in ("claims", "findings", "evidence", "items"):
                if isinstance(data.get(key), list):
                    for row in data[key]:
                        if isinstance(row, dict):
                            row = dict(row)
                            row.setdefault("_shard", path.stem)
                            items.append(row)
                    break
            else:
                # single object file
                row = dict(data)
                row.setdefault("_shard", path.stem)
                items.append(row)
    return items


def dedupe_by_id(rows: list[dict[str, Any]], id_keys: tuple[str, ...] = ("id",)) -> list[dict[str, Any]]:
    seen: dict[str, dict[str, Any]] = {}
    out: list[dict[str, Any]] = []
    dup_n = 0
    for row in rows:
        rid = ""
        for k in id_keys:
            if row.get(k):
                rid = str(row[k])
                break
        if not rid:
            out.append(row)
            continue
        if rid not in seen:
            seen[rid] = row
            out.append(row)
            continue
        prev = seen[rid]
        # same id, different statement → keep both with suffix
        if {k: v for k, v in prev.items() if k != "_shard"} == {k: v for k, v in row.items() if k != "_shard"}:
            continue
        dup_n += 1
        clone = dict(row)
        clone["id"] = f"{rid}-dup{dup_n}"
        notes = clone.get("notes") or ""
        clone["notes"] = (notes + f" duplicate of {rid}").strip()
        out.append(clone)
    return out


def group_findings(findings: list[dict[str, Any]]) -> dict[str, list[dict[str, Any]]]:
    by_domain: dict[str, list[dict[str, Any]]] = {}
    for f in findings:
        domain = str(
            f.get("capability") or f.get("domain") or f.get("_shard") or "general"
        )
        by_domain.setdefault(domain, []).append(f)
    return by_domain


VERDICT_RU = {
    "aligned": "совпадает",
    "conflict": "конфликт — требуется сверка",
    "doc-only": "только в документации",
    "code-only": "только в коде — пробел в документации",
    "unclear": "неясно",
}

FRESHNESS_FROM_VERDICT = {
    "aligned": "current",
    "conflict": "unknown",
    "doc-only": "stale-or-missing-impl",
    "code-only": "docs-gap",
    "unclear": "unknown",
}

FRESHNESS_RU = {
    "current": "актуально",
    "outdated": "устарело в документации",
    "stale-or-missing-impl": "в документации есть, в коде нет",
    "docs-gap": "в коде есть, в документации нет",
    "unknown": "неясно",
}


def _side_blob(side: Any) -> tuple[str, str]:
    """Вернуть (statement, source_str) из doc/code стороны или legacy doc/code строк."""
    if side is None:
        return "", ""
    if isinstance(side, str):
        return side.strip(), ""
    if not isinstance(side, dict):
        return str(side), ""
    statement = str(side.get("statement") or side.get("text") or "").strip()
    src = side.get("source") or {}
    if isinstance(src, dict):
        path = src.get("path") or ""
        line = src.get("line")
        page = src.get("page") or ""
        bits = []
        if path:
            bits.append(f"{path}:{line}" if line else str(path))
        if page:
            bits.append(f"стр. {page}")
        return statement, ", ".join(bits)
    return statement, str(src) if src else ""


def _md_cell(value: Any) -> str:
    """Экранировать значение для ячейки md-таблицы (pipe, переводы строк, backslash)."""
    text = html.escape(str(value if value is not None else ""), quote=False)
    return (
        text.replace("\\", "\\\\")
        .replace("|", "\\|")
        .replace("\r\n", " ")
        .replace("\n", " ")
    )


def render_finding_card(f: dict[str, Any]) -> list[str]:
    verdict = str(f.get("verdict") or "unclear")
    label = VERDICT_RU.get(verdict, verdict)
    freshness = str(f.get("freshness") or FRESHNESS_FROM_VERDICT.get(verdict, "unknown"))
    fresh_ru = FRESHNESS_RU.get(freshness, freshness)
    title = _md_cell(f.get("title") or f.get("id") or "наблюдение")
    lines = [
        f"### [{label}] {title}",
        "",
        f"- **id:** `{f.get('id') or '—'}`",
        f"- **verdict:** `{verdict}` · **freshness:** {fresh_ru} (`{freshness}`)",
    ]
    if f.get("kind"):
        lines.append(f"- **kind:** `{f['kind']}`")

    conf_stmt, conf_src = _side_blob(f.get("doc"))
    code_stmt, code_src = _side_blob(f.get("code"))

    lines.append("")
    lines.append("| сторона | утверждение | источник |")
    lines.append("|--------|-------------|----------|")
    lines.append(
        f"| **Документация** | {_md_cell(conf_stmt) or '—'} | {_md_cell(conf_src) or '—'} |"
    )
    lines.append(f"| **Код** | {_md_cell(code_stmt) or '—'} | {_md_cell(code_src) or '—'} |")
    lines.append("")

    if f.get("recommendation"):
        lines.append(f"**Рекомендация:** {_md_cell(f['recommendation'])}")
        lines.append("")
    elif f.get("notes"):
        lines.append(f"**Заметки:** {_md_cell(f['notes'])}")
        lines.append("")

    if f.get("claim_ids") or f.get("evidence_ids"):
        if f.get("claim_ids"):
            lines.append(f"- claim_ids: {', '.join(map(str, f['claim_ids']))}")
        if f.get("evidence_ids"):
            lines.append(f"- evidence_ids: {', '.join(map(str, f['evidence_ids']))}")
        lines.append("")
    return lines


def render_drift(findings: list[dict[str, Any]]) -> str:
    counts = Counter(str(f.get("verdict") or "unclear") for f in findings)
    fresh_counts = Counter(
        str(f.get("freshness") or FRESHNESS_FROM_VERDICT.get(str(f.get("verdict") or "unclear"), "unknown"))
        for f in findings
    )
    lines = [
        "# Отчёт о расхождениях (drift)",
        "",
        "Сравнение документации и реализации. При расхождении проверьте, где требуется исправление.",
        "",
        "## Сводка по вердиктам",
        "",
        "| вердикт | смысл | число |",
        "|---------|-------|------:|",
    ]
    meanings = {
        "aligned": "совпадает",
        "conflict": "требуется сверка",
        "doc-only": "только в документации",
        "code-only": "пробел в документации",
        "unclear": "неясно",
    }
    for v in ("aligned", "conflict", "doc-only", "code-only", "unclear"):
        lines.append(f"| `{v}` | {meanings[v]} | {counts.get(v, 0)} |")
    lines.append(f"| **всего** | | **{len(findings)}** |")
    lines.append("")
    lines.append("## Сводка по актуальности доки")
    lines.append("")
    lines.append("| freshness | число |")
    lines.append("|-----------|------:|")
    for key in ("outdated", "stale-or-missing-impl", "docs-gap", "current", "unknown"):
        lines.append(f"| {FRESHNESS_RU.get(key, key)} (`{key}`) | {fresh_counts.get(key, 0)} |")
    lines.append("")

    by_domain = group_findings(findings)
    for domain in sorted(by_domain):
        lines.append(f"## Capability: `{domain}`")
        lines.append("")
        # conflict/outdated first for humans
        ordered = sorted(
            by_domain[domain],
            key=lambda x: (
                0
                if x.get("verdict") == "conflict"
                else 1
                if x.get("verdict") == "doc-only"
                else 2
                if x.get("verdict") == "code-only"
                else 3
                if x.get("verdict") == "unclear"
                else 4
            ),
        )
        for f in ordered:
            lines.extend(render_finding_card(f))
    return "\n".join(lines).rstrip() + "\n"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Merge claim/finding shards; write drift.md")
    parser.add_argument("--claims-dir", default="artifacts/claims")
    parser.add_argument("--findings-dir", default="artifacts/findings")
    parser.add_argument("--out-claims", default="artifacts/claims/_merged.json")
    parser.add_argument("--out-findings", default="artifacts/findings.json")
    parser.add_argument("--drift", default="reports/drift.md")
    parser.add_argument(
        "--drift-html",
        default="",
        help="Куда писать HTML-отчёт (по умолчанию рядом с --drift, .html)",
    )
    parser.add_argument(
        "--mode",
        choices=("all", "claims", "findings"),
        default="all",
        help="Что мержить",
    )
    args = review_args(parser, argv, local=("claims_dir", "findings_dir", "out_claims",
                                            "out_findings", "drift", "drift_html"))

    if args.mode in ("all", "claims"):
        claims = dedupe_by_id(load_json_shards(Path(args.claims_dir), "*.json"))
        out_c = output_file(args.review, args.out_claims)
        out_c.parent.mkdir(parents=True, exist_ok=True)
        out_c.write_text(
            json.dumps({"claims": claims, "count": len(claims)}, ensure_ascii=False, indent=2)
            + "\n",
            encoding="utf-8",
        )
        print(f"OK claims: {len(claims)} → {out_c}")

    if args.mode in ("all", "findings"):
        findings = dedupe_by_id(load_json_shards(Path(args.findings_dir), "*.json"))
        if not findings:
            raise SystemExit("Нет результатов сверки")
        out_f = output_file(args.review, args.out_findings)
        out_f.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            "findings": findings,
            "count": len(findings),
            "by_verdict": dict(Counter(str(f.get("verdict") or "unclear") for f in findings)),
        }
        out_f.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

        drift_path = output_file(args.review, args.drift)
        drift_path.parent.mkdir(parents=True, exist_ok=True)
        drift_path.write_text(render_drift(findings), encoding="utf-8")
        drift_json = output_file(args.review, drift_path.with_suffix(".json"))
        drift_json.write_text(
            json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )
        drift_html = output_file(args.review, args.drift_html or drift_path.with_suffix(".html"))
        drift_html.parent.mkdir(parents=True, exist_ok=True)
        drift_html.write_text(render_html(payload), encoding="utf-8")
        print(
            f"OK findings: {len(findings)} → {out_f}; drift → {drift_path} + {drift_json} + {drift_html}"
        )

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
