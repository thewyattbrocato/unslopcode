"""`catalog.py verify` takes language names, and a word that is not one is refused, not looked up as a file.

`verify --help` used to be read as the language "--help" and joined onto the catalog folder. Each test runs the real
command line and checks what it prints and that nothing outside the catalog folder is read.

Every test here is agent-written.
"""
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from helpers import SCRIPTS, SKILL

CATALOG = SKILL / "assets" / "catalog"


def verify(*names):
    return subprocess.run([sys.executable, "-B", str(SCRIPTS / "catalog.py"), "verify", *names], capture_output=True, text=True)


class LanguageNames(unittest.TestCase):
    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_word_that_is_not_a_language_name_is_refused_with_a_usage_status(self):
        for word in ("--help", "-h", "../x", "../../etc/hosts", "Python", "py thon", "python.yaml", "a/b", "-python", ""):
            with self.subTest(word):
                done = verify(word)
                self.assertEqual((done.returncode, done.stdout), (2, ""))
                self.assertEqual(done.stderr, f"catalog.py: {word!r} is not a catalog name: lowercase letters, digits and hyphens, "
                                              "starting with a letter or a digit\n")

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_one_bad_word_among_good_ones_stops_before_anything_is_checked(self):
        done = verify("python", "--help")
        self.assertEqual((done.returncode, done.stdout), (2, ""))
        self.assertIn("'--help' is not a catalog name", done.stderr)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_file_outside_the_catalog_folder_is_never_read(self):
        with tempfile.TemporaryDirectory() as scratch:
            outside = Path(scratch) / "stray.yaml"
            outside.write_text("language: stray\nentries: []\n", encoding="utf-8")
            relative = Path("..") / ".." / ".." / ".." / outside.relative_to(outside.anchor).with_suffix("")
            done = verify(str(relative))
        self.assertEqual(done.returncode, 2, done.stdout)
        self.assertNotIn("stray", done.stdout)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_name_that_is_well_formed_but_has_no_catalog_still_fails_as_before(self):
        done = verify("cobol")
        self.assertEqual(done.returncode, 1)
        self.assertTrue(done.stdout.startswith("fail cobol:"), done.stdout)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_the_catalog_files_that_ship_are_all_well_formed_names(self):
        names = sorted(path.stem for path in CATALOG.glob("*.yaml"))
        self.assertEqual(names, ["llm-review", "python", "typescript"])
        for name in names:
            with self.subTest(name):
                self.assertIn(verify(name).returncode, (0, 3))


if __name__ == "__main__":
    unittest.main()
