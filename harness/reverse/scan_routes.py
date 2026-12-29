"""Узкий helper: вытащить HTTP-эндпоинты и обработчики из кода разных языков в JSON.

Мультиязычный обход кода даёт кандидатов для ручной проверки. Для каждого
распространённого языка есть явный детектор; для остальных — универсальный best-effort
по сигнатурам вызова маршрутизатора. Evidence Extractor и остальные агенты читают
`openspec/review/<id>/artifacts/evidence/_routes_scan.json` и не зависят от языка.

Поддерживаемые языки и фреймворки:
- C# / .NET (ASP.NET Core, WCF-Light, EventReceivers, CQRS-команды, конвенциональные action).
- Java (Spring `@RequestMapping`/`@GetMapping`…, JAX-RS `@Path`/`@GET`…).
- Python (FastAPI/Starlette, Flask, Django URL-паттерны).
- JS/TS (Express/Nest-подобные) и Go (HandleFunc / роутеры).
- Остальные языки (Ruby/PHP и др.) — универсальный детектор по паттернам маршрутизации.

Использование:
    python3 openspec/harness/reverse/scan_routes.py --review first-pass --code .
"""

from __future__ import annotations

import argparse
import json
import os
import re
from pathlib import Path

from review_paths import PROJECT, review_args, output_file

# Служебные каталоги инструментов/VCS и рабочие каталоги самого скилла.
# Продуктовые каталоги (docs/, tools/, Templates/ и т.п.) НЕ исключаются:
# в них может лежать реальный код с роутами.
SKIP_DIRS = {
    "node_modules",
    "venv",
    "__pycache__",
    "bin",
    "obj",
    "dist",
    "build",
    "target",
    "vendor",
    # Все результаты и инструменты находятся под одним корнем.
    "openspec",
}

# Язык определяется по расширению файла.
CS_EXT = {".cs"}
JAVA_EXT = {".java"}
PY_EXT = {".py"}
JS_TS_EXT = {".js", ".jsx", ".ts", ".tsx"}
GO_EXT = {".go"}
# Прочие языки, где маршрутизация похожа на `->get('/x')`, `get '/x'` и т.п.
UNIVERSAL_EXT = {".rb", ".php", ".kt", ".kts", ".scala", ".groovy", ".swift"}

# ---------------------------------------------------------------------------
# C# / .NET
# ---------------------------------------------------------------------------

# HTTP-глаголы в ASP.NET Core
HTTP_VERB_RE = re.compile(
    r"\[(HttpGet|HttpPost|HttpPut|HttpDelete|HttpPatch|HttpHead|HttpOptions)\b([^\]]*)\]", re.I
)
ROUTE_ATTR_RE = re.compile(r'\[Route\(\s*"([^"]+)"\s*\)\s*[^\]]*\]', re.I)

# Объявление контроллера
CLASS_CONTROLLER_RE = re.compile(
    r"^\s*public\s+(?:sealed\s+|abstract\s+|partial\s+)?class\s+(\w+Controller)\b",
    re.I,
)

# Метод: `public ... SomeName(` / `internal...` / `protected...`
METHOD_SIG_RE = re.compile(
    r"^\s*(?:public|internal|private|protected)\s+(?:static\s+|virtual\s+|override\s+|async\s+|sealed\s+)?"
    r"(?:[A-Za-z_][\w<>.,?\[\] ]*?\s+)?(\w+)\s*\(",
    re.I,
)

# WCF-Light: интерфейс контракта
SERVICE_ENDPOINT_RE = re.compile(r'\[ServiceEndpoint\(\s*"([^"]+)"\s*\)\s*[^\]]*\]', re.I)
SERVICE_OPERATION_RE = re.compile(r'\[ServiceOperation\(\s*Name\s*=\s*"([^"]+)"\s*\)\s*[^\]]*\]', re.I)
SERVICE_INTERFACE_RE = re.compile(
    r"^\s*public\s+interface\s+(\w+)\b", re.I
)

