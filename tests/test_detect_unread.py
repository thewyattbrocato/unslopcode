"""detect says what it could not read: unparsed files, a selector the tool does not know, the site cap.

Two kinds of test. The shim tests give detect a stand-in for ruff or eslint that prints what the real
tool prints (the shapes below were taken from ruff 0.17.2 and eslint 10.13.0 runs) and need no tool.
The real-tool tests run the command line on a throwaway repository and are skipped when the tool is
not on PATH; `make check` says how many were skipped.
"""
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from gitrepo import RepoCase
from helpers import SCRIPTS
from test_detect import DetectCase
import toolskip
import detect

RUFF_CHECKS = """- id: x-bare-except
  severity: high
  detection:
    method: ruff
    ref: E722
"""
SYNTAX = "Expected a parameter or the end of the parameter list"
RUFF_SELECTOR_SHIM = """#!{python}
import json, os, sys, time
here = os.path.dirname(os.path.abspath(__file__))
argv = sys.argv[1:]
if argv == ["--version"]:
    print("ruff 0.17.2")
    sys.exit(0)
with open(os.path.join(here, "ruff.argv"), "a") as log:
    log.write(json.dumps(argv) + "\\n")
if os.path.exists(os.path.join(here, "hang")):
    time.sleep(30)
selected = argv[argv.index("--select") + 1].split(",")
for code in selected:
    if code not in ("E722", "S110"):
        sys.stderr.write("ruff failed\\n  Cause: Unknown rule selector `%s` in `select` from the CLI\\n" % code)
        sys.exit(2)
print(json.dumps([
    {{"code": code, "filename": os.path.join({root!r}, "src/a.py"), "location": {{"row": 3, "column": 1}}, "message": "m"}}
    for code in selected
]))
"""


def syntax_error(root, path, row=1, code="invalid-syntax", message=SYNTAX):
    return {"cell": None, "code": code, "filename": os.path.join(root, path), "fix": None,
            "location": {"row": row, "column": 7}, "message": message, "name": "invalid-syntax"}


class UnparsedFiles(DetectCase):
    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_ruff_syntax_errors_are_listed_once_per_file_and_leave_the_counts_alone(self):
        root = self.repo({"src/ok.py": "x = 1\n", "src/broken.py": "x = 1\n", "src/old.py": "x = 1\n"})
        self.shim("ruff", [
            self.ruff_item(root, "src/ok.py", "E722", 3),
            syntax_error(root, "src/broken.py", row=4), syntax_error(root, "src/broken.py", row=1, message="Expected `)`"),
            syntax_error(root, "src/old.py", code=None, message="old ruff reports no code"),  # ruff before 0.12 or so
        ])
        result = detect.detect(root, self.checks({"id": "py-err-001", "method": "ruff", "ref": "E722"}))
        self.assertEqual(result["unparsed"], [
            {"tool": "ruff", "file": "src/broken.py", "line": 1, "message": "Expected `)`"},
            {"tool": "ruff", "file": "src/old.py", "line": 1, "message": "old ruff reports no code"},
        ])
        self.assertEqual(result["unparsed_excluded"], {})
        (check,) = result["checks"]
        self.assertEqual((check["diagnostics"], check["hits"]), (1, 1))
        self.assertEqual(result["tools"]["ruff"]["status"], "ok")

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_unparsed_files_that_are_not_source_are_counted_not_listed(self):
        root = self.repo({"src/a.py": "x = 1\n", "tests/test_a.py": "x = 1\n", "vendor/v.py": "x = 1\n",
                          "gen/g.py": "# @generated\n"})
        self.shim("ruff", [syntax_error(root, path) for path in
                           ("src/a.py", "tests/test_a.py", "vendor/v.py", "gen/g.py", "untracked.py")])
        result = detect.detect(root, self.checks({"id": "py-err-001", "method": "ruff", "ref": "E722"}))
        self.assertEqual([entry["file"] for entry in result["unparsed"]], ["src/a.py", "tests/test_a.py"])
        self.assertEqual(result["unparsed_excluded"], {"generated": 1, "untracked": 1, "vendored": 1})

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_eslint_parsing_errors_are_listed_and_other_rule_less_messages_are_not(self):
        root = self.repo({"eslint.config.js": "x\n", "src/typed.ts": "x\n", "src/ignored.ts": "x\n", "src/a.ts": "x\n"})
        self.shim("eslint", [
            {"filePath": os.path.join(root, "src/typed.ts"), "messages": [
                {"ruleId": None, "fatal": True, "severity": 2, "message": "Parsing error: Unexpected token :", "line": 1, "column": 16}]},
            {"filePath": os.path.join(root, "src/ignored.ts"), "messages": [
                {"ruleId": None, "severity": 1, "message": "File ignored because of a matching ignore pattern.", "line": 0}]},
            {"filePath": os.path.join(root, "src/a.ts"), "messages": [
                {"ruleId": "no-empty", "severity": 2, "message": "Empty block statement.", "line": 2}]},
        ], code=1)
        result = detect.detect(root, self.checks({"id": "ts-err-001", "method": "eslint", "ref": "no-empty"}))
        self.assertEqual(result["unparsed"], [
            {"tool": "eslint", "file": "src/typed.ts", "line": 1, "message": "Parsing error: Unexpected token :"}])
        self.assertEqual(result["checks"][0]["hits"], 1)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_nothing_unparsed_means_an_empty_list_and_no_stderr_line(self):
        root = self.repo({"src/a.py": "x = 1\n"})
        self.shim("ruff", [self.ruff_item(root, "src/a.py", "E722", 1)])
        result = detect.detect(root, self.checks({"id": "py-err-001", "method": "ruff", "ref": "E722"}))
        self.assertEqual((result["unparsed"], result["unparsed_excluded"]), ([], {}))

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_the_command_line_says_so_on_stderr(self):
        root = self.repo({"src/a.py": "x = 1\n", "src/b.py": "x = 1\n"})
        self.shim("ruff", [syntax_error(root, "src/a.py"), syntax_error(root, "src/b.py", row=2)])
        (self.scratch / "checks.yaml").write_text(RUFF_CHECKS)
        env = dict(os.environ, PATH=os.pathsep.join([str(self.bin), os.environ["PATH"]]))
        out = subprocess.run([sys.executable, "-B", str(SCRIPTS / "detect.py"), root, "--checks", str(self.scratch / "checks.yaml")],
                             capture_output=True, text=True, env=env)
        self.assertEqual(out.returncode, 2, out.stderr)  # two files no check read: inconclusive
        self.assertEqual([entry["file"] for entry in json.loads(out.stdout)["unparsed"]], ["src/a.py", "src/b.py"])
        self.assertIn('detect: ruff could not read or parse 2 files, so no check read them: "src/a.py", "src/b.py"', out.stderr)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_long_list_is_cut_on_stderr_but_not_below_twenty_in_the_output(self):
        names = [f"src/m{n}.py" for n in range(8)]
        root = self.repo({name: "x = 1\n" for name in names})
        self.shim("ruff", [syntax_error(root, name) for name in names])
        (self.scratch / "checks.yaml").write_text(RUFF_CHECKS)
        env = dict(os.environ, PATH=os.pathsep.join([str(self.bin), os.environ["PATH"]]))
        out = subprocess.run([sys.executable, "-B", str(SCRIPTS / "detect.py"), root, "--checks", str(self.scratch / "checks.yaml")],
                             capture_output=True, text=True, env=env)
        self.assertEqual(len(json.loads(out.stdout)["unparsed"]), 8)
        self.assertIn("could not read or parse 8 files", out.stderr)
        self.assertIn('"src/m4.py" and 3 more', out.stderr)
        self.assertNotIn("src/m5.py", out.stderr)


