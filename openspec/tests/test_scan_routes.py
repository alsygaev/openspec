"""Регрессионные проверки. Запуск через python3 openspec/tests/test_scan_routes.py."""

from __future__ import annotations

import tempfile
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "harness/reverse"))

from scan_routes import scan_routes  # type: ignore[import-not-found]


def _scan(files: dict[str, str]) -> list[dict]:
    """Прогнать scan_routes по временному дереву файлов, вернуть evidence."""
    with tempfile.TemporaryDirectory() as td:
        root = Path(td)
        for rel, content in files.items():
            target = root / rel
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(content, encoding="utf-8")
        evidence = scan_routes(root)
        # "key" — служебное поле дедупликации, в asserts не участвует.
        for item in evidence:
            item.pop("key", None)
        return evidence


def _statements(evidence: list[dict]) -> set[str]:
    """Set утверждений вида ``METHOD path`` только для api-строк (есть method/path)."""
    statements: set[str] = set()
    for e in evidence:
        fields = e.get("fields") or {}
        if fields.get("method") and fields.get("path") is not None:
            statements.add(f"{fields['method']} {fields['path']}")
    return statements


def _detectors(evidence: list[dict]) -> set[str]:
    """Set детекторов, которые сработали."""
    return {e["fields"].get("detector") for e in evidence}


def _csharp_fixture() -> dict[str, str]:
    return {
        "Controllers/OrdersController.cs": """
[ApiController]
[Route(\"api/orders\")]
public class OrdersController : ControllerBase
{
    [HttpGet]
    public IActionResult List() { }
    [HttpGet(\"{id}\")]
    public IActionResult Get(int id) { }
    [HttpPost]
    public IActionResult Create(CreateOrderCommand cmd) { }
}
""",
        "Handlers/CreateOrderCommand.cs": """
public class CreateOrderCommand { }
public class CreateOrderCommandHandler : CommandHandlerAsync<CreateOrderCommand> { }
""",
        "Receivers/OrderAddedEventReceiver.cs": """
public class OrderAddedEventReceiver : ItemEventReceiver
{
    public override void Execute(ItemEventContext ctx) { }
}
""",
    }


def _java_spring_fixture() -> dict[str, str]:
    return {
        "controller/OrderController.java": """
package com.example;
import org.springframework.web.bind.annotation.*;
@RestController
@RequestMapping(\"/api/orders\")
public class OrderController {
    @GetMapping(\"/{id}\")
    public Order get(@PathVariable int id) { return null; }
    @PostMapping
    public Order create(@RequestBody Order o) { return null; }
}
""",
    }


def _java_jaxrs_fixture() -> dict[str, str]:
    return {
        "rs/OrderResource.java": """
package com.example.rs;
import javax.ws.rs.*;
@Path(\"/orders\")
public class OrderResource {
    @GET
    @Path(\"/list\")
    public List<Order> list() { return null; }
    @POST
    @Path(\"/{id}\")
    public Order save() { return null; }
}
""",
    }


def _python_fixture() -> dict[str, str]:
    return {
        "routes/orders.py": """
from fastapi import APIRouter
router = APIRouter()
@router.get(\"/orders\")
def list_orders(): ...
@router.post(\"/orders/{id}\")
def update(id: int): ...
""",
        "app.py": """
from flask import Flask
app = Flask(__name__)
@app.route(\"/health\", methods=[\"GET\"])
def health(): ...
@app.route(\"/orders\", methods=[\"POST\"])
def create(): ...
""",
    }


def _jsts_fixture() -> dict[str, str]:
    return {
        "routes/orders.js": """
const express = require('express');
const router = express.Router();
router.get('/orders', handler);
router.post('/orders/:id', handler);
""",
    }


def _go_fixture() -> dict[str, str]:
    return {
        "main.go": """
package main
func main() {
    http.HandleFunc(\"/health\", healthHandler)
    r.GET(\"/orders\", list)
    r.POST(\"/orders\", create)
}
""",
    }


def _universal_fixture() -> dict[str, str]:
    return {
        "routes.rb": """
Rails.application.routes.draw do
  get \"orders\", to: \"orders#index\"
  post \"orders\", to: \"orders#create\"
end
""",
        "index.php": """
$router->get('/api/orders', handler);
$router->post('/api/orders', handler);
""",
    }