# EventReceiver
EVENT_RECEIVER_RE = re.compile(
    r"class\s+(\w+)\s*:\s*ItemEventReceiver\b", re.I
)
EVENT_RECEIVER_EXECUTE_RE = re.compile(
    r"public\s+override\s+void\s+Execute\s*\(\s*ItemEventContext\b", re.I
)

# CQRS-команды
COMMAND_CLASS_RE = re.compile(
    r"class\s+(\w+(?:Command|Query|Request))\b", re.I
)
COMMAND_HANDLER_RE = re.compile(
    r"class\s+(\w+)\s*:\s*(?:CommandHandlerAsync?<|IRequestHandler<|IAsyncRequestHandler<|NotificationHandler<)", re.I
)

# ---------------------------------------------------------------------------
# Java (Spring + JAX-RS)
# ---------------------------------------------------------------------------

# Spring: аннотации методов HTTP-глаголов (путь позиционный либо value=/"path=").
JAVA_SPRING_VERB_RE = re.compile(
    r"@(GetMapping|PostMapping|PutMapping|DeleteMapping|PatchMapping)\s*\(\s*"
    r"(?:(?:value|path)\s*=\s*)?[\"']([^\"']+)[\"']",
    re.I | re.M,
)
# Spring: verb-аннотации без пути (`@PostMapping` на строке) — метод по умолчанию.
JAVA_SPRING_VERB_BARE_RE = re.compile(
    r"@(GetMapping|PostMapping|PutMapping|DeleteMapping|PatchMapping)\s*(?:\(\s*\))?",
    re.I,
)
# Spring: @RequestMapping на классе или методе (путь + опционально method).
JAVA_REQUEST_MAPPING_RE = re.compile(
    r"@RequestMapping\s*\((?P<args>[^)]*)\)", re.I
)
JAVA_REQUEST_MAPPING_PATH = re.compile(
    r"""(?:(?:value|path)\s*=\s*)?[\"'](?P<path>[^\"']+)[\"']""", re.I
)
JAVA_REQUEST_MAPPING_METHOD = re.compile(
    r"method\s*=\s*RequestMethod\.(?P<verb>[A-Z]+)", re.I
)
# Контроллер/компонент уровня класса.
JAVA_REST_CONTROLLER_RE = re.compile(
    r"@(?:RestController|Controller)\b", re.I
)

# JAX-RS: @Path на классе/методе + @GET/@POST/...
JAX_RS_PATH_RE = re.compile(r"@Path\(\s*[\"'](?P<path>[^\"']+)[\"']\s*\)", re.I)
JAX_RS_VERB_RE = re.compile(r"@(GET|POST|PUT|DELETE|PATCH|HEAD|OPTIONS)\b", re.I)

# Простой метод в Java (public или нет — интерфейсы JAX-RS ресурсов бывают без модификатора).
JAVA_METHOD_RE = re.compile(
    r"^\s*(?:public|protected|private)?\s*(?:static\s+|final\s+|abstract\s+|default\s+|synchronized\s+)*"
    r"(?:[A-Za-z_][\w<>.,?\[\] ]*?\s+)?(\w+)\s*\(",
    re.I,
)
# Объявление класса/enum/interface (без аннотаций).
JAVA_TYPE_DECL_RE = re.compile(
    r"^\s*(?:public|protected|private|abstract|final|sealed)?\s*"
    r"(?:class|interface|enum|@interface)\s+[\w]+",
    re.I,
)

# ---------------------------------------------------------------------------
# Python (FastAPI/Flask/Django)
# ---------------------------------------------------------------------------

