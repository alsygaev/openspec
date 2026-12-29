"""Run with python3 -m unittest discover -s tests -v."""
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
H = ROOT / "openspec/harness"
R = H / "reverse"
sys.path[:0] = [str(ROOT), str(H), str(R)]

from detect import analyze
from quality import check_change, check_spec, validate_spec
from scan_routes import scan_routes

CHANGE = "add-line-count"
EXAMPLE = ROOT / "examples"
MAIN = (EXAMPLE / "main/spec.md").read_text(encoding="utf-8")


class Sandbox(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name).resolve()

    def put(self, rel, text=""):
        path = self.root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
        return path

    def execute(self, *args, expected=0):
        proc = subprocess.run(args, cwd=self.root, capture_output=True, encoding="utf-8",
                              env={**os.environ, "OPENSPEC_TELEMETRY": "0", "DO_NOT_TRACK": "1",
                                   "HOME": str(self.root / ".test-home")}, timeout=30)
        self.assertEqual(proc.returncode, expected, proc.stdout + proc.stderr)
        return proc.stdout


class Architecture(Sandbox):
    def test_unknown_and_new_project(self):
        self.assertEqual(analyze(self.root, [])["topology"], "unknown")
        self.assertEqual(set(analyze(self.root, [])["profiles"]), {"core"})
        report = analyze(self.root, [], topology="hybrid", add=["ui", "rpc"])
        self.assertEqual(report["topology"], "hybrid")
        self.assertEqual(set(report["profiles"]), {"core", "ui", "rpc"})

    def test_single_and_modular(self):
        self.put("main.py", "import argparse")
        report = analyze(self.root, [])
        self.assertEqual(report["topology"], "single")
        self.assertEqual(set(report["profiles"]), {"core", "cli"})
        self.put("modules/a/core.rs", "fn run() {}")
        self.put("modules/b/schema.sql")
        report = analyze(self.root, [])
        self.assertEqual(report["topology"], "modular")
        self.assertIn("storage", report["profiles"])

    def test_deployments_and_scope(self):
        self.put("compose.yaml", "services:\n  a:\n    build: a\n  b:\n    build: b")
        self.put("a/routes.go", 'http.HandleFunc("/status", ready)')
        self.put("b/worker.kt", "@KafkaListener")
        report = analyze(self.root, [])
        self.assertEqual(report["topology"], "distributed")
        self.assertEqual(set(report["profiles"]), {"core", "http", "events"})
        self.assertEqual(set(analyze(self.root, ["b"])["profiles"]), {"events", "core"})
        self.assertNotIn(str(self.root), json.dumps(report))

    def test_workspace_is_not_a_topology(self):
        self.put("package.json", '{"workspaces":["packages/*"]}')
        self.put("packages/a/package.json", '{"exports":"index.mjs"}')
        self.put("packages/b/index.tsx")
        report = analyze(self.root, [])
        self.assertEqual(report["topology"], "unknown")
        self.assertTrue(report["workspace_signals"])
        self.assertEqual(set(report["profiles"]), {"core", "ui", "library"})

    def test_catalog_examples(self):
        inputs = {
            "mobile": ("Screen.swift", "import SwiftUI"),
            "ui": ("view.vue", ""), "events": ("asyncapi.yaml", ""),
            "storage": ("init.sql", ""), "library": ("src/lib.rs", ""),
            "infra": ("main.tf", ""), "serverless": ("serverless.yml", ""),
            "rpc": ("contract.proto", ""), "device": ("sample.ino", ""),
            "batch": ("dags/load.py", ""), "http": ("routes.py", '@app.get("/")'),
            "cli": ("shell.py", "import argparse"),
        }
        for key, (name, text) in inputs.items():
            self.put(name, text)
            with self.subTest(key=key):
                self.assertIn(key, analyze(self.root, [name])["profiles"])

    def test_local_profiles_and_overrides(self):
        self.put("openspec/harness.local.json", json.dumps({
            "add": ["cli"], "drop": ["ui"], "topology": "modular", "ignore": ["generated"],
            "profiles": {"other": {"files": ["*.other"], "review": "why", "test": "how"}}
        }))
        self.put("a.other")
        self.put("v.vue")
        self.put("generated/data.sql")
        result = analyze(self.root, [])
        self.assertEqual(set(result["profiles"]), {"core", "cli", "other"})
        self.assertEqual(result["topology"], "modular")
        result = analyze(self.root, [], topology="single", add=["ui"], drop=["cli"])
        self.assertEqual(set(result["profiles"]), {"core", "ui", "other"})
        self.assertEqual(result["topology"], "single")

    def test_bad_arguments(self):
        for opts in ({"drop": ["core"]}, {"add": ["unknown-rule"]}, {"topology": "other"},
                     {"add": ["ui"], "drop": ["ui"]}):
            with self.assertRaises(ValueError):
                analyze(self.root, [], **opts)
        for name in ("..", "/outside", "missing"):
            with self.assertRaises(ValueError):
                analyze(self.root, [name])

    def test_ignore_private_and_generated(self):
        for name in (".env.py", "secrets.yaml", "node_modules/module.py",
                     "openspec/example.py", ".git/test.py", ".qwen/skills/example.py"):
            self.put(name, "import argparse")
        self.assertEqual(analyze(self.root, [])["file_count"], 0)

    @unittest.skipIf(os.name == "nt", "symlink permissions vary")
    def test_symlinks(self):
        source = self.put("vendor/b.py", "import argparse")
        (self.root / "a.py").symlink_to(source)
        self.assertEqual(analyze(self.root, [])["file_count"], 0)
        with self.assertRaises(ValueError):
            analyze(self.root, ["a.py"])


