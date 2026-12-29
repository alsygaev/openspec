"""Structural checks for the harness convention, in addition to OpenSpec validation."""
from __future__ import annotations

import re
from pathlib import Path

from detect import catalog, safe_relative, spec_dir

ID = r"[a-z0-9]+(?:-[a-z0-9]+)*"
CAP = rf"{ID}(?:/{ID})*"
PLACEHOLDER = re.compile(r"\b(?:TBD|TODO|FIXME|XXX)\b|\{\{[^}]+\}\}|<(?:name|id|change|capability|text|title)>|^\s*(?:…|\.\.\.)\s*$", re.I)
DELTA = {f"{op} Requirements" for op in ("ADDED", "MODIFIED", "REMOVED", "RENAMED")}
STEP = re.compile(r"^- \*\*(GIVEN|WHEN|THEN|AND)\*\*[ \t]+(\S.*)$", re.M)
PAIR = re.compile(r"- FROM: `### Requirement: ([^`\n]+)`\s*\n- TO: `### Requirement: ([^`\n]+)`")
TASK = re.compile(r"^- \[([ xX])\] (\d+\.\d+(?:\.\d+)*)[ \t]+(\S.*)$", re.M)


def split(text: str, level: int):
    matches = list(re.finditer(r"^" + "#" * level + r"[ \t]+([^\n]+)$", text, re.M))
    return [(m[1].strip(), text[m.end():matches[i+1].start() if i+1 < len(matches) else None].strip())
            for i, m in enumerate(matches)]


def read(path: Path, errors: list[str]):
    if path.is_symlink() or not path.is_file():
        errors.append(f"{path}: файл отсутствует или ссылка")
        return ""
    text = path.read_text(encoding="utf-8-sig").strip()
    if not text:
        errors.append(f"{path}: пустой файл")
    if re.search(r"^\s*(```|~~~)|<!--", text, re.M) or PLACEHOLDER.search(text):
        errors.append(f"{path}: есть заглушка, комментарий или блок кода")
    return text


def sections(text, required, label, errors):
    result = {}
    for header, body in split(text, 2):
        if header in result:
            errors.append(f"{label}: повтор раздела {header}")
        result[header] = body
    for name in required:
        if not result.get(name):
            errors.append(f"{label}: отсутствует или пуст раздел {name}")
    return result


def requirements(text):
    return {h.removeprefix("Requirement: "): {name[10:] for name, _ in split(body, 4)
                                              if name.startswith("Scenario: ")}
            for h, body in split(text, 3) if h.startswith("Requirement: ")}


