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
H = ROOT / "harness"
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
                     "openspec/example.py", ".git/test.py", ".tools/skills/example.py"):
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
        self.base = self.root / "openspec/changes" / CHANGE
        shutil.copytree(EXAMPLE / "cli" / CHANGE, self.base)

    def change_file(self, rel, old, new):
        path = self.base / rel
        text = path.read_text(encoding="utf-8")
        self.assertIn(old, text)
        path.write_text(text.replace(old, new), encoding="utf-8")

    def test_both_examples_and_main(self):
        for folder in ("cli", "events"):
            shutil.copytree(EXAMPLE / folder / CHANGE, self.base, dirs_exist_ok=True)
            self.assertEqual(check_change(self.root, CHANGE, expect=[folder]), [])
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
    def fixture(self, target="openspec"):
        """Model manual copying in an isolated test project, excluding local project data."""
        def skip(directory, names):
            ignored = {".git", "__pycache__", ".pytest_cache"}
            if Path(directory) == ROOT:
                ignored.update({"review", "harness.local.json", "changes", "specs"})
            return ignored

        home = self.root / target
        shutil.copytree(ROOT, home, ignore=skip)
        (home / "changes/archive").mkdir(parents=True)
        (home / "specs").mkdir()
        return home

    def test_flat_layout(self):
        for name in ("config.yaml", "README.md", "harness/run.py", "skills", "specs", "changes"):
            self.assertTrue((ROOT / name).exists(), name)
        self.assertFalse((ROOT / "openspec").exists())
        self.assertEqual(len(list((ROOT / "skills").glob("*/SKILL.md"))), 14)

    def test_manual_project_layout(self):
        home = self.fixture()
        tool = home / "harness/run.py"
        self.assertEqual({p.name for p in self.root.iterdir()}, {"openspec"})
        self.assertEqual(set(json.loads(self.execute(sys.executable, tool, "inspect", "--json"))["profiles"]), {"core"})
        self.put("openspec/harness.local.json", json.dumps({"add": ["cli"]}))
        info = json.loads(self.execute(sys.executable, tool, "inspect", "--json"))
        self.assertIn("cli", info["profiles"])
        self.execute(sys.executable, tool, "check", "--spec", "openspec/examples/main/spec.md")
        self.assertFalse((home / "openspec").exists())

    def test_standalone_layout(self):
        home = self.fixture("standalone-copy")
        self.put("unrelated/data.sql", "select 1")
        tool = home / "harness/run.py"
        report = json.loads(self.execute(sys.executable, tool, "inspect", "--json"))
        self.assertEqual(report["file_count"], 0)
        self.execute(sys.executable, tool, "check", "--spec", "examples/main/spec.md")
        shutil.copytree(home / "examples/cli" / CHANGE, home / "changes" / CHANGE)
        self.execute(sys.executable, tool, "check", "--change", CHANGE, "--expect", "cli")
        self.execute(sys.executable, tool.parent / "reverse/scan_routes.py")
        self.assertTrue((home / "review/default/artifacts/evidence/_routes_scan.json").exists())
        self.assertFalse((self.root / "openspec").exists())
        self.assertFalse((home / "openspec").exists())

    def test_standalone_checkout_named_openspec(self):
        home = self.fixture()
        (home / ".git").mkdir()
        self.put("sibling/main.py", "import argparse")
        info = subprocess.check_output(
            [sys.executable, "harness/run.py", "inspect", "--json"], cwd=home, encoding="utf-8"
        )
        self.assertEqual(json.loads(info)["file_count"], 0)

    def test_links_and_skills(self):
        for md in [ROOT / "README.md", *H.rglob("*.md"), *(ROOT / "skills").rglob("*.md")]:
            for ref in re.findall(r"\[[^\]\n]+\]\(([^)#]+)\)", md.read_text(encoding="utf-8")):
                linked = (md.parent / ref).resolve()
                self.assertTrue(linked.is_relative_to(ROOT) and linked.exists(), (md, ref))
        result = self.execute(sys.executable, H / "run.py", "skills")
        self.assertEqual(len(result.splitlines()), 14)
        for file in ROOT.glob("skills/*/SKILL.md"):
            md = file.read_text(encoding="utf-8")
            self.assertIn("name: " + file.parent.name + "\n", md)
            op = re.search(r"# (/opsx-[a-z-]+)", md)[1]
            self.assertIn(op + "  " + file.parent.name, result)
            self.assertIn(md, self.execute(sys.executable, H / "run.py", "skill", op))
        self.execute(sys.executable, H / "run.py", "skill", "../outside", expected=2)

    def test_anchor_independent_of_cwd(self):
        project = self.root / "project"
        self.fixture("project/openspec")
        self.put("project/main.py", "import argparse")
        self.put("outside.sql", "select 1")
        tool = project / "openspec/harness/run.py"
        result = json.loads(self.execute(sys.executable, tool, "inspect", "--json"))
        self.assertEqual(set(result["profiles"]), {"core", "cli"})
        self.execute(sys.executable, tool, "check", "--spec", "openspec/examples/main/spec.md")
        self.execute(sys.executable, tool, "check", "--spec", "main.py", expected=2)
        self.execute(sys.executable, tool, "check", "--spec", "../outside.sql", expected=2)
        self.execute(sys.executable, tool.parent / "reverse/scan_routes.py", "--review", "first")
        self.assertTrue((project / "openspec/review/first/artifacts/evidence/_routes_scan.json").exists())
        self.assertEqual({p.name for p in project.iterdir()}, {"openspec", "main.py"})

    def test_review_default_location(self):
        self.fixture()
        tool = self.root / "openspec/harness/reverse/scan_routes.py"
        self.execute(sys.executable, tool)
        self.assertTrue((self.root / "openspec/review/default/artifacts/evidence/_routes_scan.json").exists())
        self.assertEqual({p.name for p in self.root.iterdir()}, {"openspec"})

    def test_review_paths_are_isolated(self):
        self.fixture()
        script = self.root / "openspec/harness/reverse/scan_routes.py"
        self.execute(sys.executable, script, "--review", "../outside", expected=2)
        self.execute(sys.executable, script, "--out", "../../../outside.json", expected=2)
        self.execute(sys.executable, script, "--out", self.root / "outside.json", expected=2)
        self.assertFalse((self.root / "outside.json").exists())
        self.assertEqual({p.name for p in self.root.iterdir()}, {"openspec"})

    @unittest.skipIf(os.name == "nt", "symlink permissions vary")
    def test_review_refuses_link(self):
        self.fixture()
        (self.root / "openspec/review").symlink_to(self.root, target_is_directory=True)
        self.execute(sys.executable, self.root / "openspec/harness/reverse/scan_routes.py", expected=2)
        self.assertFalse((self.root / "default").exists())

    def test_routes_across_boundaries(self):
        for area in ("x", "y"):
            self.put(f"{area}/router.js", "router.get('/ready', handler)")
        rows = scan_routes(self.root)
        self.assertEqual(len({row["id"] for row in rows}), 2)

    def test_reverse_flow(self):
        self.fixture()
        tools = self.root / "openspec/harness/reverse"
        def run(script, *args, expected=0):
            return self.execute(sys.executable, tools / (script + ".py"), "--review", "first", *args,
                                expected=expected)

        out = self.root / "openspec/review/first"
        self.put("docs/item.html", "<h1>Counting</h1><p>" + "Document. " * 20 + "</p>")
        run("prepare_html_docs", "--docs", "docs")
        run("triage_docs")
        pages = json.loads((out / "artifacts/pages.json").read_text(encoding="utf-8"))
        self.assertEqual(pages["pages"][0]["title"], "Counting")
        self.put(out / "artifacts/manifest.json", json.dumps({"capabilities": [
            {"id": "line-count", "code_files": ["counter.py"]}]}))
        run("check_capabilities")
        self.put(out / "specs/line-count/spec.md", MAIN)
        for doc in ("product", "glossary", "architecture", "stop-factors", "code-owners"):
            self.put(out / f"context/{doc}.md", f"Review of {doc}")
        self.put(out / "artifacts/verify/line-count.md", "Tested cases")
        finding = {"id": "1", "capability": "line-count", "verdict": "code-only",
                   "requirement": "Count logical lines", "code": {
                       "statement": "Count lines", "source": {"path": "counter.py", "line": 2}}}
        self.put(out / "artifacts/findings/count.json", json.dumps({"findings": [finding]}))
        run("merge_shards")
        run("render_html")
        run("done_gate")
        self.assertEqual({p.name for p in self.root.iterdir()}, {"openspec", "docs"})
        finding["requirement"] = "Incorrect"
        self.put(out / "artifacts/findings/count.json", json.dumps({"findings": [finding]}))
        run("merge_shards")
        run("done_gate", expected=1)

    @unittest.skipUnless(shutil.which("openspec"), "OpenSpec CLI unavailable")
    def test_official_cli(self):
        self.fixture()
        self.execute("openspec", "new", "change", CHANGE, "--json")
        for artifact in ("proposal", "specs", "design", "tasks"):
            detail = json.loads(self.execute("openspec", "instructions", artifact, "--change", CHANGE, "--json"))
            self.assertTrue(detail["rules"])
            self.assertIn("openspec/skills/", detail["context"])
            self.assertEqual(Path(detail["planningHome"]["root"]), self.root)
        for variant in ("cli", "events"):
            shutil.copytree(EXAMPLE / variant / CHANGE, self.root / "openspec/changes" / CHANGE, dirs_exist_ok=True)
            self.execute(sys.executable, self.root / "openspec/harness/run.py", "check",
                         "--change", CHANGE, "--expect", variant)
            self.execute("openspec", "validate", CHANGE, "--type", "change", "--strict", "--no-interactive")
        tasks = self.root / "openspec/changes" / CHANGE / "tasks.md"
        tasks.write_text(tasks.read_text(encoding="utf-8").replace("[ ]", "[x]"), encoding="utf-8")
        self.execute("openspec", "archive", CHANGE, "-y")
        self.execute("openspec", "validate", "line-count", "--type", "spec", "--strict", "--no-interactive")
        self.assertEqual(check_spec(self.root / "openspec/specs/line-count/spec.md"), [])
        self.assertFalse((self.root / "openspec" / "openspec").exists())


if __name__ == "__main__":
    unittest.main()