# FastAPI / Starlette: `@app.get("/x")`, `@router.post("/x")`, `@api_router.delete(...)`.
PY_FASTAPI_RE = re.compile(
    r"""@(?P<router>[A-Za-z_]\w*)\.(?P<verb>get|post|put|patch|delete|options|head)\(\s*['"](?P<path>[^'"]+)['"]""",
    re.I,
)
# Flask / Blueprint: `@app.route("/x", methods=["POST"])`.
PY_FLASK_RE = re.compile(
    r"""@(?P<router>[A-Za-z_]\w*)\.route\(\s*['"](?P<path>[^'"]+)['"]""",
    re.I,
)
PY_FLASK_METHODS_RE = re.compile(
    r"methods\s*=\s*\[[^\]]*['\"](?P<method>GET|POST|PUT|PATCH|DELETE)['\"]", re.I
)
# Django URL-паттерны: `path("admin/", ...)`, `re_path(r"^x$", ...)`, `url(r"^x$", ...)`.
PY_DJANGO_RE = re.compile(
    r"""(?:re_path|path|url)\(\s*(?:r['"]|['"])(?P<path>[^'"]+)(?:['"])""",
    re.I,
)

# ---------------------------------------------------------------------------
# JS/TS (Express/Nest-подобные) и Go
# ---------------------------------------------------------------------------

JS_TS_ROUTE_RE = re.compile(
    r"""(?<!\w)(?P<router>[A-Za-z_]\w*)\s*\.\s*(?P<verb>get|post|put|patch|delete|head|options)\(\s*['"`](?P<path>[^'"`]+)['"`]""",
    re.I,
)
NEST_VERB_RE = re.compile(r"@(Get|Post|Put|Patch|Delete|Head|Options)\(\s*['\"]([^'\"]*)['\"]\s*\)", re.I)

# Go: `http.HandleFunc("/x", ...)`, роутеры: `r.GET("/x", ...)`, `r.HandleFunc("/x", ...)`.
GO_HANDLE_RE = re.compile(
    r"""(?P<router>[A-Za-z_]\w*)\.(?P<verb>HandleFunc|GET|POST|PUT|PATCH|DELETE|HEAD|OPTIONS)\(\s*['"`](?P<path>[^'"`]+)['"`]""",
    re.I,
)

# ---------------------------------------------------------------------------
# Универсальный fallback (Ruby/PHP и др.)
# ---------------------------------------------------------------------------

# `->get('/x')`, `->post('/x')`, `$router->get('/x')` — PHP/Rails-подобные роутеры.
UNIVERSAL_ARROW_RE = re.compile(
    r"""\w*\s*->\s*(?P<verb>get|post|put|patch|delete|options|head)\s*\(\s*['"](?P<path>[^'"]+)['"]""",
    re.I,
)
# Rails-стиль: `get '/path', to: ...`, `post 'path', controller:`.
UNIVERSAL_RAILS_RE = re.compile(
    r"""(?m)^\s*(?P<verb>get|post|put|patch|delete|options|head)\s*(?:\[)?['"](?P<path>[^'"]+)['"]""",
    re.I,
)


def _clean_path(p: str) -> str:
    """Убрать повторяющиеся слеши, {*pathInfo}, {id} оставить как параметры."""
    p = re.sub(r"/{2,}", "/", p)
    p = p.rstrip("/") or "/"
    return p


def _append(evidence: list[dict], seen: set[str], row: dict) -> None:
    """Добавить evidence с дедупликацией по ключу statement+source:path."""
    key = row.get("key") or f"{row['fields']['method']} {row['fields']['path']}"
    source = row["source"]
    key = f"{source['path']}:{source.get('line', 0)}:{key}"
    row["id"] = f"{row['id']}@{source['path']}:{source.get('line', 0)}"
    if key in seen:
        return
    seen.add(key)
    evidence.append(row)


def iter_files(root: Path) -> list[Path]:
    """Все не-мета файлы поддерживаемых расширений."""
    files: list[Path] = []
    extensions = CS_EXT | JAVA_EXT | PY_EXT | JS_TS_EXT | GO_EXT | UNIVERSAL_EXT
    for parent, dirs, names in os.walk(root):
        dirs[:] = sorted(d for d in dirs if not d.startswith(".") and d not in SKIP_DIRS
                          and not (Path(parent) / d).is_symlink())
        for name in sorted(names):
            path = Path(parent) / name
            if (path.suffix.lower() in extensions and not path.is_symlink() and path.is_file()
                    and not name.startswith((".env", "credentials.", "secrets."))):
                files.append(path)
    return files


