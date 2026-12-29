"""Read-only, bounded architectural hints. Never import or execute project code."""
from __future__ import annotations

import fnmatch
import json
import os
import re
from collections import defaultdict
from pathlib import Path

HERE = Path(__file__).resolve().parent
OPENSPEC = HERE.parent
# A standalone Git checkout can itself be named openspec. Avoid scanning sibling
# projects when a developer runs tests or inspects that checkout from within it.
_STANDALONE = OPENSPEC.name != "openspec" or (
    (OPENSPEC / ".git").is_dir() and Path.cwd().resolve().is_relative_to(OPENSPEC)
)
PROJECT = OPENSPEC if _STANDALONE else OPENSPEC.parent
LIMIT = 128 * 1024
SKIP = {
    "venv", "node_modules", "vendor", "dist", "build", "target", "obj",
    "__pycache__", "coverage", "openspec",
}
EXT = set(("py js jsx ts tsx mjs cjs vue svelte html htm css rb php rs java kt kts scala "
           "cs fs vb go dart swift m mm h cpp c hpp sql graphql gql proto groovy lua "
           "ex exs erl clj hs r jl zig xml yml yaml json toml gradle sh ps1 tf").split())
MANIFESTS = {"package.json", "pom.xml", "build.gradle", "build.gradle.kts", "pyproject.toml",
             "cargo.toml", "go.mod", "composer.json", "gemfile", "pubspec.yaml", "mix.exs"}
WORKSPACES = {"pnpm-workspace.yaml", "go.work", "lerna.json", "nx.json", "rush.json", "turbo.json"}
ENTRY = {"main.py", "main.go", "main.rs", "main.c", "main.cpp", "__main__.py", "program.cs",
         "app.py", "app.js", "server.ts", "server.js", "main.ts", "main.dart", "main.swift"}
SKIP_FILES = {"yarn.lock", "package-lock.json", "pnpm-lock.yaml", "composer.lock", "cargo.lock"}


def spec_dir(root: Path) -> Path:
    """The toolkit itself is the spec directory when running a standalone checkout."""
    return OPENSPEC if root == OPENSPEC else safe_relative(root, "openspec")


def catalog(root: Path) -> tuple[dict, dict]:
    data = json.loads((HERE / "profiles.json").read_text(encoding="utf-8"))
    path = spec_dir(root) / "harness.local.json"
    cfg = {}
    if not path.is_symlink() and path.is_file() and path.resolve().is_relative_to(root):
        cfg = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(cfg, dict) or set(cfg) - {"ignore", "topology", "add", "drop", "profiles"}:
        raise ValueError("Неверные ключи harness.local.json")
    for key in ("ignore", "add", "drop"):
        items = cfg.get(key, [])
        if not isinstance(items, list) or not all(isinstance(s, str) and s for s in items):
            raise ValueError(f"{key} должен быть массивом строк")
    if not isinstance(cfg.get("profiles", {}), dict):
        raise ValueError("profiles должен быть объектом")
    for name, value in cfg.get("profiles", {}).items():
        if not re.fullmatch("[a-z][a-z0-9-]*", name) or name in data["profiles"]:
            raise ValueError(f"Недопустимый или повторный профиль {name}")
        if (not isinstance(value, dict) or set(value) - {"files", "review", "test", "artifacts"}
                or not all(isinstance(value.get(k), str) and value[k].strip() for k in ("review", "test"))):
            raise ValueError(f"Профиль {name} требует review и test. Дополнительно допустимы files и artifacts")
        for key in ("files", "artifacts"):
            if not isinstance(value.get(key, []), list) or not all(isinstance(s, str) for s in value.get(key, [])):
                raise ValueError(f"{key} должен быть массивом строк")
        data["profiles"][name] = value
    if "topology" in cfg and cfg["topology"] not in data["topologies"]:
        raise ValueError("Неизвестная topology")
    return data, cfg


