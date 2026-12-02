import json
import os
import stat
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from gitrepo import RepoCase
from helpers import SCRIPTS
import detect

SHIM = """#!{python}
import json, os, sys
here = os.path.dirname(os.path.abspath(__file__))
if sys.argv[1:] == ["--version"]:
    print({version!r})
    sys.exit(0)
with open(os.path.join(here, {name!r} + ".argv"), "a") as log:
    log.write(json.dumps(sys.argv[1:]) + "\\n")
sys.stdout.write({stdout!r})
sys.exit({code})
"""


class DetectCase(RepoCase):
    def setUp(self):
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.scratch = Path(scratch.name)
        self.bin = self.scratch / "bin"
        self.bin.mkdir()
        patcher = mock.patch.object(detect.shutil, "which", side_effect=self.which)
        patcher.start()
        self.addCleanup(patcher.stop)

    def which(self, name):
        path = self.bin / name
        return str(path) if path.exists() else None

    def shim(self, name, output, code=0, version=None, directory=None):
        directory = directory or self.bin
        directory.mkdir(parents=True, exist_ok=True)
        path = directory / name
        stdout = output if isinstance(output, str) else json.dumps(output)
        path.write_text(SHIM.format(python=sys.executable, name=name, stdout=stdout, code=code,
                                    version=version or f"{name} 1.0.0"))
        path.chmod(path.stat().st_mode | stat.S_IXUSR)
        return path

    def argv_log(self, name, directory=None):
        log = (directory or self.bin) / f"{name}.argv"
        return [json.loads(line) for line in log.read_text().splitlines()]

    def checks(self, *items):
        path = self.scratch / "checks.yaml"
        lines = []
        for item in items:
            lines.append(f"- id: {item['id']}")
            lines.append(f"  severity: {item.get('severity', 'medium')}")
            lines.append("  detection:")
            lines.append(f"    method: {item['method']}")
            lines.append(f"    ref: \"{item['ref']}\"")
            if item.get("counter"):
                lines.append(f"    counter: \"{item['counter']}\"")
            if item.get("scope"):
                lines.append("  scope:")
                for key, globs in item["scope"].items():
                    lines.append(f"    {key}:" if globs else f"    {key}: []")
                    lines.extend(f"      - \"{glob}\"" for glob in globs)
        path.write_text("\n".join(lines) + "\n")
        (self.scratch / "rule.yml").write_text("id: r\n")
        (self.scratch / "good.yml").write_text("id: g\n")
        return detect.load_checks([str(path)])

    @staticmethod
    def ruff_item(root, path, code, row):
        return {"code": code, "filename": os.path.join(root, path), "location": {"row": row, "column": 1},
                "message": "m", "fix": None}


class Counting(DetectCase):
    def test_counts_dedupe_and_exclusion(self):
        root = self.repo({
            "src/a.py": "x = 1\n", "src/b.py": "x = 1\n", "tests/test_a.py": "x = 1\n",
            "vendor/v.py": "x = 1\n", "gen/g.py": "# @generated\n",
        })
        item = lambda p, c, r: self.ruff_item(root, p, c, r)
        self.shim("ruff", [
            item("src/a.py", "E722", 3), item("src/a.py", "BLE001", 3), item("src/a.py", "S110", 9),
            item("src/b.py", "E722", 1), item("tests/test_a.py", "E722", 1), item("vendor/v.py", "E722", 1),
            item("gen/g.py", "E722", 2), item("untracked.py", "E722", 1), item("src/a.py", "F401", 1),
        ])
        result = detect.detect(root, self.checks({"id": "py-except-001", "method": "ruff", "ref": "E722,BLE,S110"}))
        (check,) = result["checks"]
        self.assertEqual(check["diagnostics"], 8)
        self.assertEqual(check["hits"], 3)
        self.assertEqual(check["excluded"], {"generated": 1, "test": 1, "untracked": 1, "vendored": 1})
        self.assertEqual(check["sites"], [{"file": "src/a.py", "line": 3}, {"file": "src/a.py", "line": 9},
                                          {"file": "src/b.py", "line": 1}])
        self.assertEqual(result["tools"]["ruff"]["version"], "ruff 1.0.0")

    def test_sites_are_capped(self):
        root = self.repo({"src/a.py": "x = 1\n"})
        self.shim("ruff", [self.ruff_item(root, "src/a.py", "E722", n) for n in range(1, 9)])
        (check,) = detect.detect(root, self.checks({"id": "py-a-001", "method": "ruff", "ref": "E722"}))["checks"]
        self.assertEqual((check["hits"], len(check["sites"])), (8, 3))  # 3: what proposal-card.md says a card lists

    def test_ruff_runs_with_repo_config_and_writes_nothing(self):
        root = self.repo({"src/a.py": "x = 1\n"})
        self.shim("ruff", [])
        detect.detect(root, self.checks({"id": "py-a-001", "method": "ruff", "ref": "E722,S110"}), scope="src")
        (argv,) = self.argv_log("ruff")
        self.assertEqual(argv[:2], ["check", "--select"])
        self.assertEqual(argv[2], "E722,S110")
        for flag in ("--no-fix", "--no-cache", "--exit-zero"):
            self.assertIn(flag, argv)
        self.assertNotIn("--isolated", argv)
        self.assertEqual(argv[-1], "src")

    def test_ruff_codes_shared_by_two_checks_count_for_both(self):
        root = self.repo({"src/a.py": "x = 1\n"})
        self.shim("ruff", [self.ruff_item(root, "src/a.py", "E722", 1), self.ruff_item(root, "src/a.py", "S110", 2)])
        result = detect.detect(root, self.checks(
            {"id": "py-a-001", "method": "ruff", "ref": "E722,S110"}, {"id": "py-b-001", "method": "ruff", "ref": "S110"}))
        self.assertEqual({c["id"]: c["hits"] for c in result["checks"]}, {"py-a-001": 2, "py-b-001": 1})
        self.assertEqual(len(self.argv_log("ruff")), 1)