def validate_spec(text, cap, errors, *, delta=False, baseline=None):
    """Return mapping (requirement, scenario) -> allowed verification cases."""
    needed = [] if delta else ["Purpose", "Requirements"]
    parts = sections(text, needed, cap, errors)
    if not delta or baseline is None:
        if len(parts.get("Purpose", "")) < 50:
            errors.append(f"{cap}: Purpose должен содержать минимум 50 символов")
    elif "Purpose" in parts:
        errors.append(f"{cap}: Purpose допускается в дельте только новой возможности")
    first = re.split(r"^## ", text, maxsplit=1, flags=re.M)[0]
    if re.search(r"^### Requirement:|^#### Scenario:", first, re.M):
        errors.append(f"{cap}: блок вне раздела")
    if not delta and not re.search(r"^# .+ Specification$", text, re.M):
        errors.append(f"{cap}: нужен заголовок # Name Specification")
    ops = parts.keys() & DELTA
    if delta and ("Requirements" in parts or not ops):
        errors.append(f"{cap}: нужны секции операций дельты")
    if not delta and ops:
        errors.append(f"{cap}: операции дельты в основной спецификации")
    existing = requirements(baseline or "")
    renames = {}
    traces = {}
    seen = set()
    rename = "RENAMED Requirements"
    if delta and rename in parts:
        pairs = PAIR.findall(parts[rename])
        if not pairs or PAIR.sub("", parts[rename]).strip():
            errors.append(f"{cap}: нужны пары FROM/TO по шаблону")
        for old, new in pairs:
            if old not in existing or new in existing or new in renames or old in renames.values():
                errors.append(f"{cap}: неверное переименование {old} → {new}")
            renames[new] = old
            traces[new, "RENAMED"] = {"rename"}
    for op, content in parts.items():
        if op == rename:
            continue
        if op not in (DELTA if delta else {"Requirements"}):
            if re.search(r"^### Requirement:|^#### Scenario:|^## ", content, re.M) or op.endswith("Requirements"):
                errors.append(f"{cap}: требование вне допустимого раздела {op}")
            continue
        if not content.startswith("### Requirement: "):
            errors.append(f"{cap}: {op} должен начинаться с ### Requirement: Name")
        for header, body in split(content, 3):
            title = header.removeprefix("Requirement: ").strip()
            label = f"{cap} / {title}"
            if not header.startswith("Requirement: ") or not title or title in seen:
                errors.append(f"{label}: неверный или повторный заголовок требования")
            seen.add(title)
            if delta:
                old = renames.get(title, title)
                if title in renames.values() or (title in renames and op != "MODIFIED Requirements"):
                    errors.append(f"{label}: операция противоречит RENAMED")
                if (old in existing) == (op == "ADDED Requirements"):
                    errors.append(f"{label}: {op} противоречит основной спецификации")
            if op == "REMOVED Requirements":
                for field in ("Reason", "Migration"):
                    if not re.search(rf"^\*\*{field}\*\*:[ \t]+\S", body, re.M):
                        errors.append(f"{label}: требуется {field}")
                traces[title, "REMOVED"] = {"migration"}
                continue
            desc = re.split(r"^#### ", body, maxsplit=1, flags=re.M)[0].strip()
            if not re.search(r"\b(SHALL|MUST)\b\s+\S", desc):
                errors.append(f"{label}: требуется SHALL или MUST в тексте обязательства")
            if op != "MODIFIED Requirements" and len(desc) > 500:
                errors.append(f"{label}: текст обязательства длиннее 500 символов")
            scenarios = split(body, 4)
            names = set()
            if not scenarios:
                errors.append(f"{label}: требуется хотя бы один сценарий")
            for h, steps in scenarios:
                name = h.removeprefix("Scenario: ").strip()
                if not h.startswith("Scenario: ") or not name or name in names:
                    errors.append(f"{label}: неверный или повторный сценарий {h}")
                names.add(name)
                kinds = " ".join(s[0] for s in STEP.findall(steps))
                if not re.fullmatch(r"(?:GIVEN (?:AND )*)?WHEN (?:AND )*THEN(?: AND)*", kinds):
                    errors.append(f"{label} / {name}: проверьте порядок и содержание WHEN → THEN")
                if any(not STEP.fullmatch(line) for line in steps.splitlines() if line.strip()):
                    errors.append(f"{label} / {name}: ожидаются только шаги формата - **WHEN** текст")
                traces[title, name] = {"normal", "edge", "error"}
            if op == "MODIFIED Requirements":
                missing = existing.get(renames.get(title, title), set()) - names
                if missing:
                    errors.append(f"{label}: потеряны сценарии {sorted(missing)}")
    if not traces:
        errors.append(f"{cap}: нет проверяемых требований или операций")
    return traces


def check_spec(path: Path) -> list[str]:
    errors = []
    validate_spec(read(path, errors), path.parent.name, errors)
    return errors


def verify_matrix(table, traces, active, tasks, errors):
    covered, profiles, cases = set(), set(), set()
    rows = [s.strip("|").split("|") for s in table.splitlines() if s.startswith("|")]
    if (len(rows) < 3 or [s.strip() for s in rows[0]] != "Capability Requirement Scenario Case Profile Task Check".split()
            or len(rows[1]) != 7 or not all(re.fullmatch(r":?-{3,}:?", c.strip()) for c in rows[1])):
        errors.append("Verification: нужна таблица из семи столбцов по шаблону")
    for n, row in enumerate(rows[2:], 1):
        values = [c.strip().strip("`") for c in row]
        if len(values) != 7 or not all(values):
            errors.append(f"Verification, строка {n}: ожидается семь непустых полей")
            continue
        cap, req, scenario, kind, profile, task, check = values
        key = (cap, req, scenario)
        if key not in traces or kind not in traces[key]:
            errors.append(f"Verification, строка {n}: неизвестный сценарий или Case {key} {kind}")
        if profile not in active or task not in tasks:
            errors.append(f"Verification, строка {n}: неизвестный профиль или задача {profile} / {task}")
        if check.lower() in {"ok", "pass", "yes", "test", "-", "проверить"}:
            errors.append(f"Verification, строка {n}: укажите наблюдаемую проверку")
        covered.add(key)
        profiles.add(profile)
        cases.add(kind)
    for key in sorted(traces.keys() - covered):
        errors.append(f"Нет проверки для {' / '.join(key)}")
    for key in sorted(active - {"core"} - profiles):
        errors.append(f"Нет проверки профиля {key}")
    if cases & {"normal", "edge", "error"} and not cases & {"edge", "error"}:
        if not re.search(r"^Edge waiver:[ \t]+\S.{10,}", table, re.M):
            errors.append("Нет edge/error сценария или обоснования Edge waiver")