def safe_relative(root: Path, name: str) -> Path:
    p = Path(name)
    if p.anchor or ".." in p.parts:
        raise ValueError(f"Нужен относительный путь в пределах проекта: {name}")
    resolved = root / p
    if any((root / part).is_symlink() for part in [p, *p.parents]):
        raise ValueError(f"Символическая ссылка вне области анализа: {name}")
    return resolved


def walk(root: Path, scopes: list[str], ignore: list[str], notes: list[str]):
    def skip(path):
        rel = path.relative_to(root)
        name = path.name.lower()
        return (path.is_symlink() or any(p.lower() in SKIP for p in rel.parts)
                or any(d.startswith(".") and d != ".github" for d in rel.parts[:-1])
                or (name.startswith(".") and name != ".github" and path.is_dir())
                or name in SKIP_FILES or name.startswith((".env", "credentials", "secrets.", "secret."))
                or name.endswith((".key", ".pem", ".min.js", ".min.css"))
                or any(fnmatch.fnmatchcase(part.as_posix(), x)
                       for part in (rel, *rel.parents) for x in ignore))

    def error(exc):
        notes.append(f"Не удалось прочитать каталог {Path(exc.filename).relative_to(root)}")

    if root == OPENSPEC:
        notes.append("Для анализа исходников подключите набор в каталоге openspec/ целевого проекта.")
        return
    yielded = set()
    for scope in scopes:
        start = safe_relative(root, scope)
        if not start.exists() or (start != root and skip(start)):
            raise ValueError(f"Путь отсутствует или исключён: {scope}")
        if start.is_file():
            if start not in yielded:
                yielded.add(start)
                yield start
            continue
        for base, dirs, names in os.walk(start, onerror=error):
            parent = Path(base)
            dirs[:] = sorted(d for d in dirs if not skip(parent / d))
            for name in sorted(names):
                path = parent / name
                if path not in yielded and not skip(path) and path.is_file():
                    yielded.add(path)
                    yield path