# ---------------------------------------------------------------------------
# C#: детекторы
# ---------------------------------------------------------------------------


def _scan_controller(text: str, rel: str, evidence: list[dict], seen: set[str]) -> None:
    """ASP.NET Core контроллеры и конвенциональные action."""
    lines = text.splitlines()

    current_class = None
    class_route = None
    pending_verb = None
    pending_method_route = None
    in_method = False
    brace_depth = 0

    i = 0
    n = len(lines)
    while i < n:
        line = lines[i].strip()

        cm = CLASS_CONTROLLER_RE.match(line)
        if cm:
            current_class = cm.group(1)
            class_route = None
            pending_verb = None
            pending_method_route = None
            in_method = False
            brace_depth = 0
            j = i - 1
            while j >= 0:
                sj = lines[j].strip()
                if not sj or sj.startswith("//") or sj.startswith("///"):
                    j -= 1
                    continue
                rm = ROUTE_ATTR_RE.search(sj)
                if rm:
                    class_route = rm.group(1).strip()
                    break
                if sj.startswith("["):
                    j -= 1
                    continue
                break
            i += 1
            continue

        if current_class is None:
            i += 1
            continue

        hm = HTTP_VERB_RE.search(line)
        if hm:
            pending_verb = hm.group(1).upper().removeprefix("HTTP")
            template = re.search(r'"([^"]*)"', hm.group(2))
            if template:
                pending_method_route = template[1]
        rm = ROUTE_ATTR_RE.search(line)
        if rm:
            pending_method_route = rm.group(1).strip()

        ms = METHOD_SIG_RE.match(line)
        if ms:
            method_name = ms.group(1)
            in_method = True
            verb = pending_verb
            mroute = pending_method_route
            if verb or mroute:
                full = _path_join(class_route or "", mroute or "")
                full = full.replace("[controller]", current_class.removesuffix("Controller")).replace("[action]", method_name)
                _append(evidence, seen, {
                    "id": f"ev-route-{method_name}-{full.strip('/').replace('/', '-') or 'root'}",
                    "domain": "unknown",
                    "kind": "api",
                    "statement": f"{verb or 'CONV'} {full}",
                    "key": f"{verb or 'CONV'} {full}",
                    "fields": {
                        "method": verb or "CONV",
                        "path": full,
                        "controller": current_class,
                        "action": method_name,
                        "detector": "aspnet-core",
                    },
                    "source": {"path": rel, "line": i + 1},
                })
            else:
                full = _clean_path(f"{current_class.replace('Controller', '').lower()}/{method_name}")
                _append(evidence, seen, {
                    "id": f"ev-route-{method_name}-{full.strip('/').replace('/', '-') or 'root'}",
                    "domain": "unknown",
                    "kind": "api",
                    "statement": f"CONV {full}",
                    "key": f"CONV {full}",
                    "fields": {
                        "method": "CONV",
                        "path": full,
                        "controller": current_class,
                        "action": method_name,
                        "detector": "aspnet-core-conv",
                    },
                    "source": {"path": rel, "line": i + 1},
                })
            pending_verb = None
            pending_method_route = None
            brace_depth = line.count("{") - line.count("}")
            i += 1
            continue

        if in_method:
            brace_depth += line.count("{") - line.count("}")
            if brace_depth <= 0:
                in_method = False
            i += 1
            continue

        i += 1