class Quality(Sandbox):
    def setUp(self):
        super().setUp()
        shutil.copytree(EXAMPLE / "cli/openspec", self.root / "openspec")
        self.base = self.root / "openspec/changes" / CHANGE

    def change_file(self, rel, old, new):
        path = self.base / rel
        text = path.read_text(encoding="utf-8")
        self.assertIn(old, text)
        path.write_text(text.replace(old, new), encoding="utf-8")

    def test_both_examples_and_main(self):
        for folder in ("cli", "events"):
            self.assertEqual(check_change(EXAMPLE / folder, CHANGE, expect=[folder]), [])
        self.assertEqual(check_spec(EXAMPLE / "main/spec.md"), [])

    def test_incomplete(self):
        self.assertTrue(check_change(self.root, CHANGE, complete=True))
        self.change_file("tasks.md", "[ ]", "[x]")
        self.assertEqual(check_change(self.root, CHANGE, complete=True), [])

    def test_template_and_damaged_scenarios(self):
        self.assertTrue(check_spec(H / "templates/main.md"))
        for old, new in (("**THEN** the count is 3", "**AND** the count is 3"),
                         ("**WHEN** a reader submits zero bytes", "**THEN** no input"),
                         ("Final terminator", "Empty document"), ("SHALL", "can"),
                         ("## Requirements", "## ADDED Requirements")):
            path = self.put("main/spec.md", MAIN.replace(old, new))
            self.assertTrue(check_spec(path), old)

    def test_unmatched_profiles(self):
        self.assertTrue(check_change(self.root, CHANGE, expect=["events"]))
        self.change_file("design.md", "- `cli`", "- `events` The queue\n- `cli`")
        self.assertTrue(check_change(self.root, CHANGE))

    def test_dangling_scenario_and_task(self):
        self.change_file("design.md", "| 1.1 |", "| 9.9 |")
        self.change_file("design.md", "| Empty document |", "| Unknown case |")
        errors = check_change(self.root, CHANGE)
        self.assertTrue(any("9.9" in e for e in errors))
        self.assertTrue(any("Empty document" in e for e in errors))

    def test_delta_loss(self):
        delta = "## MODIFIED Requirements\n" + MAIN.split("## Requirements")[1]
        errors = []
        validate_spec(delta, "line-count", errors, delta=True, baseline=MAIN)
        self.assertEqual(errors, [])
        validate_spec(delta.split("#### Scenario: Final")[0], "line-count", errors, delta=True, baseline=MAIN)
        self.assertTrue(any("Final terminator" in e for e in errors))

    def test_removal_and_rename(self):
        for delta in ("## REMOVED Requirements\n### Requirement: Count logical lines\n"
                      "**Reason**: Replaced\n**Migration**: Switch to summary",
                      "## RENAMED Requirements\n- FROM: `### Requirement: Count logical lines`\n"
                      "- TO: `### Requirement: Count lines`"):
            errors = []
            validate_spec(delta, "line-count", errors, delta=True, baseline=MAIN)
            self.assertEqual(errors, [])
            validate_spec(delta.splitlines()[0] + "\n" + delta.splitlines()[1], "line-count",
                          errors, delta=True, baseline=MAIN)
            self.assertTrue(errors)

    def test_skip_specs(self):
        (self.base / "specs/line-count/spec.md").rename(self.base / "old.txt")
        self.change_file("proposal.md", "- `line-count`", "No behavior change")
        self.assertTrue(check_change(self.root, CHANGE))
        self.change_file(".openspec.yaml", "schema: spec-driven", "schema: spec-driven\nskip_specs: true")
        self.assertEqual(check_change(self.root, CHANGE), [])

    def test_mismatch_and_placeholder(self):
        self.change_file("proposal.md", "`line-count`", "`other`")
        self.change_file("design.md", "One process", "TBD")
        self.assertGreaterEqual(len(check_change(self.root, CHANGE)), 2)