def check_change(root, name, complete=False, expect=()):
    if not re.fullmatch(ID, name) or name == "archive":
        raise ValueError("Недопустимый идентификатор изменения")
    data, _ = catalog(root)
    home = spec_dir(root)
    base = safe_relative(home, f"changes/{name}")
    errors = []
    proposal = sections(read(base / "proposal.md", errors),
                        ["Why", "What Changes", "Non-goals", "Capabilities", "Impact"], "proposal", errors)
    design = sections(read(base / "design.md", errors),
                      ["Context", "Architecture", "Decisions", "Risks / Trade-offs", "Verification"], "design", errors)
    task_text = read(base / "tasks.md", errors)
    tasks = set()
    for box, num, _ in TASK.findall(task_text):
        if num in tasks:
            errors.append(f"Повтор номера задачи {num}")
        tasks.add(num)
        if complete and box == " ":
            errors.append(f"Открыта задача {num}")
    if not tasks or any(not TASK.fullmatch(line) for line in task_text.splitlines()
                        if re.match(r"^\s*[-+*]\s*\[", line)):
        errors.append("Нужны нумерованные задачи формата - [ ] 1.1 текст")
    architecture = design.get("Architecture", "")
    topologies = re.findall(r"^Topology: `([a-z-]+)`[ \t]+\S", architecture, re.M)
    if len(topologies) != 1 or topologies[0] not in data["topologies"]:
        errors.append("Architecture: укажите одну Topology с основанием")
    if any(not re.match(r"^- `[a-z][a-z0-9-]*`[ \t]+\S", line)
           for line in architecture.splitlines() if line.startswith("- `")):
        errors.append("Architecture: проверьте имена и обоснования профилей")
    active = {"core"} | set(re.findall(r"^- `([a-z0-9-]+)`[ \t]+\S", architecture, re.M))
    for k in sorted((set(expect) - active) | (active - data["profiles"].keys())):
        errors.append(f"Профиль {k} отсутствует в Architecture или в каталоге")
    cap_names = re.findall(r"^- `([^`]+)`", proposal.get("Capabilities", ""), re.M)
    if len(set(cap_names)) != len(cap_names):
        errors.append("Повтор capability в proposal")
    specs = safe_relative(base, "specs")
    deltas = sorted(specs.rglob("spec.md"))
    for extra in sorted(set(specs.rglob("*.md")) - set(deltas)):
        errors.append(f"Дополнительный Markdown внутри дерева дельт: {extra.name}")
    found = set()
    traces = {}
    for path in deltas:
        cap = path.parent.relative_to(specs).as_posix()
        if not re.fullmatch(CAP, cap):
            errors.append(f"Некорректный путь capability {cap}")
            continue
        found.add(cap)
        current = safe_relative(home, f"specs/{cap}/spec.md")
        main = current.read_text(encoding="utf-8-sig") if current.is_file() else None
        refs = validate_spec(read(path, errors), cap, errors, delta=True, baseline=main)
        traces.update({(cap, *key): value for key, value in refs.items()})
    if found != set(cap_names):
        errors.append(f"Список Capabilities и дельты различаются: {sorted(found ^ set(cap_names))}")
    metadata = safe_relative(base, ".openspec.yaml")
    skip = metadata.exists() and re.search(r"^skip_specs:[ \t]+true\s*(?:#.*)?$",
                                          metadata.read_text(encoding="utf-8"), re.M)
    if not deltas:
        if not skip:
            errors.append("Нет дельт. Для работы без изменения поведения требуется skip_specs: true")
    else:
        if skip:
            errors.append("Есть дельты при skip_specs: true")
        verify_matrix(design.get("Verification", ""), traces, active, tasks, errors)
    return errors
