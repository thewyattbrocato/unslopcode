"""detect's exit status: 0 clean, 1 findings, 2 inconclusive, and the reasons that make a run inconclusive.

Every test runs the detect command line on a throwaway git repository and reads its exit status and its JSON.
The expected values are counted by hand from the files each test writes: the line of each planted `except:` is
written next to the file, not read back from detect. Tests that need a real checker are skipped, and counted, when
that checker is not on PATH (tests/toolskip.py).
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import textwrap
import unittest
from pathlib import Path

from gitrepo import RepoCase
from helpers import SCRIPTS
import toolskip

# Three bare handlers: the `except:` lines are 4, 11 and 18 of this file, counted by hand.
THREE_BARE = textwrap.dedent("""\
    def load(path):
        try:
            return open(path).read()
        except:
            return ""


    def parse(text):
        try:
            return int(text)
        except:
            return 0


    def run():
        try:
            load("x")
        except:
            pass
    """)
NAMED_ONLY = THREE_BARE.replace("except:", "except OSError:")
RUFF_CHECK = textwrap.dedent("""\
    - id: py-err-001
      severity: high
      detection:
        method: ruff
        ref: "E722"
      keep_when:
        - "The handler is a bare except that swallows the error."
      drop_when:
        - "The handler logs the traceback and re-raises."
    """)
SLOW_SCRIPT = "import time\ntime.sleep(30)\n"


def detect_command(root, checks, *extra, env=None):
    return subprocess.run([sys.executable, "-B", str(SCRIPTS / "detect.py"), root, "--checks", str(checks), *extra],
                          capture_output=True, text=True, env=env, timeout=120)


class StatusCase(RepoCase):
    def checks_file(self, text=RUFF_CHECK, extra_files=None):
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        directory = Path(scratch.name)
        for name, body in (extra_files or {}).items():
            (directory / name).write_text(body)
        path = directory / "checks.yaml"
        path.write_text(text)
        return path

    def run_json(self, root, checks, *extra, env=None):
        done = detect_command(root, checks, *extra, env=env)
        self.assertTrue(done.stdout.strip(), done.stderr)
        return done, json.loads(done.stdout)


@toolskip.skip_unless_on_path("ruff")
class CleanAndFindings(StatusCase):
    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_clean_repository_exits_0_with_no_findings_and_no_reasons(self):
        root = self.repo({"src/app.py": NAMED_ONLY})
        done, result = self.run_json(root, self.checks_file())
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual((result["status"], result["reasons"]), ("clean", []))
        (check,) = result["checks"]
        self.assertEqual((check["hits"], check["sites"]), (0, []))

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_three_planted_findings_exit_1_with_exactly_those_three_sites(self):
        root = self.repo({"src/app.py": THREE_BARE})
        done, result = self.run_json(root, self.checks_file())
        self.assertEqual(done.returncode, 1, done.stderr)
        self.assertEqual((result["status"], result["reasons"]), ("findings", []))
        (check,) = result["checks"]
        self.assertEqual(check["hits"], 3)
        self.assertEqual([(site["file"], site["line"]) for site in check["sites"]],
                         [("src/app.py", 4), ("src/app.py", 11), ("src/app.py", 18)])


class MissingTool(StatusCase):
    def bare_path(self):
        """A PATH that holds git and nothing else, so no checker is found."""
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        folder = Path(scratch.name)
        os.symlink(shutil.which("git"), folder / "git")
        return {**os.environ, "PATH": str(folder)}

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_missing_tool_exits_2_names_the_tool_and_is_not_reported_as_clean(self):
        root = self.repo({"src/app.py": NAMED_ONLY})
        done, result = self.run_json(root, self.checks_file(), env=self.bare_path())
        self.assertEqual(done.returncode, 2, done.stderr)
        self.assertEqual(result["status"], "inconclusive")
        self.assertEqual([(r["kind"], r["tool"], r["checks"]) for r in result["reasons"]],
                         [("tool-missing", "ruff", ["py-err-001"])])
        self.assertEqual(result["checks"], [], "a check that did not run has no zero count")
        self.assertEqual([item["id"] for item in result["skipped"]], ["py-err-001"])


@toolskip.skip_unless_on_path("ruff")
class FilesNoCheckRead(StatusCase):
    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_an_unparseable_file_exits_2_even_when_every_other_file_is_clean(self):
        root = self.repo({"src/ok.py": NAMED_ONLY, "src/broken.py": "def (:\n"})
        done, result = self.run_json(root, self.checks_file())
        self.assertEqual(done.returncode, 2, done.stderr)
        self.assertEqual(result["status"], "inconclusive")
        self.assertEqual([(r["kind"], r["tool"], r["count"]) for r in result["reasons"]], [("unparsed", "ruff", 1)])
        self.assertEqual([entry["file"] for entry in result["unparsed"]], ["src/broken.py"])
        self.assertEqual(result["checks"][0]["hits"], 0)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_an_unparseable_file_beside_planted_findings_exits_2_and_still_lists_the_findings(self):
        root = self.repo({"src/app.py": THREE_BARE, "src/broken.py": "def (:\n"})
        done, result = self.run_json(root, self.checks_file())
        self.assertEqual(done.returncode, 2, done.stderr)
        self.assertEqual(result["status"], "inconclusive")
        (check,) = result["checks"]
        self.assertEqual([(site["file"], site["line"]) for site in check["sites"]],
                         [("src/app.py", 4), ("src/app.py", 11), ("src/app.py", 18)])
        self.assertEqual([r["kind"] for r in result["reasons"]], ["unparsed"])


@toolskip.skip_unless_on_path("ruff")
class ToolTooOld(StatusCase):
    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_rule_code_the_installed_ruff_does_not_know_exits_2_as_too_old(self):
        root = self.repo({"src/app.py": THREE_BARE})
        checks = self.checks_file(RUFF_CHECK.replace('ref: "E722"', 'ref: "ZZZ999"'))
        done, result = self.run_json(root, checks)
        self.assertEqual(done.returncode, 2, done.stderr)
        self.assertEqual([(r["kind"], r["tool"]) for r in result["reasons"]], [("tool-too-old", "ruff")])
        self.assertEqual(result["checks"], [])


@toolskip.skip_unless_on_path("ast-grep")
class RuleDoesNotCompile(StatusCase):
    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_an_ast_grep_rule_that_does_not_compile_exits_2_and_names_the_rule(self):
        root = self.repo({"src/app.py": THREE_BARE})
        checks = self.checks_file(
            "- id: py-bad-001\n  severity: low\n  detection:\n    method: ast-grep\n    ref: \"bad.yml\"\n",
            {"bad.yml": "id: bad-rule\nlanguage: Python\nrule:\n  nonsense: 1\n"})
        done, result = self.run_json(root, checks)
        self.assertEqual(done.returncode, 2, done.stderr)
        self.assertEqual([(r["kind"], r["tool"], r["checks"]) for r in result["reasons"]],
                         [("rule-failed", "ast-grep", ["py-bad-001"])])
        self.assertEqual(result["checks"], [])


class TimedOut(StatusCase):
    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_check_that_runs_past_the_timeout_exits_2_with_a_timeout_reason(self):
        root = self.repo({"src/app.py": NAMED_ONLY})
        checks = self.checks_file(
            "- id: py-slow-001\n  severity: low\n  detection:\n    method: script\n    ref: \"slow.py\"\n",
            {"slow.py": SLOW_SCRIPT})
        done, result = self.run_json(root, checks, "--timeout", "1")
        self.assertEqual(done.returncode, 2, done.stderr)
        self.assertEqual([(r["kind"], r["tool"], r["checks"]) for r in result["reasons"]],
                         [("timeout", "script", ["py-slow-001"])])
        self.assertEqual(result["checks"], [])


@toolskip.skip_unless_on_path("ruff")
class ToolFailureMessage(StatusCase):
    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_failed_ruff_run_names_ruff_once_on_stderr_and_the_json_note_is_unchanged(self):
        # ruff refuses a line-length that is not a number and exits 2; its own message names the bad value.
        root = self.repo({"src/app.py": NAMED_ONLY, "pyproject.toml": '[tool.ruff]\nline-length = "wide"\n'})
        done, result = self.run_json(root, self.checks_file())
        self.assertEqual(done.returncode, 2, done.stderr)
        first = done.stderr.splitlines()[0]
        self.assertTrue(first.startswith("detect: ruff exited 2: "), first)
        self.assertNotIn("ruff ruff", done.stderr)
        self.assertTrue(result["tools"]["ruff"]["note"].startswith("ruff exited 2: "), result["tools"]["ruff"]["note"])


@toolskip.skip_unless_on_path("ruff")
class SkippedOnRequest(StatusCase):
    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_tool_skipped_at_the_users_request_is_not_a_clean_run(self):
        root = self.repo({"src/app.py": NAMED_ONLY})
        done, result = self.run_json(root, self.checks_file(), "--skip-tool", "ruff")
        self.assertEqual(done.returncode, 2, done.stderr)
        self.assertEqual([(r["kind"], r["tool"]) for r in result["reasons"]], [("skipped-by-request", "ruff")])


# The skill's own check script for py-err-005, run through detect the way the catalog runs it. In this file the handler
# for ValueError (line 5) comes after the one for Exception, which already catches it: one finding, on line 5.
HANDLER_ORDER = "try:\n    int('1')\nexcept Exception:\n    pass\nexcept ValueError:\n    pass\n"
SCRIPT_CHECK = (SCRIPTS.parent / "assets" / "catalog" / "python" / "py-err-005" / "check.py")
SCRIPT_ENTRY = f'- id: py-err-005\n  severity: high\n  detection:\n    method: script\n    ref: "{SCRIPT_CHECK}"\n'


class ScriptChecks(StatusCase):
    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_clean_tree_exits_0_and_one_planted_finding_exits_1(self):
        clean = self.repo({"src/ok.py": "x = 1\n"})
        done, result = self.run_json(clean, self.checks_file(SCRIPT_ENTRY))
        self.assertEqual((done.returncode, result["status"], result["reasons"]), (0, "clean", []), done.stderr)
        planted = self.repo({"src/bad.py": HANDLER_ORDER, "src/ok.py": "x = 1\n"})
        done, result = self.run_json(planted, self.checks_file(SCRIPT_ENTRY))
        self.assertEqual((done.returncode, result["status"]), (1, "findings"), done.stderr)
        self.assertEqual([(s["file"], s["line"]) for s in result["checks"][0]["sites"]], [("src/bad.py", 5)])

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_file_the_script_could_not_check_exits_2_and_still_lists_the_finding(self):
        root = self.repo({"src/bad.py": HANDLER_ORDER, "src/broken.py": "def (:\n"})
        done, result = self.run_json(root, self.checks_file(SCRIPT_ENTRY))
        self.assertEqual(done.returncode, 2, done.stderr)
        self.assertEqual(result["status"], "inconclusive")
        self.assertEqual([(r["kind"], r["tool"], r["checks"], r["count"]) for r in result["reasons"]],
                         [("unchecked", "script", ["py-err-005"], 1)])
        self.assertEqual([(s["file"], s["line"]) for s in result["checks"][0]["sites"]], [("src/bad.py", 5)])
        self.assertEqual(result["checks"][0]["unchecked"], 1)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_nothing_readable_at_all_is_not_clean(self):
        root = self.repo({"src/broken.py": "def (:\n"})
        done, result = self.run_json(root, self.checks_file(SCRIPT_ENTRY))
        self.assertEqual((done.returncode, result["status"]), (2, "inconclusive"), done.stderr)
        self.assertEqual(result["checks"][0]["hits"], 0)


class NotARepository(StatusCase):
    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_directory_that_is_not_a_git_repository_exits_2_with_git_s_message_and_no_report(self):
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        done = detect_command(scratch.name, self.checks_file())
        self.assertEqual(done.returncode, 2)
        self.assertIn("not a git repository", done.stderr)
        self.assertEqual(done.stdout, "")


class UnreadableChecksFile(StatusCase):
    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_checks_file_detect_cannot_load_exits_2_with_its_message_and_no_report(self):
        root = self.repo({"src/app.py": NAMED_ONLY})
        done = detect_command(root, self.checks_file("- id: x\n  severity: low\n"))
        self.assertEqual(done.returncode, 2)
        self.assertIn("needs id and detection", done.stderr)
        self.assertEqual(done.stdout, "")


if __name__ == "__main__":
    unittest.main()
