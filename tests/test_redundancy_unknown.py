"""When the screen cannot tell, it says unknown with a reason, exits 2 and never reports a rule as enforced.

Ruff absent from PATH, a configuration ruff cannot read, a ruff that fails or does not finish, and an automation file
the screen cannot read are all real situations, so they are built for real where a repository can make them (a corrupt
pyproject.toml, a symlinked workflow, a PATH with no ruff) and with a stand-in `ruff` program only where it cannot (a
timeout, a crash).
"""
# Assisted-by: Claude Code (agent worker), approved by the project owner
import os
import stat
import subprocess
import sys
import unittest

import toolskip
from redundancycli import PYPROJECT, WORKFLOW, RedundancyCase

ON_PATH = toolskip.skip_unless_on_path("ruff")
ENFORCED = {"enforced-and-run", "enforced-by-config"}


class Unknown(RedundancyCase):
    def stand_in(self, body: str) -> dict:
        """An environment whose `ruff` is a small program that behaves as `body` says (Python)."""
        folder = self.scratch / "standin"
        folder.mkdir(exist_ok=True)
        program = folder / "ruff"
        program.write_text(f"#!{sys.executable}\nimport sys, time\n{body}\n", encoding="utf-8")
        program.chmod(program.stat().st_mode | stat.S_IXUSR)
        return {"PATH": f"{folder}{os.pathsep}{os.environ['PATH']}"}

    def assert_unknown(self, done, report, kind, resolved=False):
        rule = self.rule(report, "py-err-001")
        self.assertEqual(rule["outcome"], "unknown", rule)
        self.assertNotIn(rule["outcome"], ENFORCED)
        self.assertIsNone(rule["card_line"])
        self.assertEqual(rule["codes"][0]["enabled"] is None, not resolved)  # ruff answered, or it did not
        self.assertEqual([reason["kind"] for reason in report["reasons"]], [kind], report["reasons"])
        self.assertEqual(report["reasons"][0]["checks"][0], "py-err-001")
        self.assertTrue(report["reasons"][0]["message"])
        self.assertEqual((done.returncode, report["status"]), (2, "inconclusive"))
        self.assertGreaterEqual(report["counts"]["unknown"], 1)

    def test_ruff_absent_from_path_is_unknown_with_a_reason_and_never_enforced(self):
        root = self.repo({"pyproject.toml": PYPROJECT, ".github/workflows/ci.yml": WORKFLOW})
        empty = self.scratch / "empty"
        empty.mkdir()
        done, report = self.screen(root, "--rule", "py-err-001", env={"PATH": str(empty)})
        self.assert_unknown(done, report, "tool-missing")
        self.assertEqual(report["ruff"]["status"], "missing")
        self.assertIn("ruff", report["reasons"][0]["message"])

    @ON_PATH
    def test_a_corrupt_configuration_is_unknown_with_ruffs_own_message(self):
        root = self.repo({"pyproject.toml": '[tool.ruff.lint]\nselect = ["E722"\n', ".github/workflows/ci.yml": WORKFLOW})
        done, report = self.screen(root, "--rule", "py-err-001")
        self.assert_unknown(done, report, "config-unreadable")
        self.assertIn("pyproject.toml", report["reasons"][0]["message"])
        self.assertEqual(report["ruff"]["status"], "failed")

    def test_a_ruff_that_fails_with_no_report_is_unknown_and_never_enforced(self):
        root = self.repo({"pyproject.toml": PYPROJECT, ".github/workflows/ci.yml": WORKFLOW})
        env = self.stand_in("sys.stderr.write('ruff failed\\n'); sys.exit(1) if sys.argv[1:] != ['--version'] else print('ruff 9.9.9')")
        done, report = self.screen(root, "--rule", "py-err-001", env=env)
        self.assert_unknown(done, report, "tool-failed")

    def test_a_ruff_that_does_not_finish_is_unknown_with_a_timeout_reason(self):
        root = self.repo({"pyproject.toml": PYPROJECT, ".github/workflows/ci.yml": WORKFLOW})
        env = self.stand_in("print('ruff 9.9.9') if sys.argv[1:] == ['--version'] else time.sleep(30)")
        done, report = self.screen(root, "--rule", "py-err-001", "--timeout", "1", env=env)
        self.assert_unknown(done, report, "timeout")

    def test_a_ruff_that_prints_settings_nobody_can_read_is_unknown_not_enforced(self):
        root = self.repo({"pyproject.toml": PYPROJECT, ".github/workflows/ci.yml": WORKFLOW})
        env = self.stand_in("print('ruff 9.9.9') if sys.argv[1:] == ['--version'] else print('Resolved settings: nothing useful')")
        done, report = self.screen(root, "--rule", "py-err-001", env=env)
        self.assert_unknown(done, report, "tool-failed")

    @ON_PATH
    def test_a_workflow_that_cannot_be_read_leaves_the_automation_unknown(self):
        root = self.repo({"pyproject.toml": PYPROJECT, "elsewhere.yml": WORKFLOW})
        (root / ".github" / "workflows").mkdir(parents=True)
        (root / ".github" / "workflows" / "ci.yml").symlink_to(root / "elsewhere.yml")
        subprocess.run(["git", "-C", str(root), "add", "-A"], check=True)
        done, report = self.screen(root, "--rule", "py-err-001")
        self.assert_unknown(done, report, "automation-unreadable", resolved=True)
        self.assertIn(".github/workflows/ci.yml", report["reasons"][0]["message"])

    @ON_PATH
    def test_a_ruff_check_that_overrides_the_configuration_is_unknown_not_run(self):
        for flag in ("--select E722", "--isolated", "--config other.toml", "--exit-zero", "--ignore E722"):
            workflow = WORKFLOW.replace("ruff check .", f"ruff check {flag} .")
            root = self.repo({"pyproject.toml": PYPROJECT, ".github/workflows/ci.yml": workflow})
            with self.subTest(flag):
                done, report = self.screen(root, "--rule", "py-err-001")
                self.assert_unknown(done, report, "automation-overridden", resolved=True)
                self.assertEqual(report["automation"]["runs"], [])
                self.assertEqual(report["automation"]["altered"][0]["file"], ".github/workflows/ci.yml")

    @ON_PATH
    def test_a_pre_commit_hook_or_continued_command_that_changes_the_check_is_unknown_not_run(self):
        hook = ("repos:\n  - repo: https://github.com/astral-sh/ruff-pre-commit\n    hooks:\n      - id: ruff\n"
                "        args: [--select, I, --fix]\n")
        for name, text in ((".pre-commit-config.yaml", hook), ("Makefile", "lint:\n\truff check . \\\n\t  --select E\n"),
                           ("Makefile", "lint:\n\truff check . || echo failed\n")):
            root = self.repo({"pyproject.toml": PYPROJECT, name: text})
            with self.subTest(name, text=text):
                done, report = self.screen(root, "--rule", "py-err-001")
                self.assert_unknown(done, report, "automation-overridden", resolved=True)
                self.assertEqual(report["automation"]["runs"], [])

    @ON_PATH
    def test_one_plain_run_beside_an_overriding_one_is_still_a_run(self):
        workflow = WORKFLOW + "      - run: ruff check --select E722 .\n"
        root = self.repo({"pyproject.toml": PYPROJECT, ".github/workflows/ci.yml": workflow})
        _, report = self.screen(root, "--rule", "py-err-001")
        self.assertEqual(self.rule(report, "py-err-001")["outcome"], "enforced-and-run")

    @ON_PATH
    def test_a_repository_with_no_python_file_has_nothing_to_screen_and_is_unknown_not_enforced(self):
        root = self.scratch / "plain"
        (root / "notes").mkdir(parents=True)
        (root / "notes" / "todo.txt").write_text("nothing here\n", encoding="utf-8")
        done, report = self.screen(root, "--rule", "py-err-001")
        self.assert_unknown(done, report, "no-files")

    def test_the_other_rules_of_the_run_are_not_unknown_when_only_ruff_rules_cannot_be_read(self):
        root = self.repo({"pyproject.toml": PYPROJECT})
        empty = self.scratch / "empty"
        empty.mkdir()
        _, report = self.screen(root, env={"PATH": str(empty)})
        outcomes = {rule["tool"]: rule["outcome"] for rule in report["rules"]}
        self.assertEqual(outcomes["ruff"], "unknown")
        self.assertEqual(outcomes["ast-grep"], "not-covered")
        self.assertEqual(outcomes["script"], "not-covered")


if __name__ == "__main__":
    unittest.main()
