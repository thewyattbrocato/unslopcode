"""What `ledger.py set` and `waive` say about the files and numbers they are given.

A rule file or catalog that cannot be read is named as that, not as "the ledger", and `--baseline` is a hit count, so a
number no count could be is refused before anything is read or written. Each test runs the real command line.

Every test here is agent-written.
"""
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import helpers
import _config

SCRIPT = helpers.SCRIPTS / "ledger.py"
CATALOG = helpers.SKILL / "assets" / "catalog" / "python.yaml"
HIGHEST = 10**9


class Inputs(unittest.TestCase):
    def setUp(self):
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.dir = Path(scratch.name)
        self.path = self.dir / _config.LEDGER_DIR / "rules.yaml"

    def cli(self, *argv):
        return subprocess.run([sys.executable, "-B", str(SCRIPT), "--file", str(self.path), *argv], capture_output=True, text=True)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_rule_file_or_catalog_that_is_a_directory_is_named_as_what_it_is(self):
        folder = self.dir / "folder"
        folder.mkdir()
        for option, what in (("--rule", "the rule file"), ("--from-catalog", "the catalog")):
            with self.subTest(option):
                done = self.cli("set", "py-err-001", "accepted", option, str(folder))
                self.assertEqual((done.returncode, done.stdout), (1, ""))
                self.assertEqual(done.stderr, f"{folder}: cannot read {what}: Is a directory\n")
                self.assertFalse(self.path.exists())

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_ledger_that_is_a_directory_is_still_named_the_ledger(self):
        self.path.mkdir(parents=True)
        for command in ("validate", "get"):
            with self.subTest(command):
                done = self.cli(command)
                self.assertEqual((done.returncode, done.stdout), (1, ""))
                self.assertEqual(done.stderr, f"{self.path}: cannot read the ledger: Is a directory\n")

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_baseline_that_no_hit_count_could_be_is_refused_by_set_and_waive(self):
        for value in (str(HIGHEST + 1), "99999999999999999999999", "-1", "-99999999999999999999999"):
            for argv in (("set", "py-err-001", "accepted"),
                         ("waive", "py-err-001", "--owner", "a team", "--reason", "later", "--expiry", "2099-01-01")):
                with self.subTest(value=value, command=argv[0]):
                    done = self.cli(*argv, "--from-catalog", str(CATALOG), "--baseline", value)
                    self.assertEqual((done.returncode, done.stdout), (2, ""))
                    self.assertIn(f"argument --baseline: {value!r} is not a hit count: a whole number from 0 to {HIGHEST}", done.stderr)
                    self.assertFalse(self.path.exists())

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_baseline_from_zero_up_to_the_ceiling_is_recorded_as_given(self):
        for value in (0, 7, HIGHEST):
            with self.subTest(value=value):
                self.path.unlink(missing_ok=True)
                done = self.cli("set", "py-err-001", "accepted", "--from-catalog", str(CATALOG), "--baseline", str(value))
                self.assertEqual(done.returncode, 0, done.stderr)
                self.assertEqual(self.cli("get", "py-err-001", "detection.baseline").stdout, f"{value}\n")
                self.assertEqual(self.cli("get", "py-err-001", "detection.last_count").stdout, f"{value}\n")


if __name__ == "__main__":
    unittest.main()