def test_csharp_routes_and_processors() -> None:
    """C#: ASP.NET Core роуты + CQRS + EventReceiver."""
    ev = _scan(_csharp_fixture())
    statements = _statements(ev)
    assert {"GET api/orders", "GET api/orders/{id}", "POST api/orders"} <= statements
    kinds = {e["kind"] for e in ev}
    assert "rule" in kinds  # команды/хендлеры
    assert "behavior" in kinds  # EventReceiver
    assert "aspnet-core" in _detectors(ev)


def test_java_spring_combines_class_and_method_path() -> None:
    """Java Spring: базовый путь класса + путь метода."""
    ev = _scan(_java_spring_fixture())
    statements = _statements(ev)
    assert "GET /api/orders/{id}" in statements
    assert "POST /api/orders" in statements  # путь на классе
    assert "spring" in _detectors(ev)


def test_java_jaxrs_combines_paths() -> None:
    """Java JAX-RS: @Path класса + @Path/@GET метода."""
    ev = _scan(_java_jaxrs_fixture())
    statements = _statements(ev)
    assert {"GET /orders/list", "POST /orders/{id}"} <= statements
    assert "jaxrs" in _detectors(ev)


def test_python_fastapi_and_flask_methods() -> None:
    """Python: FastAPI verb + Flask methods=[...]."""
    ev = _scan(_python_fixture())
    statements = _statements(ev)
    assert "GET /orders" in statements  # fastapi
    assert "POST /orders/{id}" in statements  # fastapi
    assert "GET /health" in statements  # flask methods=[GET]
    assert "POST /orders" in statements  # flask methods=[POST] — не GET!
    assert {"fastapi", "flask"} <= _detectors(ev)


def test_jsts_express() -> None:
    """JS/TS: Express-подобный роутер."""
    ev = _scan(_jsts_fixture())
    statements = _statements(ev)
    assert {"GET /orders", "POST /orders/:id"} <= statements
    assert "express-like" in _detectors(ev)


def test_go_handlefunc_and_router() -> None:
    """Go: http.HandleFunc + роутер GET/POST."""
    ev = _scan(_go_fixture())
    statements = _statements(ev)
    assert "ANY /health" in statements
    assert {"GET /orders", "POST /orders"} <= statements
    assert {"golang-handlefunc", "golang-router"} <= _detectors(ev)


def test_universal_fallback_ruby_and_php() -> None:
    """Универсальный fallback: Rails и PHP ->get('/x')."""
    ev = _scan(_universal_fixture())
    statements = _statements(ev)
    assert {"GET orders", "POST orders"} <= statements  # Rails
    assert {"GET /api/orders", "POST /api/orders"} <= statements  # PHP
    assert {"universal-rails", "universal-arrow"} <= _detectors(ev)


def test_every_evidence_has_source_path() -> None:
    """Инвариант: каждый evidence обязан иметь source.path."""
    all_evidence = _scan(
        {**_csharp_fixture(), **_java_spring_fixture(), **_java_jaxrs_fixture(),
         **_python_fixture(), **_jsts_fixture(), **_go_fixture(), **_universal_fixture()}
    )
    assert all("source" in e and e["source"].get("path") for e in all_evidence)


def test_skip_dirs_skip_skill_workspace_not_product_dirs() -> None:
    """SKIP_DIRS отсекает рабочие каталоги скилла, но не продуктовые (docs/, tools/)."""
    ev = _scan({
        "tools/orders.js": "\nrouter.get('/from-tools', handler);\n",
        "docs/routes.js": "\nrouter.get('/from-docs', handler);\n",
        "openspec/review/example/artifacts/noise.js": "\nrouter.get('/from-artifacts', handler);\n",
        "src/index.js": "\nrouter.get('/real', handler);\n",
    })
    statements = _statements(ev)
    assert "GET /from-tools" in statements
    assert "GET /from-docs" in statements
    assert "GET /real" in statements
    assert "GET /from-artifacts" not in statements


def _run_standalone() -> int:
    """Ручной прогон (если pytest недоступен): простые проверки без pytest."""
    checks = [
        ("C#", test_csharp_routes_and_processors),
        ("Java Spring", test_java_spring_combines_class_and_method_path),
        ("Java JAX-RS", test_java_jaxrs_combines_paths),
        ("Python", test_python_fastapi_and_flask_methods),
        ("JS/TS", test_jsts_express),
        ("Go", test_go_handlefunc_and_router),
        ("Universal", test_universal_fallback_ruby_and_php),
        ("source.path", test_every_evidence_has_source_path),
        ("skip-dirs", test_skip_dirs_skip_skill_workspace_not_product_dirs),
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