class Ranking(DetectCase):
    def test_severity_then_hits_then_counter_example(self):
        root = self.repo({"src/a.py": "x = 1\n", "src/a.ts": "x\n"})
        ruff = [self.ruff_item(root, "src/a.py", code, n) for code, count in
                (("A1", 1), ("B1", 3), ("C1", 3), ("D1", 5)) for n in range(1, count + 1)]
        self.shim("ruff", ruff)
        self.shim("ast-grep", [{"file": "src/a.ts", "range": {"start": {"line": 0}}, "ruleId": "g"}], code=1)
        checks = self.checks(
            {"id": "py-low-001", "severity": "low", "method": "ruff", "ref": "D1"},
            {"id": "py-one-001", "severity": "high", "method": "ruff", "ref": "A1"},
            {"id": "py-three-001", "severity": "high", "method": "ruff", "ref": "B1"},
            {"id": "py-good-001", "severity": "high", "method": "ruff", "ref": "C1", "counter": "good.yml"},
        )
        order = [c["id"] for c in detect.detect(root, checks)["checks"]]
        self.assertEqual(order, ["py-good-001", "py-three-001", "py-one-001", "py-low-001"])

    def test_zero_hit_checks_rank_last_within_their_severity(self):
        root = self.repo({"src/a.py": "x = 1\n"})
        self.shim("ruff", [self.ruff_item(root, "src/a.py", "B1", 1)])
        checks = self.checks({"id": "py-none-001", "method": "ruff", "ref": "A1"}, {"id": "py-some-001", "method": "ruff", "ref": "B1"})
        result = detect.detect(root, checks)
        self.assertEqual([(c["id"], c["hits"]) for c in result["checks"]], [("py-some-001", 1), ("py-none-001", 0)])