class OneUnknownSelector(DetectCase):
    def selector_shim(self, root):
        path = self.bin / "ruff"
        path.write_text(RUFF_SELECTOR_SHIM.format(python=sys.executable, root=root))
        path.chmod(0o755)

    def two_checks(self):
        return self.checks({"id": "x-good", "severity": "high", "method": "ruff", "ref": "E722"},
                           {"id": "x-newer", "severity": "low", "method": "ruff", "ref": "ZZZ999"})

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_the_checks_the_tool_can_run_still_run(self):
        root = self.repo({"src/a.py": "x = 1\n"})
        self.selector_shim(root)
        result = detect.detect(root, self.two_checks())
        self.assertEqual([(c["id"], c["hits"]) for c in result["checks"]], [("x-good", 1)])
        self.assertEqual([s["id"] for s in result["skipped"]], ["x-newer"])
        self.assertIn("Unknown rule selector `ZZZ999`", result["skipped"][0]["reason"])
        self.assertEqual(result["tools"]["ruff"]["status"], "partial")

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_when_no_check_can_run_the_tool_is_failed(self):
        root = self.repo({"src/a.py": "x = 1\n"})
        self.selector_shim(root)
        result = detect.detect(root, self.checks({"id": "x-a", "method": "ruff", "ref": "ZZZ998"},
                                                 {"id": "x-b", "method": "ruff", "ref": "ZZZ999"}))
        self.assertEqual(result["checks"], [])
        self.assertEqual({s["id"] for s in result["skipped"]}, {"x-a", "x-b"})
        self.assertEqual(result["tools"]["ruff"]["status"], "failed")

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_timeout_is_not_retried_check_by_check(self):
        root = self.repo({"src/a.py": "x = 1\n"})
        self.selector_shim(root)
        (self.bin / "hang").write_text("")
        result = detect.detect(root, self.two_checks(), timeout=1)
        self.assertEqual(len(self.argv_log("ruff")), 1, "one timeout, not one per check")
        self.assertEqual({s["id"] for s in result["skipped"]}, {"x-good", "x-newer"})
        self.assertIn("timed out", result["skipped"][0]["reason"])


