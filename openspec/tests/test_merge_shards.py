"""Регрессионные проверки. Запуск через python3 openspec/tests/test_merge_shards.py."""

from __future__ import annotations

from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "harness/reverse"))



from merge_shards import _md_cell, dedupe_by_id, render_drift  # noqa: E402
from render_html import render_html  # noqa: E402


def _finding(**overrides):
    base = {
        "id": "smoke-1",
        "capability": "orders",
        "title": "Pipe | test",
        "verdict": "conflict",
        "kind": "behavior",
        "doc": {
            "statement": "statement с | пайпом\nи переводом строки",
            "value": {},
            "source": {"path": "docs/a.md", "page": "3"},
        },
        "code": {
            "statement": "POST /orders | x",
            "value": {},
            "source": {"path": "src/orders.py", "line": 12},
        },
        "claim_ids": ["c1"],
        "evidence_ids": ["e1"],
        "recommendation": "обновить доку",
    }
    base.update(overrides)
    return base


def test_md_cell_escapes_pipes_and_newlines() -> None:
    cell = _md_cell("a | b\nc")
    assert "|" not in cell.replace("\\|", "")
    assert "\n" not in cell
    assert "\\|" in cell


def test_drift_table_stays_intact_with_hostile_content() -> None:
    md = render_drift([_finding()])
    row = next(line for line in md.splitlines() if line.startswith("| **Документация**"))
    # строка таблицы должна остаться одной строкой с ровно 4 разделителями колонок
    assert row.count("|") == 5, row
    assert "\n" not in row


def test_drift_markdown_pipe_in_source_cell() -> None:
    md = render_drift([
        _finding(code={"statement": "x", "value": {}, "source": {"path": "a|b.py", "line": 1}}),
    ])
    code_row = next(line for line in md.splitlines() if line.startswith("| **Код**"))
    assert "a\\|b.py" in code_row


def test_render_html_escapes_untrusted_statements() -> None:
    html = render_html({
        "findings": [_finding(
            doc={"statement": "<script>alert('x')</script>", "value": {}, "source": {}},
        )],
    })
    assert "<script>alert" not in html
    assert "&lt;script&gt;" in html


def test_dedupe_suffixes_conflicting_duplicates() -> None:
    a = {"id": "f1", "statement": "one"}
    b = {"id": "f1", "statement": "two"}
    out = dedupe_by_id([a, dict(b)])
    assert len(out) == 2
    assert out[0]["id"] == "f1"
    assert out[1]["id"] == "f1-dup1"
    assert out[1]["notes"].endswith("duplicate of f1")


def _run_standalone() -> int:
    checks = [
        ("md_cell", test_md_cell_escapes_pipes_and_newlines),
        ("drift-table", test_drift_table_stays_intact_with_hostile_content),
        ("drift-source-pipe", test_drift_markdown_pipe_in_source_cell),
        ("html-escape", test_render_html_escapes_untrusted_statements),
        ("dedupe", test_dedupe_suffixes_conflicting_duplicates),
    ]
    failed = 0
    for name, fn in checks:
        try:
            fn()
        except AssertionError as exc:
            failed += 1
            print(f"FAIL {name}: {exc}")
        else:
            print(f"OK   {name}")
    print(f"\n{'Все проверки прошли' if not failed else f'Падений: {failed}'}")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(_run_standalone())