class MissingAndBrokenTools(DetectCase):
    def test_missing_tool_is_skipped_with_a_note(self):
        root = self.repo({"src/a.py": "x = 1\n"})
        result = detect.detect(root, self.checks({"id": "py-a-001", "method": "ruff", "ref": "E722"}))
        self.assertEqual(result["checks"], [])
        self.assertEqual(result["skipped"][0]["id"], "py-a-001")
        self.assertIn("not installed", result["skipped"][0]["reason"])
        self.assertIn("never installs", result["tools"]["ruff"]["note"])

    def test_one_missing_tool_does_not_stop_the_others(self):
        root = self.repo({"src/a.py": "x = 1\n"})
        self.shim("ruff", [self.ruff_item(root, "src/a.py", "E722", 1)])
        result = detect.detect(root, self.checks(
            {"id": "py-a-001", "method": "ruff", "ref": "E722"}, {"id": "ts-a-001", "method": "ast-grep", "ref": "rule.yml"}))
        self.assertEqual([c["id"] for c in result["checks"]], ["py-a-001"])
        self.assertEqual([s["id"] for s in result["skipped"]], ["ts-a-001"])

    def test_failing_tool_skips_its_checks_with_its_message(self):
        root = self.repo({"src/a.py": "x = 1\n"})
        self.shim("ruff", "", code=2)
        result = detect.detect(root, self.checks({"id": "py-a-001", "method": "ruff", "ref": "E722"}))
        self.assertEqual(result["tools"]["ruff"]["status"], "failed")
        self.assertIn("exited 2", result["skipped"][0]["reason"])

    def test_non_json_output_is_a_failure_not_a_crash(self):
        root = self.repo({"src/a.py": "x = 1\n"})
        self.shim("ruff", "not json")
        result = detect.detect(root, self.checks({"id": "py-a-001", "method": "ruff", "ref": "E722"}))
        self.assertIn("not JSON", result["skipped"][0]["reason"])

    def test_sg_that_is_not_ast_grep_is_ignored(self):
        root = self.repo({"src/a.ts": "x\n"})
        self.shim("sg", [], version="sg from shadow-utils 4.13")
        result = detect.detect(root, self.checks({"id": "ts-a-001", "method": "ast-grep", "ref": "rule.yml"}))
        self.assertEqual(result["tools"]["ast-grep"]["status"], "skipped")
        self.assertEqual(self.bin.joinpath("sg.argv").exists(), False)

    def test_sg_that_is_ast_grep_is_used(self):
        root = self.repo({"src/a.ts": "x\n"})
        self.shim("sg", [], version="ast-grep 0.38.0")
        result = detect.detect(root, self.checks({"id": "ts-a-001", "method": "ast-grep", "ref": "rule.yml"}))
        self.assertEqual(result["checks"][0]["hits"], 0)


class Eslint(DetectCase):
    def report(self, root, path, rule, line):
        return {"filePath": os.path.join(root, path), "messages": [{"ruleId": rule, "line": line, "severity": 2}]}

    def test_skipped_when_the_repo_has_no_config(self):
        root = self.repo({"src/a.js": "x\n"})
        self.shim("eslint", [])
        result = detect.detect(root, self.checks({"id": "js-empty-001", "method": "eslint", "ref": "no-empty"}))
        self.assertIn("no eslint config", result["skipped"][0]["reason"])
        self.assertFalse((self.bin / "eslint.argv").exists())

    def test_runs_with_a_root_config_and_filters_by_rule(self):
        root = self.repo({"eslint.config.js": "export default []\n", "src/a.js": "x\n", "src/b.js": "x\n"})
        self.shim("eslint", [self.report(root, "src/a.js", "no-empty", 4), self.report(root, "src/b.js", "no-undef", 1),
                             {"filePath": os.path.join(root, "src/b.js"), "messages": [{"ruleId": None, "line": 1}]}], code=1)
        result = detect.detect(root, self.checks({"id": "js-empty-001", "method": "eslint", "ref": "no-empty"}))
        (check,) = result["checks"]
        self.assertEqual((check["diagnostics"], check["hits"]), (1, 1))
        (argv,) = self.argv_log("eslint")
        self.assertEqual(argv, [".", "--format", "json", "--no-cache", "--rule", "no-empty: error"])

    def test_package_json_config_counts_and_local_binary_wins(self):
        root = self.repo({"package.json": '{"eslintConfig": {"root": true}}\n', "src/a.js": "x\n"})
        self.shim("eslint", [])
        local = Path(root, "node_modules", ".bin")
        self.shim("eslint", [self.report(root, "src/a.js", "no-empty", 1)], directory=local)
        result = detect.detect(root, self.checks({"id": "js-empty-001", "method": "eslint", "ref": "no-empty"}))
        self.assertEqual(result["checks"][0]["hits"], 1)
        self.assertFalse((self.bin / "eslint.argv").exists())

    def test_nested_config_is_not_a_root_config(self):
        root = self.repo({"packages/a/eslint.config.js": "x\n", "package.json": "{}\n"})
        self.shim("eslint", [])
        result = detect.detect(root, self.checks({"id": "js-empty-001", "method": "eslint", "ref": "no-empty"}))
        self.assertEqual(len(result["skipped"]), 1)


