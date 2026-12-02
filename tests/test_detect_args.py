"""detect's command-line options: `--timeout` takes a positive whole number and nothing else, and `--scope` reads
`.` as the whole repository but refuses a path outside it.

The tests run the command line. A refused value stops the argument parser before any checks file is read or any
tool is run, so no real tool is needed. The one test that runs a checker is skipped when ruff is not on PATH.
"""
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from gitrepo import RepoCase
from helpers import SCRIPTS
import toolskip


class TimeoutOption(RepoCase):
    def detect(self, *extra):
        root = self.repo({"src/app.py": "x = 1\n"})
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        checks = Path(scratch.name) / "checks.yaml"
        checks.write_text("[]\n")
        return subprocess.run([sys.executable, "-B", str(SCRIPTS / "detect.py"), root, "--checks", str(checks), *extra],
                              capture_output=True, text=True, timeout=120)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_timeout_that_is_not_a_positive_whole_number_is_refused_before_anything_runs(self):
        for value in ("0", "-3", "abc", "2.5"):
            with self.subTest(timeout=value):
                done = self.detect("--timeout", value)
                self.assertEqual(done.returncode, 2)
                self.assertEqual(done.stdout, "")
                self.assertIn("argument --timeout:", done.stderr)
                self.assertIn("is not a positive whole number", done.stderr)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_positive_timeout_is_accepted(self):
        done = self.detect("--timeout", "1")
        self.assertNotIn("usage:", done.stderr)


RUFF_CHECK = """\
- id: py-err-001
  severity: high
  detection:
    method: ruff
    ref: "E722"
  keep_when:
    - "The handler is a bare except that swallows the error."
  drop_when:
    - "The handler logs the traceback and re-raises."
"""
BARE = "def f():\n    try:\n        return 1\n    except:\n        return 0\n"


class ScopeOption(RepoCase):
    def checks_file(self, text="[]\n"):
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        path = Path(scratch.name) / "checks.yaml"
        path.write_text(text)
        return path

    def run_detect(self, root, checks, *extra):
        return subprocess.run([sys.executable, "-B", str(SCRIPTS / "detect.py"), root, "--checks", str(checks), *extra],
                              capture_output=True, text=True, timeout=120)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_scope_outside_the_repository_is_refused_before_anything_runs(self):
        root = self.repo({"src/app.py": BARE})
        done = self.run_detect(root, self.checks_file(), "--scope", "../elsewhere")
        self.assertEqual(done.returncode, 2)
        self.assertEqual(done.stdout, "")
        self.assertIn("--scope must be a path inside the repository", done.stderr)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    @toolskip.skip_unless_on_path("ruff")
    def test_a_scope_that_is_the_repository_itself_gives_the_same_findings_as_no_scope(self):
        root = self.repo({"src/app.py": BARE, "lib/other.py": "x = 1\n"})
        checks = self.checks_file(RUFF_CHECK)
        whole = self.run_detect(root, checks)
        self.assertEqual(whole.returncode, 1, whole.stderr)
        expected = json.loads(whole.stdout)
        self.assertEqual(expected["checks"][0]["hits"], 1)
        for spelling in (".", "./", "src/.."):
            with self.subTest(scope=spelling):
                done = self.run_detect(root, checks, "--scope", spelling)
                self.assertEqual(done.returncode, 1, done.stderr)
                result = json.loads(done.stdout)
                self.assertEqual(result["scope"], spelling)
                self.assertEqual({**result, "scope": None}, {**expected, "scope": None})


if __name__ == "__main__":
    unittest.main()