def _scan_wcf(text: str, rel: str, evidence: list[dict], seen: set[str]) -> None:
    """SOAP/WCF-Light контракты."""
    current_iface = None
    ep = None
    for i, line in enumerate(text.splitlines(), start=1):
        s = line.strip()
        if SERVICE_INTERFACE_RE.match(s):
            current_iface = SERVICE_INTERFACE_RE.match(s).group(1)
            ep = None
            continue
        em = SERVICE_ENDPOINT_RE.search(s)
        if em:
            ep = em.group(1).strip()
        om = SERVICE_OPERATION_RE.search(s)
        if om:
            op = om.group(1)
            if not ep:
                continue
            _append(evidence, seen, {
                "id": f"ev-soap-{current_iface or 'svc'}-{op}",
                "domain": "unknown",
                "kind": "api",
                "statement": f"SOAP {ep}::{op}",
                "key": f"SOAP {ep}::{op}",
                "fields": {"method": "SOAP", "path": ep, "action": op, "contract": current_iface},
                "source": {"path": rel, "line": i},
            })


def _infer_event_type(cls: str) -> str:
    low = cls.lower()
    if "addingupdating" in low or "addedupdated" in low:
        return "Adding/Updating"
    if "adding" in low:
        return "Adding"
    if "added" in low:
        return "Added"
    if "updating" in low:
        return "Updating"
    if "updated" in low:
        return "Updated"
    if "deleting" in low:
        return "Deleting"
    if "deleted" in low:
        return "Deleted"
    if "changing" in low:
        return "Changing"
    if "changed" in low:
        return "Changed"
    if "clearing" in low:
        return "Clearing"
    if "file" in low:
        return "File"
    return "Unknown"


def _scan_event_receivers(text: str, rel: str, evidence: list[dict], seen: set[str]) -> None:
    for m in EVENT_RECEIVER_RE.finditer(text):
        cls = m.group(1)
        has_execute = bool(EVENT_RECEIVER_EXECUTE_RE.search(text, m.end()))
        _append(evidence, seen, {
            "id": f"ev-evrec-{cls}",
            "domain": "unknown",
            "kind": "behavior",
            "statement": f"EventReceiver {cls} (Execute={has_execute})",
            "key": f"EVENT {cls}",
            "fields": {"receiver": cls, "execute": has_execute, "event_type": _infer_event_type(cls)},
            "source": {"path": rel, "line": text[: m.start()].count("\n") + 1},
        })


def _scan_commands(text: str, rel: str, evidence: list[dict], seen: set[str]) -> None:
    for m in COMMAND_CLASS_RE.finditer(text):
        cls = m.group(1)
        _append(evidence, seen, {
            "id": f"ev-cmd-{cls}",
            "domain": "unknown",
            "kind": "rule",
            "statement": f"Command/Query: {cls}",
            "key": f"CMD {cls}",
            "fields": {"class": cls, "type": "command"},
            "source": {"path": rel, "line": text[: m.start()].count("\n") + 1},
        })
    for m in COMMAND_HANDLER_RE.finditer(text):
        cls = m.group(1)
        _append(evidence, seen, {
            "id": f"ev-hnd-{cls}",
            "domain": "unknown",
            "kind": "rule",
            "statement": f"Handler: {cls}",
            "key": f"HND {cls}",
            "fields": {"class": cls, "type": "handler"},
            "source": {"path": rel, "line": text[: m.start()].count("\n") + 1},
        })


def _scan_csharp(text: str, rel: str, evidence: list[dict], seen: set[str]) -> None:
    if EVENT_RECEIVER_RE.search(text):
        _scan_event_receivers(text, rel, evidence, seen)
    if "Controller" in rel or "Controller" in text:
        _scan_controller(text, rel, evidence, seen)
    if SERVICE_ENDPOINT_RE.search(text) or SERVICE_OPERATION_RE.search(text):
        _scan_wcf(text, rel, evidence, seen)
    _scan_commands(text, rel, evidence, seen)


# ---------------------------------------------------------------------------
# Java: детекторы
# ---------------------------------------------------------------------------


def _java_request_mapping_method(args: str) -> str | None:
    m = JAVA_REQUEST_MAPPING_METHOD.search(args)
    return m.group("verb").upper() if m else None