class AstGrep(DetectCase):
    @staticmethod
    def match(path, line):
        return {"file": path, "range": {"start": {"line": line, "column": 0}}, "ruleId": "r", "text": "x"}

    def test_lines_become_one_based_and_nonzero_exit_is_ok(self):
        root = self.repo({"src/a.ts": "x\n", "tests/a.ts": "x\n"})
        self.shim("ast-grep", [self.match("src/a.ts", 0), self.match("src/a.ts", 0), self.match("tests/a.ts", 4)], code=1)
        (check,) = detect.detect(root, self.checks({"id": "ts-a-001", "method": "ast-grep", "ref": "rule.yml"}))["checks"]
        self.assertEqual((check["diagnostics"], check["hits"], check["excluded"]), (3, 1, {"test": 1}))
        self.assertEqual(check["sites"], [{"file": "src/a.ts", "line": 1}])
        (argv,) = self.argv_log("ast-grep")
        self.assertEqual(argv[:2], ["scan", "--rule"])
        self.assertEqual(Path(argv[2]).name, "rule.yml")
        self.assertTrue(os.path.isabs(argv[2]))

    def test_one_broken_rule_does_not_hide_the_others(self):
        root = self.repo({"src/a.ts": "x\n"})
        self.shim("ast-grep", "oops", code=2)
        result = detect.detect(root, self.checks({"id": "ts-a-001", "method": "ast-grep", "ref": "rule.yml"}))
        self.assertEqual(result["skipped"][0]["id"], "ts-a-001")

    def test_counter_example_comes_from_the_counter_rule(self):
        root = self.repo({"src/a.py": "x\n", "src/ok.py": "x\n"})
        self.shim("ruff", [self.ruff_item(root, "src/a.py", "E722", 1)])
        self.shim("ast-grep", [self.match("src/ok.py", 6)], code=1)
        (check,) = detect.detect(root, self.checks(
            {"id": "py-a-001", "method": "ruff", "ref": "E722", "counter": "good.yml"}))["checks"]
        self.assertEqual(check["counter_example"], {"file": "src/ok.py", "line": 7})
        (argv,) = self.argv_log("ast-grep")
        self.assertEqual(Path(argv[2]).name, "good.yml")

    def test_counter_example_in_a_test_file_does_not_count(self):
        root = self.repo({"src/a.py": "x\n", "tests/ok.py": "x\n"})
        self.shim("ruff", [])
        self.shim("ast-grep", [self.match("tests/ok.py", 0)], code=1)
        (check,) = detect.detect(root, self.checks(
            {"id": "py-a-001", "method": "ruff", "ref": "E722", "counter": "good.yml"}))["checks"]
        self.assertIsNone(check["counter_example"])

    def test_missing_ast_grep_leaves_the_counter_example_empty_and_says_so(self):
        root = self.repo({"src/a.py": "x\n"})
        self.shim("ruff", [self.ruff_item(root, "src/a.py", "E722", 1)])
        result = detect.detect(root, self.checks(
            {"id": "py-a-001", "method": "ruff", "ref": "E722", "counter": "good.yml"}))
        self.assertEqual(result["checks"][0]["hits"], 1)
        self.assertIsNone(result["checks"][0]["counter_example"])
        self.assertEqual(result["tools"]["ast-grep"]["status"], "skipped")


class ChecksFile(DetectCase):
    def load(self, text):
        path = self.scratch / "bad.yaml"
        path.write_text(text)
        (self.scratch / "rule.yml").write_text("id: r\n")
        return detect.load_checks([str(path)])

    def test_rejects_bad_input_with_a_message(self):
        good = "- id: py-a-001\n  severity: high\n  detection:\n    method: ruff\n    ref: E722\n"
        self.assertEqual(self.load(good)[0]["refs"], ["E722"])
        cases = {
            "severity": good.replace("high", "urgent"),
            "detection.method": good.replace("ruff", "pylint"),
            "detection.ref": good.replace("ref: E722", 'ref: ""'),
            "not a rule file": good.replace("ruff", "ast-grep").replace("E722", "missing.yml"),
            "duplicate": good + good,
            "sequence": "id: x\n",
        }
        for needle, text in cases.items():
            with self.assertRaises(SystemExit, msg=needle) as raised:
                self.load(text)
            self.assertIn(needle, str(raised.exception))

    def test_catalog_mapping_with_entries_is_read(self):
        text = ("language: python\ntested_with:\n  ruff: \"0.17.4\"\nentries:\n"
                "  - id: py-a-001\n    severity: high\n    detection:\n      method: ruff\n      ref: E722\n")
        self.assertEqual([c["id"] for c in self.load(text)], ["py-a-001"])

    def test_extra_catalog_keys_are_ignored(self):
        text = ("- id: py-a-001\n  title: Anything\n  severity: low\n  tier: advisory\n"
                "  detection:\n    method: ruff\n    ref: E722\n    tests: x\n")
        self.assertEqual(self.load(text)[0]["severity"], "low")


