"""Tests that build throwaway folders must not depend on how long the temporary folder's path is.

A contributor's TMPDIR can be hundreds of characters long. These run the modules that once failed for that reason, as
real test runs started the way `make test` starts them, with TMPDIR set to a path over 200 characters.
"""
# Assisted-by: Claude Code (agent worker), approved by the project owner
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

TESTS = Path(__file__).resolve().parent
LONG_ENOUGH = 220
# One pattern per module that has failed under a long TMPDIR. Add a module here when a long path breaks another.
MODULES = ("test_packs_local.py", "test_checks_export.py", "test_health_guards.py")


class LongTemporaryFolder(unittest.TestCase):
    def setUp(self):
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        folder = Path(scratch.name) / "long"  # a new folder, even when TMPDIR is already long
        while len(str(folder)) < LONG_ENOUGH:
            folder = folder / "a-long-folder-name-segment"
        folder.mkdir(parents=True)
        self.long_tmp = folder

    def run_module(self, pattern):
        env = dict(os.environ, TMPDIR=str(self.long_tmp), PYTHONDONTWRITEBYTECODE="1")
        return subprocess.run([sys.executable, "-B", str(TESTS / "run_suite.py"), "-p", pattern],
                              capture_output=True, text=True, env=env, cwd=TESTS, timeout=600)

    def test_the_folder_really_is_long(self):
        self.assertGreaterEqual(len(str(self.long_tmp)), LONG_ENOUGH)

    def test_each_module_that_once_failed_passes_with_a_temporary_folder_over_200_characters_long(self):
        for pattern in MODULES:
            with self.subTest(pattern):
                done = self.run_module(pattern)
                self.assertEqual(done.returncode, 0, done.stdout[-1500:] + done.stderr[-3000:])
                self.assertIn("\nOK", done.stderr)


if __name__ == "__main__":
    unittest.main()