def _path_join(base: str, leaf: str) -> str:
    """Склеить базовый путь и путь метода без задвоения слешей."""
    if not base:
        return _clean_path(leaf or "/")
    if not leaf:
        return _clean_path(base)
    return _clean_path(base.rstrip("/") + "/" + leaf.lstrip("/"))


def _scan_java(text: str, rel: str, evidence: list[dict], seen: set[str]) -> None:
    """Spring (@RequestMapping/@GetMapping…) и JAX-RS (@Path/@GET…) контроллеры Java."""
    is_spring = bool(JAVA_REST_CONTROLLER_RE.search(text)) or "@RequestMapping" in text
    is_jaxrs = bool(JAX_RS_PATH_RE.search(text))
    if not (is_spring or is_jaxrs):
        return

    lines = text.splitlines()
    class_path: str = ""       # базовый путь из аннотации класса
    pending_verb: str | None = None
    pending_path: str | None = None
    brace = 0                  # вложение фигурных скобок (класс vs метод)
    in_class = False

    # Префикс ближайшего пути-аннотации перед объявлением типа (класс-уровень).
    # decl_index — 1-based номер строки объявления типа; строки lines — 0-based.
    def _class_annotation_path(decl_index: int) -> str:
        j = decl_index - 2
        while j >= 0:
            sj = lines[j].strip()
            if not sj or sj.startswith("//") or sj.startswith("/*") or sj.startswith("*") or sj.startswith("*/"):
                j -= 1
                continue
            pm = JAVA_REQUEST_MAPPING_PATH.search(sj) or JAX_RS_PATH_RE.search(sj)
            if pm:
                return pm.group("path")
            if "@" in sj and not sj.startswith("import"):
                j -= 1
                continue
            break  # не-аннотация — стоп
        return ""

    for i, raw in enumerate(lines, start=1):
        line = raw.strip()

        # Объявление типа: аннотации перед ним дают базовый путь класса.
        if JAVA_TYPE_DECL_RE.match(line) and not in_class:
            class_path = _clean_path(_class_annotation_path(i))
            pending_verb = None
            pending_path = None
            brace += line.count("{") - line.count("}")
            in_class = brace > 0
            continue

        if not in_class:
            continue

        # Метод-уровневые аннотации (накапливаем до сигнатуры метода).
        if "@RequestMapping" in line:
            pm = JAVA_REQUEST_MAPPING_PATH.search(line)
            if pm and class_path:
                # путь-аннотация на уровне метода (без method=) — просто приоритетный путь
                pending_path = pm.group("path")
            verb = _java_request_mapping_method(line)
            if verb:
                pending_verb = verb
        jp = JAX_RS_PATH_RE.search(line)
        if jp:
            pending_path = jp.group("path")
        sv = JAVA_SPRING_VERB_RE.search(line)
        if sv:
            pending_verb = sv.group(1).replace("Mapping", "").upper()
            pending_path = sv.group(2)
        svb = JAVA_SPRING_VERB_BARE_RE.search(line)
        if svb and not sv:
            pending_verb = svb.group(1).replace("Mapping", "").upper()
        jv = JAX_RS_VERB_RE.search(line)
        if jv:
            pending_verb = jv.group(1).upper()

        # Сигнатура метода → эмитируем роут из накопленных аннотаций.
        mm = JAVA_METHOD_RE.match(line)
        if mm and "(" in line and pending_verb:
            method_name = mm.group(1)
            leaf = pending_path or ""
            full = _path_join(class_path, leaf)
            _append(evidence, seen, {
                "id": f"ev-java-{method_name}-{full.strip('/').replace('/', '-') or 'root'}",
                "domain": "unknown",
                "kind": "api",
                "statement": f"{pending_verb} {full}",
                "key": f"{pending_verb} {full}",
                "fields": {
                    "method": pending_verb,
                    "path": full,
                    "action": method_name,
                    "detector": "spring" if is_spring else "jaxrs",
                },
                "source": {"path": rel, "line": i},
            })
            pending_verb = None
            pending_path = None

        brace += line.count("{") - line.count("}")
        if brace <= 0:
            in_class = False
            brace = 0