class CommandLine(DetectCase):
    def run_cli(self, *args, env=None):
        return subprocess.run([sys.executable, "-B", str(SCRIPTS / "detect.py"), *args],
                              capture_output=True, text=True, env=env)

    def test_prints_json_and_a_note_for_a_missing_tool(self):
        root = self.repo({"src/a.py": "x = 1\n"})
        self.checks({"id": "py-a-001", "method": "ruff", "ref": "E722"})
        env = dict(os.environ, PATH=os.pathsep.join([str(self.scratch / "empty"), os.path.dirname(subprocess.check_output(["which", "git"], text=True).strip())]))
        out = self.run_cli(root, "--checks", str(self.scratch / "checks.yaml"), env=env)
        self.assertEqual(out.returncode, 2, out.stderr)  # the tool is missing: inconclusive, not clean
        self.assertEqual(json.loads(out.stdout)["skipped"][0]["id"], "py-a-001")
        self.assertIn("detect: ruff skipped: ruff is not installed", out.stderr)

    def test_scope_outside_the_repository_is_refused(self):
        root = self.repo({"src/a.py": "x = 1\n"})
        self.checks({"id": "py-a-001", "method": "ruff", "ref": "E722"})
        out = self.run_cli(root, "--checks", str(self.scratch / "checks.yaml"), "--scope", "../elsewhere")
        self.assertEqual(out.returncode, 2)
        self.assertIn("inside the repository", out.stderr)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_scope_that_does_not_exist_is_refused_not_reported_as_clean(self):
        root = self.repo({"src/a.py": "x = 1\n"})
        self.checks({"id": "py-a-001", "method": "ruff", "ref": "E722"})
        out = self.run_cli(root, "--checks", str(self.scratch / "checks.yaml"), "--scope", "sr")
        self.assertEqual(out.returncode, 2)
        self.assertEqual(out.stdout, "")
        self.assertIn("--scope sr does not exist in the repository", out.stderr)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_scope_that_exists_is_still_accepted(self):
        root = self.repo({"src/a.py": "x = 1\n"})
        self.checks({"id": "py-a-001", "method": "ruff", "ref": "E722"})
        self.shim("ruff", [])
        env = dict(os.environ, PATH=os.pathsep.join([str(self.bin), os.environ["PATH"]]))
        out = self.run_cli(root, "--checks", str(self.scratch / "checks.yaml"), "--scope", "src", env=env)
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertEqual(json.loads(out.stdout)["scope"], "src")

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_skip_tool_does_not_run_that_tool_and_says_why(self):
        root = self.repo({"eslint.config.js": "export default []\n", "src/a.js": "x\n", "src/a.py": "x = 1\n"})
        self.checks({"id": "js-empty-001", "method": "eslint", "ref": "no-empty"},
                    {"id": "py-a-001", "method": "ruff", "ref": "E722"})
        self.shim("eslint", [])
        self.shim("ruff", [])
        env = dict(os.environ, PATH=os.pathsep.join([str(self.bin), os.environ["PATH"]]))
        out = self.run_cli(root, "--checks", str(self.scratch / "checks.yaml"), "--skip-tool", "eslint", env=env)
        self.assertEqual(out.returncode, 2, out.stderr)  # eslint was skipped at the user's request: not a clean run
        result = json.loads(out.stdout)
        self.assertFalse((self.bin / "eslint.argv").exists())
        self.assertTrue((self.bin / "ruff.argv").exists())
        self.assertEqual([(c["id"], c["reason"]) for c in result["skipped"]],
                         [("js-empty-001", "skipped: not run at the user's request")])
        self.assertEqual([c["id"] for c in result["checks"]], ["py-a-001"])
        self.assertIn("detect: eslint skipped: not run at the user's request", out.stderr)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_skip_tool_refuses_an_unknown_tool_name(self):
        root = self.repo({"src/a.py": "x = 1\n"})
        self.checks({"id": "py-a-001", "method": "ruff", "ref": "E722"})
        out = self.run_cli(root, "--checks", str(self.scratch / "checks.yaml"), "--skip-tool", "pylint")
        self.assertEqual(out.returncode, 2)
        self.assertIn("invalid choice", out.stderr)


if __name__ == "__main__":
    unittest.main()
