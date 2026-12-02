"""`--help` on every script the docs name prints usage, exits 0 and changes nothing.

SKILL.md tells the agent that each script prints its usage with `--help`. rename.py took no arguments and renamed the
skill directory on `--help` whenever NAME differed; selfcheck.py and validate_skill.py read `--help` as a path.
"""
import hashlib
import os
import unittest
from pathlib import Path

from helpers import TempTree
import docsflags
import selfcheck


def snapshot(root):
    """Path -> sha256 of every file under root, so a test can see that nothing was written or moved."""
    found = {}
    for base, dirs, files in os.walk(root):
        dirs.sort()
        for name in sorted(files):
            path = Path(base) / name
            found[str(path.relative_to(root))] = hashlib.sha256(path.read_bytes()).hexdigest()
    return found


# Importable modules with no command line; every other non-underscore file in scripts/ is a script.
LIBRARIES = frozenset({"miniyaml", "schemalite"})
SCRIPTS = ("catalog", "conventions", "demote", "detect", "export", "export_counts", "fixapply", "fixplan", "inventory", "ledger", "listcheck", "packs", "redundancy", "rename", "selfcheck", "validate_skill")


class Help(TempTree):
    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_every_file_in_scripts_is_a_script_this_test_covers_or_a_library(self):
        present = {path.stem for path in (self.skill / "scripts").glob("*.py") if not path.name.startswith("_")}
        self.assertEqual(present - LIBRARIES, set(SCRIPTS))
        self.assertLessEqual(set(docsflags.script_names(self.skill)), set(SCRIPTS))

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_each_script_prints_usage_on_help_and_changes_nothing(self):
        before = snapshot(self.root)
        for name in SCRIPTS:
            for flag in ("--help", "-h"):
                with self.subTest(f"{name}.py {flag}"):
                    done = self.run_script(f"{name}.py", flag)
                    self.assertEqual(done.returncode, 0, done.stderr)
                    self.assertTrue(done.stdout.startswith("usage:"), done.stdout[:200])
        self.assertEqual(snapshot(self.root), before)

    def set_name(self, name):
        config = self.skill / "scripts" / "_config.py"
        config.write_text(selfcheck.NAME_LINE.sub(lambda m: m[1] + name + m[3], config.read_text(encoding="utf-8")), encoding="utf-8")

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_rename_help_does_not_rename_even_when_the_name_differs(self):
        self.set_name(self.skill.name + "x")
        before = snapshot(self.root)
        for flag in ("--help", "-h"):
            with self.subTest(flag):
                done = self.run_script("rename.py", flag)
                self.assertEqual(done.returncode, 0, done.stderr)
                self.assertTrue(self.skill.is_dir())
                self.assertFalse((self.root / (self.skill.name + "x")).exists())
        self.assertEqual(snapshot(self.root), before)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_rename_dry_run_says_what_it_would_do_and_changes_nothing(self):
        self.set_name(self.skill.name + "x")
        before = snapshot(self.root)
        done = self.run_script("rename.py", "--dry-run")
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertIn(f"would rename {self.skill.name} -> {self.skill.name}x", done.stdout)
        self.assertEqual(snapshot(self.root), before)
        real = self.run_script("rename.py")
        self.assertEqual(real.returncode, 0, real.stderr)
        self.assertTrue((self.root / (self.skill.name + "x")).is_dir())

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_rename_refuses_an_argument_it_does_not_know_and_renames_nothing(self):
        self.set_name(self.skill.name + "x")
        before = snapshot(self.root)
        for args in (["--halp"], ["somewhere"]):
            with self.subTest(args):
                done = self.run_script("rename.py", *args)
                self.assertEqual(done.returncode, 2)
                self.assertRegex(done.stderr, r"usage: rename\.py")
        self.assertEqual(snapshot(self.root), before)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_selfcheck_and_validate_still_take_a_path(self):
        done = self.run_script("selfcheck.py", str(self.root))
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(done.stdout.strip(), "selfcheck: ok")
        done = self.run_script("validate_skill.py", str(self.skill))
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertRegex(done.stdout, r"^Valid skill: ")
        done = self.run_script("validate_skill.py")
        self.assertEqual(done.returncode, 2)
        self.assertIn("usage:", done.stderr)


if __name__ == "__main__":
    unittest.main()
