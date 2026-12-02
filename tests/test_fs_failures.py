"""Filesystem failures in ledger.py and export.py end as one message and exit 1, never a traceback.

Each test runs the command on a throwaway repository whose files or directories are in the way. The permission
tests need a user who is not root, because root can write anywhere.
"""
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import helpers
import _config
import ledger
from samples import ledger as make_ledger, rule

SCREEN_NOTE = "note: redundancy screen did not run: "
NOT_ROOT = unittest.skipIf(hasattr(os, "geteuid") and os.geteuid() == 0, "root ignores file permissions")


class Failures(unittest.TestCase):
    def setUp(self):
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.root = Path(scratch.name)
        self.ledger = self.root / _config.LEDGER_DIR / "rules.yaml"
        ledger.save(self.ledger, make_ledger(
            rule(id="py-err-001"),
            rule(id="py-flow-001", tier="instructed", instruction="Prefer early returns.", detection={"method": "script"})))

    def restore(self, path, mode):
        self.addCleanup(os.chmod, path, mode)

    def run_script(self, name, *args):
        return subprocess.run([sys.executable, "-B", str(helpers.SCRIPTS / name), *args], capture_output=True, text=True)

    def assert_one_refusal(self, done, fragment, prefix=""):
        self.assertEqual(done.returncode, 1, done.stdout + done.stderr)
        self.assertNotIn("Traceback", done.stderr)
        # Without ruff export.py first prints one advisory note that its redundancy screen did not run; that is about the
        # machine, not about the failure, so it is set aside and the refusal alone must remain, whichever tools are installed.
        lines = [line for line in done.stderr.splitlines() if line.strip() and not line.startswith(SCREEN_NOTE)]
        self.assertEqual(len(lines), 1, lines)
        self.assertTrue(lines[0].startswith(prefix), lines[0])
        self.assertIn(fragment, lines[0])

    def export(self, *args):
        return self.run_script("export.py", "--repo", str(self.root), *args)

    def leftovers(self):
        return [p.name for p in self.root.rglob("*.tmp")]

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    @NOT_ROOT
    def test_export_write_in_a_read_only_repository(self):
        os.chmod(self.root, 0o555)
        self.restore(self.root, 0o755)
        self.assert_one_refusal(self.export("--write"), "AGENTS.md", "refused: ")
        self.assertEqual(self.leftovers(), [])

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_export_when_agents_md_is_a_directory(self):
        (self.root / "AGENTS.md").mkdir()
        self.assert_one_refusal(self.export(), "AGENTS.md", "refused: ")

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_export_write_when_claude_md_is_a_directory_names_that_file(self):
        (self.root / "CLAUDE.md").mkdir()
        self.assert_one_refusal(self.export("--write", "--with-claude-md"), "CLAUDE.md", "refused: ")

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    @NOT_ROOT
    def test_export_when_agents_md_cannot_be_read(self):
        path = self.root / "AGENTS.md"
        path.write_text("x\n")
        os.chmod(path, 0)
        self.restore(path, 0o644)
        self.assert_one_refusal(self.export(), "AGENTS.md", "refused: ")

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    @NOT_ROOT
    def test_a_ledger_that_cannot_be_read(self):
        os.chmod(self.ledger, 0)
        self.restore(self.ledger, 0o644)
        for command in (["validate"], ["get"]):
            with self.subTest(command):
                self.assert_one_refusal(self.run_script("ledger.py", "--file", str(self.ledger), *command), "rules.yaml")
        self.assert_one_refusal(self.export(), "rules.yaml", "refused: ")

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_ledger_path_that_is_a_directory(self):
        done = self.run_script("ledger.py", "--file", str(self.ledger.parent), "get")
        self.assert_one_refusal(done, _config.LEDGER_DIR)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_the_ordinary_cases_still_work(self):
        self.assertEqual(self.export("--write").returncode, 0)
        done = self.run_script("ledger.py", "--file", str(self.ledger), "validate")
        self.assertEqual(done.returncode, 0, done.stderr)


class BacktickInTheCheckCommand(unittest.TestCase):
    def export_with(self, command):
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        root = Path(scratch.name)
        data = make_ledger(rule(id="py-err-001"))
        data["export"]["check_command"] = command
        ledger.save(root / _config.LEDGER_DIR / "rules.yaml", data)
        done = subprocess.run([sys.executable, "-B", str(helpers.SCRIPTS / "export.py"), "--repo", str(root), "--write"],
                              capture_output=True, text=True)
        return done, root

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_backtick_would_break_the_exported_line_so_export_refuses(self):
        done, root = self.export_with("ruff check `git ls-files` --select E722")
        self.assertEqual(done.returncode, 1, done.stdout)
        self.assertIn("refused: export.check_command contains a backtick", done.stderr)
        self.assertFalse((root / "AGENTS.md").exists())

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_command_with_dollar_parentheses_is_exported_inside_its_backticks(self):
        done, root = self.export_with("ruff check $(git ls-files) --select E722")
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertIn("- Before finishing, run `ruff check $(git ls-files) --select E722`;", (root / "AGENTS.md").read_text())

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_backtick_is_not_a_problem_when_no_enforced_rule_exports_the_command(self):
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        root = Path(scratch.name)
        data = make_ledger(rule(id="py-flow-001", tier="instructed", instruction="Prefer early returns.", detection={"method": "script"}))
        data["export"]["check_command"] = "ruff `x`"
        ledger.save(root / _config.LEDGER_DIR / "rules.yaml", data)
        done = subprocess.run([sys.executable, "-B", str(helpers.SCRIPTS / "export.py"), "--repo", str(root), "--write"],
                              capture_output=True, text=True)
        self.assertEqual(done.returncode, 0, done.stderr)


if __name__ == "__main__":
    unittest.main()
