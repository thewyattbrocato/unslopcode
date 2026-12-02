"""catalog.py on the command line: a catalog it has no verifier for says so, and does not look corrupt or green."""
import subprocess
import sys
import unittest

from helpers import SCRIPTS, SKILL, TempTree


class NoVerifier(TempTree):
    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_an_entry_list_catalog_says_it_has_no_verifier_and_is_not_a_pass(self):
        for name in ("typescript", "llm-review"):
            with self.subTest(name):
                done = self.run_script("catalog.py", "verify", name)
                self.assertEqual(done.returncode, 3, done.stdout + done.stderr)
                self.assertEqual(done.stdout.splitlines()[0].split(":")[0], name)
                self.assertIn("no verifier", done.stdout)
                self.assertNotIn("fail", done.stdout)
                self.assertNotIn("top level must have", done.stdout + done.stderr)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_language_that_has_no_catalog_file_still_fails(self):
        done = self.run_script("catalog.py", "verify", "cobol")
        self.assertEqual(done.returncode, 1)
        self.assertTrue(done.stdout.startswith("fail cobol:"), done.stdout)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_broken_language_catalog_still_fails_and_beats_the_no_verifier_code(self):
        path = self.skill / "assets" / "catalog" / "python.yaml"
        path.write_text(path.read_text().replace("language: python", "language: ruby"))
        done = self.run_script("catalog.py", "verify", "python", "typescript")
        self.assertEqual(done.returncode, 1)
        self.assertIn("fail python:", done.stdout)
        self.assertIn("no verifier", done.stdout)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_corrupt_catalog_named_on_the_command_line_fails_without_a_traceback(self):
        path = self.skill / "assets" / "catalog" / "python.yaml"
        for label, data in (("not yaml", b"entries: [\n  - id: x\n    : :\n  bad\n"), ("not text", b"\xff\xfe\x00 not text"),
                            ("empty", b"")):
            with self.subTest(label):
                path.write_bytes(data)
                done = self.run_script("catalog.py", "verify", "python")
                self.assertEqual(done.returncode, 1, done.stdout + done.stderr)
                self.assertTrue(done.stdout.startswith("fail python:"), done.stdout)
                self.assertNotIn("Traceback", done.stderr)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_every_catalog_file_is_either_verified_or_named_as_having_no_verifier(self):
        for path in sorted((SKILL / "assets" / "catalog").glob("*.yaml")):
            with self.subTest(path.name):
                done = subprocess.run([sys.executable, "-B", str(SCRIPTS / "catalog.py"), "verify", path.stem],
                                      capture_output=True, text=True)
                self.assertIn(done.returncode, (0, 3), done.stdout)


if __name__ == "__main__":
    unittest.main()