def analyze(root: Path, scopes: list[str], *, topology=None, add=(), drop=()) -> dict:
    root = root.resolve(strict=True)
    data, cfg = catalog(root)
    profiles = data["profiles"]
    patterns = {k: [re.compile(s, re.I | re.M) for s in v.get("patterns", [])]
                for k, v in profiles.items()}
    files = {k: v.get("files", []) for k, v in profiles.items()}
    facts = defaultdict(list)
    notes = []
    units, modules, entries, deployments, workspace = set(), set(), set(), set(), set()
    count = truncated = 0
    scopes = scopes or ["."]
    for path in walk(root, scopes, cfg.get("ignore", []), notes):
        count += 1
        rel = path.relative_to(root).as_posix()
        name = path.name.lower()
        if name in MANIFESTS or name.endswith((".csproj", ".fsproj")):
            units.add(path.parent.relative_to(root).as_posix())
        if name in WORKSPACES or name.endswith(".sln"):
            workspace.add(rel)
        if name in ENTRY:
            entries.add(rel)
        if path.suffix[1:].lower() in EXT or name in MANIFESTS:
            parts = rel.split("/")
            if "modules" in parts[:-2]:
                modules.add("/".join(parts[:parts.index("modules")+2]))
        body = ""
        if path.suffix[1:].lower() in EXT or name in MANIFESTS:
            try:
                with path.open("rb") as f:
                    buf = f.read(LIMIT + 1)
                if b"\x00" not in buf:
                    truncated += len(buf) > LIMIT
                    body = buf[:LIMIT].decode("utf-8", "ignore")
            except OSError:
                notes.append(f"Файл недоступен: {rel}")
        if ((name == "package.json" and re.search(r'"workspaces"\s*:', body))
                or (name == "cargo.toml" and re.search(r"(?m)^\s*\[workspace\]", body))
                or (name == "pom.xml" and "<modules>" in body)
                or (name.startswith("settings.gradle") and "include" in body)):
            workspace.add(rel)
        # Multiple build directives or deployment resources are hints, not proof.
        if name.endswith((".yaml", ".yml")):
            for n, line in enumerate(body.splitlines(), 1):
                if (re.match(r"^kind:\s*(Deployment|StatefulSet)\b", line)
                        or ("compose" in name and re.match(r"^\s+build\s*:", line))
                        or re.match(r"^\s*Type:\s*AWS::(Lambda|Serverless)::Function\b", line)):
                    deployments.add(f"{rel}:{n}")
        for key in profiles:
            if key == "core" or len(facts[key]) >= 5:
                continue
            if any(fnmatch.fnmatchcase(rel.lower() if "/" in mask else name, mask.lower())
                   for mask in files[key]):
                facts[key].append(rel)
            elif body:
                for expr in patterns[key]:
                    m = expr.search(body)
                    if m:
                        facts[key].append(f"{rel}:{1 + body.count(chr(10), 0, m.start())}")
                        break
    if truncated:
        notes.append(f"Только первые {LIMIT} байт у {truncated} файлов")
    if len(deployments) >= 2:
        guess, sources = "distributed", sorted(deployments)
    elif len(modules) >= 2:
        guess, sources = "modular", sorted(modules)
    elif len(entries) == 1 and len(units) <= 1 and not workspace:
        guess, sources = "single", sorted(entries)
    else:
        guess, sources = "unknown", sorted(entries | deployments | modules)[:5]
    selected = topology or cfg.get("topology") or guess
    if selected not in data["topologies"]:
        raise ValueError(f"Неизвестная топология {selected}")
    auto = {k for k, signals in facts.items() if signals}
    active = auto | {"core"}
    for plus, minus in ((set(cfg.get("add", [])), set(cfg.get("drop", []))), (set(add), set(drop))):
        bad = ((plus | minus) - set(profiles)) | (plus & minus) | (minus & {"core"})
        if bad:
            raise ValueError(f"Неизвестный, противоречивый или обязательный профиль: {sorted(bad)}")
        active = (active - minus) | plus
    if not auto:
        notes.append("Автоматических признаков нет. Проверьте входы, контракты и описание задачи вручную.")
    if len(units) > 1 or workspace:
        notes.append("Несколько пакетов или workspace не доказывают независимый деплой.")
    return {
        "scope": scopes, "file_count": count,
        "topology": selected, "guess": guess, "topology_evidence": sources[:5],
        "selection": "argument" if topology else "config" if cfg.get("topology") else "heuristic",
        "topology_review": data["topologies"][selected],
        "workspace_signals": sorted(workspace)[:10], "package_roots": sorted(units)[:30],
        "profiles": {key: {"evidence": facts[key], "review": v["review"], "test": v["test"],
                           "artifacts": v.get("artifacts", [])}
                     for key, v in profiles.items() if key in active},
        "excluded": {key: facts[key] for key in sorted(auto - active)}, "notes": notes,
    }


def describe(result: dict) -> str:
    lines = [f"Область {', '.join(result['scope'])} • файлов {result['file_count']}",
             f"Топология {result['topology']} ({result['selection']}, гипотеза {result['guess']})",
             result["topology_review"]]
    for k in ("topology_evidence", "workspace_signals", "package_roots"):
        if result[k]:
            lines.append(f"{k} • {', '.join(result[k])}")
    for key, rule in result["profiles"].items():
        src = ", ".join(rule["evidence"]) or ("всегда" if key == "core" else "вручную")
        lines.extend(["", f"[{key}] {src}", rule["review"], "Проверка • " + rule["test"]])
        if rule["artifacts"]:
            lines.append("По необходимости • " + ", ".join(rule["artifacts"]))
    for key, signals in result["excluded"].items():
        lines.append(f"Исключено [{key}] {', '.join(signals)}")
    lines.extend(["", *result["notes"], "Сверьте гипотезы с задачей, кодом и тестами до записи в design.md."])
    return "\n".join(lines)