class Integration(Sandbox):
    def test_install_and_repeat(self):
        original = self.put("openspec/config.yaml", "schema: custom\n")
        self.execute(sys.executable, ROOT / "install.py", ".", "--dry-run")
        self.assertFalse((self.root / "openspec/harness").exists())
        self.execute(sys.executable, ROOT / "install.py", ".")
        self.assertEqual(original.read_text(), "schema: custom\n")
        self.assertFalse((self.root / "examples").exists())
        self.assertIn("— 0", self.execute(sys.executable, ROOT / "install.py", "."))
        for adapter in (".qwen", ".gigacode"):
            self.assertEqual(len(list((self.root / adapter).glob("skills/*/SKILL.md"))), 14)
            self.assertEqual(len(list((self.root / adapter).glob("commands/*.md"))), 14)
        tool = self.root / "openspec/harness/run.py"
        self.assertEqual(set(json.loads(self.execute(sys.executable, tool, "inspect", "--json"))["profiles"]), {"core"})

    def test_conflict_preflight(self):
        old = self.put(".qwen/commands/opsx-apply.md", "local")
        self.execute(sys.executable, ROOT / "install.py", ".", expected=1)
        self.assertEqual(old.read_text(), "local")
        self.assertFalse((self.root / "openspec").exists())

    def test_codex_adapter(self):
        self.execute(sys.executable, ROOT / "install.py", ".", "--client", "codex")
        self.assertEqual(len(list((self.root / ".agents/skills").glob("*/SKILL.md"))), 14)
        self.assertFalse((self.root / ".qwen").exists())

    def test_links_and_adapters(self):
        for md in ROOT.rglob("*.md"):
            for ref in re.findall(r"\[[^\]\n]+\]\(([^)#]+)\)", md.read_text(encoding="utf-8")):
                self.assertTrue((md.parent / ref).exists(), (md, ref))
        for file in (ROOT / ".qwen").glob("skills/*/SKILL.md"):
            md = file.read_text(encoding="utf-8")
            self.assertIn("name: " + file.parent.name + "\n", md)
            self.assertEqual(md, (ROOT / ".gigacode" / file.relative_to(ROOT / ".qwen")).read_text(encoding="utf-8"))
            op = re.search("operations/([a-z-]+).md", md)[1]
            self.assertTrue((H / f"operations/{op}.md").is_file())
            self.assertTrue((ROOT / f".qwen/commands/opsx-{op}.md").is_file())

    def test_routes_across_boundaries(self):
        for area in ("x", "y"):
            self.put(f"{area}/router.js", "router.get('/ready', handler)")
        rows = scan_routes(self.root)
        self.assertEqual(len({row["id"] for row in rows}), 2)

    def test_reverse_flow(self):
        self.put("docs/item.html", "<h1>Counting</h1><p>" + "Document. " * 20 + "</p>")
        self.execute(sys.executable, R / "prepare_html_docs.py", "--docs", "docs")
        self.execute(sys.executable, R / "triage_docs.py", "--manifest", "artifacts/pages.json")
        self.assertEqual(json.loads((self.root / "artifacts/pages.json").read_text())["pages"][0]["title"], "Counting")
        self.put("artifacts/manifest.json", json.dumps({"capabilities": [
            {"id": "line-count", "code_files": ["counter.py"]}]}))
        self.execute(sys.executable, R / "check_capabilities.py")
        self.put("specs/line-count/spec.md", MAIN)
        for doc in ("product", "glossary", "architecture", "stop-factors", "code-owners"):
            self.put(f"context/{doc}.md", f"Review of {doc}")
        self.put("artifacts/verify/line-count.md", "Tested cases")
        finding = {"id": "1", "capability": "line-count", "verdict": "code-only",
                   "requirement": "Count logical lines", "code": {
                       "statement": "Count lines", "source": {"path": "counter.py", "line": 2}}}
        self.put("artifacts/findings/count.json", json.dumps({"findings": [finding]}))
        self.execute(sys.executable, R / "merge_shards.py")
        self.execute(sys.executable, R / "done_gate.py", "--review", ".")
        finding["requirement"] = "Incorrect"
        self.put("artifacts/findings/count.json", json.dumps({"findings": [finding]}))
        self.execute(sys.executable, R / "merge_shards.py")
        self.execute(sys.executable, R / "done_gate.py", "--review", ".", expected=1)

    @unittest.skipUnless(shutil.which("openspec"), "OpenSpec CLI not installed")
    def test_official_cli(self):
        self.execute(sys.executable, ROOT / "install.py", ".", "--client", "core")
        self.execute("openspec", "new", "change", CHANGE, "--json")
        for artifact in ("proposal", "specs", "design", "tasks"):
            detail = json.loads(self.execute("openspec", "instructions", artifact, "--change", CHANGE, "--json"))
            self.assertTrue(detail["rules"])
            self.assertIn("harness", detail["context"])
        for variant in ("cli", "events"):
            shutil.copytree(EXAMPLE / variant / "openspec/changes", self.root / "openspec/changes", dirs_exist_ok=True)
            self.execute("openspec", "validate", CHANGE, "--type", "change", "--strict", "--no-interactive")
        tasks = self.root / "openspec/changes" / CHANGE / "tasks.md"
        tasks.write_text(tasks.read_text(encoding="utf-8").replace("[ ]", "[x]"), encoding="utf-8")
        self.execute("openspec", "archive", CHANGE, "-y")
        self.execute("openspec", "validate", "line-count", "--type", "spec", "--strict", "--no-interactive")
        self.assertEqual(check_spec(self.root / "openspec/specs/line-count/spec.md"), [])


if __name__ == "__main__":
    unittest.main()
