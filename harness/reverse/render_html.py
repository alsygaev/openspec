"""Drift JSON → standalone HTML-отчёт (одна страница, без внешних зависимостей)."""

from __future__ import annotations

import argparse
import html
import json
from collections import Counter
from pathlib import Path

from review_paths import review_args, output_file
from typing import Any

VERDICT_RU = {
    "conflict": "требуется сверка",
    "doc-only": "только в документации",
    "code-only": "пробел в документации",
    "aligned": "совпадает",
    "unclear": "неясно",
}
VERDICT_ORDER = ("conflict", "doc-only", "code-only", "aligned", "unclear")
VERDICT_COLOR = {
    "conflict": "#d93f3f",
    "doc-only": "#c9860a",
    "code-only": "#2f7fd1",
    "aligned": "#2e9e5b",
    "unclear": "#7a7a7a",
}
FRESHNESS_RU = {
    "outdated": "документация устарела",
    "stale-or-missing-impl": "описано, реализации нет",
    "docs-gap": "пробел в документации",
    "current": "актуально",
    "unknown": "не определить",
}
FRESHNESS_FROM_VERDICT = {
    "conflict": "unknown",
    "doc-only": "stale-or-missing-impl",
    "code-only": "docs-gap",
    "aligned": "current",
    "unclear": "unknown",
}


def _esc(value: Any) -> str:
    return html.escape(str(value if value is not None else ""))


def _side(finding: dict[str, Any], key: str) -> tuple[str, str]:
    side = finding.get(key)
    if not isinstance(side, dict):
        return "", ""
    statement = str(side.get("statement") or "")
    value = side.get("value")
    if isinstance(value, dict) and value:
        pairs = ", ".join(f"{k}: {v}" for k, v in value.items())
        statement = f"{statement} ({pairs})".strip()
    source = side.get("source")
    src = ""
    if isinstance(source, dict):
        path = source.get("path") or ""
        line = source.get("line")
        page = source.get("page") or ""
        src = f"{path}:{line}" if line else (path or page)
    elif isinstance(source, str):
        src = source
    return statement, src


def _verdict(finding: dict[str, Any]) -> str:
    verdict = str(finding.get("verdict") or "unclear")
    return verdict if verdict in VERDICT_RU else "unclear"


def _finding_card(finding: dict[str, Any]) -> str:
    verdict = _verdict(finding)
    fresh = str(finding.get("freshness") or FRESHNESS_FROM_VERDICT[verdict])
    conf_stmt, conf_src = _side(finding, "doc")
    code_stmt, code_src = _side(finding, "code")
    title = finding.get("title") or finding.get("id") or "без названия"
    rows = [
        f'<div class="finding v-{verdict}">',
        '<div class="fhead">',
        f'<span class="badge" style="background:{VERDICT_COLOR[verdict]}">{_esc(VERDICT_RU[verdict])}</span>',
        f'<span class="ftitle">{_esc(title)}</span>',
        f'<span class="fresh">{_esc(FRESHNESS_RU.get(fresh, fresh))}</span>',
        "</div>",
        '<table class="sides">',
        "<tr><th>Документация</th>"
        f"<td>{_esc(conf_stmt) or '—'}</td>"
        f"<td class=\"src\">{_esc(conf_src)}</td></tr>",
        "<tr><th>Код</th>"
        f"<td>{_esc(code_stmt) or '—'}</td>"
        f"<td class=\"src\">{_esc(code_src)}</td></tr>",
        "</table>",
    ]
    if finding.get("recommendation"):
        rows.append(f'<div class="rec">Рекомендация: {_esc(finding["recommendation"])}</div>')
    rows.append("</div>")
    return "\n".join(rows)