# ---------------------------------------------------------------------------
# Python: детекторы
# ---------------------------------------------------------------------------


def _scan_python(text: str, rel: str, evidence: list[dict], seen: set[str]) -> None:
    for m in PY_FASTAPI_RE.finditer(text):
        _append(evidence, seen, {
            "id": f"ev-py-{m.group('verb')}-{m.group('path').strip('/').replace('/', '-') or 'root'}",
            "domain": "unknown",
            "kind": "api",
            "statement": f"{m.group('verb').upper()} {m.group('path')}",
            "key": f"{m.group('verb').upper()} {m.group('path')}",
            "fields": {
                "method": m.group("verb").upper(),
                "path": m.group("path"),
                "router": m.group("router"),
                "detector": "fastapi",
            },
            "source": {"path": rel, "line": text[: m.start()].count("\n") + 1},
        })

    for m in PY_FLASK_RE.finditer(text):
        verb = "GET"
        # Decorator обычно в одну строку: ищем methods=[...] от начала декоратора до конца строки.
        line_end = text.find("\n", m.start())
        if line_end == -1:
            line_end = len(text)
        mm = PY_FLASK_METHODS_RE.search(text[m.start():line_end])
        if mm:
            verb = mm.group("method").upper()
        _append(evidence, seen, {
            "id": f"ev-py-flask-{m.group('path').strip('/').replace('/', '-') or 'root'}",
            "domain": "unknown",
            "kind": "api",
            "statement": f"{verb} {m.group('path')}",
            "key": f"{verb} {m.group('path')}",
            "fields": {
                "method": verb,
                "path": m.group("path"),
                "router": m.group("router"),
                "detector": "flask",
            },
            "source": {"path": rel, "line": text[: m.start()].count("\n") + 1},
        })

    for m in PY_DJANGO_RE.finditer(text):
        _append(evidence, seen, {
            "id": f"ev-py-dj-{m.group('path').strip('/').replace('/', '-') or 'root'}",
            "domain": "unknown",
            "kind": "api",
            "statement": f"URL {m.group('path')}",
            "key": f"URL {m.group('path')}",
            "fields": {
                "method": "URL",
                "path": m.group("path"),
                "detector": "django-urls",
            },
            "source": {"path": rel, "line": text[: m.start()].count("\n") + 1},
        })


# ---------------------------------------------------------------------------
# JS/TS и Go
# ---------------------------------------------------------------------------


def _scan_jsts(text: str, rel: str, evidence: list[dict], seen: set[str]) -> None:
    for m in JS_TS_ROUTE_RE.finditer(text):
        _append(evidence, seen, {
            "id": f"ev-js-{m.group('verb')}-{m.group('path').strip('/').replace('/', '-') or 'root'}",
            "domain": "unknown",
            "kind": "api",
            "statement": f"{m.group('verb').upper()} {m.group('path')}",
            "key": f"{m.group('verb').upper()} {m.group('path')}",
            "fields": {
                "method": m.group("verb").upper(),
                "path": m.group("path"),
                "router": m.group("router"),
                "detector": "express-like",
            },
            "source": {"path": rel, "line": text[: m.start()].count("\n") + 1},
        })
    for m in NEST_VERB_RE.finditer(text):
        path = m.group(2) or "/"
        _append(evidence, seen, {
            "id": f"ev-js-nest-{path.strip('/').replace('/', '-') or 'root'}",
            "domain": "unknown",
            "kind": "api",
            "statement": f"{m.group(1).upper()} {path}",
            "key": f"{m.group(1).upper()} {path}",
            "fields": {
                "method": m.group(1).upper(),
                "path": path,
                "detector": "nest",
            },
            "source": {"path": rel, "line": text[: m.start()].count("\n") + 1},
        })