class EslintFailure(DetectCase):
    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_one_failing_eslint_run_skips_every_eslint_check_and_is_not_repeated_per_check(self):
        # README: a rule the loaded config cannot resolve fails eslint's whole run, so every eslint check is skipped;
        # starting eslint once for each check would cost a start-up each for the same failure
        root = self.repo({"eslint.config.js": "x\n", "src/a.ts": "x\n"})
        self.shim("eslint", "", code=2)
        result = detect.detect(root, self.checks({"id": "x-a", "method": "eslint", "ref": "no-empty"},
                                                 {"id": "x-b", "method": "eslint", "ref": "no-undef"}))
        self.assertEqual(len(self.argv_log("eslint")), 1)
        self.assertEqual({s["id"] for s in result["skipped"]}, {"x-a", "x-b"})
        self.assertEqual((result["checks"], result["tools"]["eslint"]["status"]), ([], "failed"))


class SiteCap(DetectCase):
    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_card_lists_at_most_three_sites_and_counts_them_all(self):
        # proposal-card.md: "detect `sites` (at most 3)". The number is written out here on purpose.
        root = self.repo({"src/a.py": "x = 1\n"})
        self.shim("ruff", [self.ruff_item(root, "src/a.py", "E722", n) for n in range(9, 0, -1)])
        (self.scratch / "checks.yaml").write_text(RUFF_CHECKS)
        env = dict(os.environ, PATH=os.pathsep.join([str(self.bin), os.environ["PATH"]]))
        out = subprocess.run([sys.executable, "-B", str(SCRIPTS / "detect.py"), root, "--checks", str(self.scratch / "checks.yaml")],
                             capture_output=True, text=True, env=env)
        (check,) = json.loads(out.stdout)["checks"]
        self.assertEqual(check["hits"], 9)
        self.assertEqual(check["sites"], [{"file": "src/a.py", "line": n} for n in (1, 2, 3)])


@toolskip.skip_unless_on_path("ruff")
class RealRuff(RepoCase):
    def run_detect(self, root, checks_text):
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        checks = Path(scratch.name, "checks.yaml")
        checks.write_text(checks_text)
        out = subprocess.run([sys.executable, "-B", str(SCRIPTS / "detect.py"), root, "--checks", str(checks)],
                             capture_output=True, text=True)
        self.assertEqual(out.returncode, 2, out.stderr)  # every run here leaves a file unread or a check skipped: inconclusive
        return json.loads(out.stdout), out.stderr

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_files_ruff_cannot_parse_are_named(self):
        root = self.repo({
            "src/broken.py": "def f(:\n    pass\n",
            "src/ok.py": "try:\n    1\nexcept:\n    pass\n",
            "src/both.py": "try:\n    1\nexcept:\n    pass\ndef g(:\n   pass\n",
        })
        result, stderr = self.run_detect(root, RUFF_CHECKS)
        self.assertEqual([(u["tool"], u["file"]) for u in result["unparsed"]],
                         [("ruff", "src/both.py"), ("ruff", "src/broken.py")])
        (check,) = result["checks"]
        self.assertEqual(check["hits"], 1)  # only src/ok.py: the bare except in both.py was never read
        self.assertIn("could not read or parse 2 files", stderr)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_one_selector_this_ruff_does_not_know_does_not_hide_the_rest(self):
        root = self.repo({"a.py": "try:\n    1\nexcept:\n    pass\n"})
        result, _ = self.run_detect(root, RUFF_CHECKS + "- id: x-newer-than-installed-ruff\n  severity: low\n"
                                    "  detection:\n    method: ruff\n    ref: ZZZ999\n")
        self.assertEqual([(c["id"], c["hits"]) for c in result["checks"]], [("x-bare-except", 1)])
        self.assertEqual([s["id"] for s in result["skipped"]], ["x-newer-than-installed-ruff"])
        self.assertIn("ZZZ999", result["skipped"][0]["reason"])


@toolskip.skip_unless_on_path("eslint")
class RealEslint(RepoCase):
    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_file_eslint_cannot_parse_is_named(self):
        root = self.repo({
            "eslint.config.js": 'module.exports = [{ files: ["**/*.ts"], languageOptions: { ecmaVersion: "latest", '
                                'sourceType: "commonjs" }, rules: {} }];\n',
            "src/typed.ts": "function f(a: number): void {\n  try { g(); } catch (e) {}\n}\n",
            "src/plain.ts": "function f(a) {\n  try { g(); } catch (e) {}\n}\n",
        })
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        checks = Path(scratch.name, "checks.yaml")
        checks.write_text("- id: x-no-empty\n  severity: high\n  detection:\n    method: eslint\n    ref: no-empty\n")
        out = subprocess.run([sys.executable, "-B", str(SCRIPTS / "detect.py"), root, "--checks", str(checks)],
                             capture_output=True, text=True)
        self.assertEqual(out.returncode, 2, out.stderr)  # one file eslint could not parse: inconclusive
        result = json.loads(out.stdout)
        self.assertEqual([(u["tool"], u["file"]) for u in result["unparsed"]], [("eslint", "src/typed.ts")])
        self.assertTrue(result["unparsed"][0]["message"].startswith("Parsing error"))
        self.assertEqual(result["checks"][0]["hits"], 1)  # src/plain.ts only
        self.assertIn("could not read or parse 1 file", out.stderr)


if __name__ == "__main__":
    unittest.main()