def render_html(payload: dict[str, Any], title: str = "Отчёт о расхождениях") -> str:
    findings = [f for f in payload.get("findings") or [] if isinstance(f, dict)]
    counts = Counter(_verdict(f) for f in findings)
    fresh_counts = Counter(
        str(f.get("freshness") or FRESHNESS_FROM_VERDICT[_verdict(f)]) for f in findings
    )

    tiles = "".join(
        f'<div class="tile"><div class="tnum" style="color:{VERDICT_COLOR[v]}">{counts.get(v, 0)}</div>'
        f'<div class="tlbl">{_esc(VERDICT_RU[v])}</div></div>'
        for v in VERDICT_ORDER
    )
    fresh_rows = "".join(
        f"<tr><td>{_esc(FRESHNESS_RU.get(k, k))}</td><td class=\"num\">{fresh_counts.get(k, 0)}</td></tr>"
        for k in ("outdated", "stale-or-missing-impl", "docs-gap", "current", "unknown")
        if fresh_counts.get(k)
    )

    sections = []
    for capability in sorted({str(f.get("capability") or "unassigned") for f in findings}):
        group = [f for f in findings if str(f.get("capability") or "unassigned") == capability]
        group.sort(key=lambda f: VERDICT_ORDER.index(_verdict(f)))
        cards = "\n".join(_finding_card(f) for f in group)
        sections.append(
            f'<section><h2>{_esc(capability)} <span class="cnt">{len(group)}</span></h2>\n{cards}\n</section>'
        )

    body = "\n".join(sections) or '<p class="empty">Расхождений не найдено.</p>'
    return f"""<!DOCTYPE html>
<html lang="ru">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{_esc(title)}</title>
<style>
  :root {{ color-scheme: light; }}
  body {{ margin:0; padding:32px 28px 64px; font:15px/1.55 -apple-system,Segoe UI,Roboto,Arial,sans-serif;
         color:#22262b; background:#f6f7f9; }}
  h1 {{ font-size:26px; margin:0 0 6px; }}
  .lead {{ color:#5b636e; max-width:900px; margin-bottom:24px; }}
  .tiles {{ display:grid; grid-template-columns:repeat(auto-fit,minmax(150px,1fr)); gap:12px; margin-bottom:24px; }}
  .tile {{ background:#fff; border:1px solid #e3e6ea; border-radius:10px; padding:14px 16px; }}
  .tnum {{ font-size:28px; font-weight:700; line-height:1.1; }}
  .tlbl {{ font-size:13px; color:#5b636e; }}
  table {{ border-collapse:collapse; width:100%; background:#fff; }}
  .fresh-tbl {{ max-width:420px; border:1px solid #e3e6ea; border-radius:10px; overflow:hidden; margin-bottom:32px; }}
  .fresh-tbl td {{ padding:8px 14px; border-top:1px solid #eef0f3; }}
  .fresh-tbl td.num {{ text-align:right; font-weight:600; }}
  section {{ margin-bottom:30px; }}
  h2 {{ font-size:19px; margin:0 0 12px; }}
  .cnt {{ font-size:13px; font-weight:500; color:#8a929c; background:#e9ecf0; border-radius:20px; padding:2px 10px; }}
  .finding {{ background:#fff; border:1px solid #e3e6ea; border-left:4px solid #ccc; border-radius:10px;
              padding:14px 16px; margin-bottom:12px; }}
  .v-conflict {{ border-left-color:{VERDICT_COLOR['conflict']}; }}
  .v-doc-only {{ border-left-color:{VERDICT_COLOR['doc-only']}; }}
  .v-code-only {{ border-left-color:{VERDICT_COLOR['code-only']}; }}
  .v-aligned {{ border-left-color:{VERDICT_COLOR['aligned']}; }}
  .v-unclear {{ border-left-color:{VERDICT_COLOR['unclear']}; }}
  .fhead {{ display:flex; align-items:center; gap:10px; flex-wrap:wrap; margin-bottom:10px; }}
  .badge {{ color:#fff; font-size:12px; font-weight:600; border-radius:20px; padding:2px 10px; }}
  .ftitle {{ font-weight:600; }}
  .fresh {{ font-size:12px; color:#8a929c; margin-left:auto; }}
  .sides {{ width:100%; border-collapse:collapse; }}
  .sides th {{ text-align:left; font-size:12px; color:#8a929c; font-weight:600; width:120px;
               padding:4px 10px 4px 0; vertical-align:top; }}
  .sides td {{ padding:4px 10px 4px 0; vertical-align:top; }}
  .sides td.src {{ font:12px/1.4 ui-monospace,SFMono-Regular,Consolas,monospace; color:#6b7480; width:32%; word-break:break-all; }}
  .rec {{ margin-top:10px; padding-top:10px; border-top:1px dashed #e3e6ea; font-size:14px; color:#3d4550; }}
  .empty {{ color:#5b636e; }}
  @media (max-width:640px) {{
    .sides td.src {{ width:auto; }}
    .sides tr {{ display:block; }}
  }}
</style>
</head>
<body>
<h1>{_esc(title)}</h1>
<p class="lead">Сравнение документации и реализации. Причину расхождения нужно подтвердить. Всего наблюдений — <strong>{len(findings)}</strong>.</p>
<div class="tiles">{tiles}</div>
{f'<table class="fresh-tbl">{fresh_rows}</table>' if fresh_rows else ''}
{body}
</body>
</html>
"""


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Drift findings JSON → HTML-отчёт")
    parser.add_argument("--findings", default="artifacts/findings.json")
    parser.add_argument("--out", default="reports/drift.html")
    parser.add_argument("--title", default="Отчёт о расхождениях (drift)")
    args = review_args(parser, argv, local=("findings", "out"))

    data = json.loads(Path(args.findings).read_text(encoding="utf-8"))
    if isinstance(data, list):
        data = {"findings": data}
    out = output_file(args.review, args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(render_html(data, args.title), encoding="utf-8")
    count = len(data.get("findings") or [])
    print(f"OK: {count} findings → {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