def _scan_go(text: str, rel: str, evidence: list[dict], seen: set[str]) -> None:
    for m in GO_HANDLE_RE.finditer(text):
        verb = m.group("verb")
        if verb.lower() == "handlefunc":
            verb = "ANY"  # Без ограничения метода в шаблоне
            detector = "golang-handlefunc"
        else:
            detector = "golang-router"
        _append(evidence, seen, {
            "id": f"ev-go-{verb.lower()}-{m.group('path').strip('/').replace('/', '-') or 'root'}",
            "domain": "unknown",
            "kind": "api",
            "statement": f"{verb} {m.group('path')}",
            "key": f"{verb} {m.group('path')}",
            "fields": {
                "method": verb,
                "path": m.group("path"),
                "router": m.group("router"),
                "detector": detector,
            },
            "source": {"path": rel, "line": text[: m.start()].count("\n") + 1},
        })


# ---------------------------------------------------------------------------
# Универсальный fallback
# ---------------------------------------------------------------------------


def _scan_universal(text: str, rel: str, evidence: list[dict], seen: set[str]) -> None:
    for m in UNIVERSAL_ARROW_RE.finditer(text):
        _append(evidence, seen, {
            "id": f"ev-univ-{m.group('verb')}-{m.group('path').strip('/').replace('/', '-') or 'root'}",
            "domain": "unknown",
            "kind": "api",
            "statement": f"{m.group('verb').upper()} {m.group('path')}",
            "key": f"{m.group('verb').upper()} {m.group('path')}",
            "fields": {
                "method": m.group("verb").upper(),
                "path": m.group("path"),
                "detector": "universal-arrow",
            },
            "source": {"path": rel, "line": text[: m.start()].count("\n") + 1},
        })
    for m in UNIVERSAL_RAILS_RE.finditer(text):
        _append(evidence, seen, {
            "id": f"ev-univ-rails-{m.group('path').strip('/').replace('/', '-') or 'root'}",
            "domain": "unknown",
            "kind": "api",
            "statement": f"{m.group('verb').upper()} {m.group('path')}",
            "key": f"{m.group('verb').upper()} {m.group('path')}",
            "fields": {
                "method": m.group("verb").upper(),
                "path": m.group("path"),
                "detector": "universal-rails",
            },
            "source": {"path": rel, "line": text[: m.start()].count("\n") + 1},
        })


def scan_routes(code_root: Path) -> list[dict]:
    """Собрать evidence (роуты/обработчики) по дереву кода для всех языков."""
    evidence: list[dict] = []
    seen: set[str] = set()

    for path in iter_files(code_root):
        try:
            text = path.read_text(encoding="utf-8", errors="ignore")
        except OSError:
            continue
        rel = path.relative_to(code_root).as_posix()
        ext = path.suffix.lower()

        if ext in CS_EXT:
            _scan_csharp(text, rel, evidence, seen)
        elif ext in JAVA_EXT:
            _scan_java(text, rel, evidence, seen)
        elif ext in PY_EXT:
            _scan_python(text, rel, evidence, seen)
        elif ext in JS_TS_EXT:
            _scan_jsts(text, rel, evidence, seen)
        elif ext in GO_EXT:
            _scan_go(text, rel, evidence, seen)
        elif ext in UNIVERSAL_EXT:
            _scan_universal(text, rel, evidence, seen)

    return evidence


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Мультиязычный обход: HTTP-роуты, обработчики, команды → JSON"
    )
    parser.add_argument("--code", default=".", help="Корень кода (репо)")
    parser.add_argument("--out", default="artifacts/evidence/_routes_scan.json", help="Выходной JSON")
    args = review_args(parser, argv, source=("code",), local=("out",))

    code_root = Path(args.code)
    if not code_root.is_dir():
        print(f"Нет каталога кода: {code_root}")
        return 2

    items = scan_routes(code_root)
    for item in items:
        item["status"] = "candidate"
    out = output_file(args.review, args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "evidence": items,
        "meta": {"code_root": args.code.relative_to(PROJECT).as_posix(), "count": len(items), "tool": "scan_routes_multilang"},
    }
    out.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"OK: {len(items)} evidence → {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
