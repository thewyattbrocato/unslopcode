"""The landing page and the brand files may spell the product name, and rename.py keeps them in step with NAME.

selfcheck.py used to refuse the name everywhere but the constant, the rename table and the skill directory. The public
pages have to say it, so rename.PUBLIC_FILES lists them: the name is allowed anywhere in those files and in no other
file, and a rename rewrites each use. Each test plants one case in a
copy of the repository and runs the real self-check or the real rename script.
"""
# Assisted-by: Claude Code (agent worker), approved by the project owner
from __future__ import annotations

import re
import unittest
from pathlib import Path

from helpers import SKILL, TempTree  # first: it puts the skill's scripts on the import path
import _config
import selfcheck
from rename import PUBLIC_FILES, is_public

NAME = _config.NAME
NEW_NAME = NAME + "-renamed"
PUBLIC = ("README.md", "docs/BRAND.md", "release/scan-allowlist.txt", "assets/how-it-works.svg",
          "assets/brand/mark.svg", "assets/brand/wordmark.svg", "assets/brand/wordmark-dark.svg", "assets/brand/social-preview.svg")


class WhereTheNameMayAppear(TempTree):
    def flagged(self, check, fragment):
        errors = check(self.root)
        self.assertTrue(any(fragment in error for error in errors), f"{fragment!r} not in {errors}")

    def plant(self, relative, text, append=True):
        path = self.root / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text((path.read_text(encoding="utf-8") if append and path.exists() else "") + text, encoding="utf-8")

    def test_the_real_public_pages_pass_and_say_the_name(self):
        self.assertEqual(selfcheck.check_name_literal(self.root), [])
        for relative in PUBLIC:
            with self.subTest(relative):
                self.assertTrue(is_public(Path(relative)))
                self.assertIn(NAME, (self.root / relative).read_text(encoding="utf-8"))

    def test_the_name_may_appear_anywhere_in_a_public_page(self):
        for relative in PUBLIC:
            self.plant(relative, f"\n{NAME} and `.{NAME}/` and <!-- {NAME}:begin --> again\n")
        self.assertEqual(selfcheck.check_name_literal(self.root), [])

    def test_the_name_in_a_page_that_is_not_listed_still_fails(self):
        for relative in ("docs/REFERENCE.md", "docs/TESTING.md", "VISION.md", "CONTRIBUTING.md", "docs/other.md",
                         "assets/other/figure.svg", "assets/brand/readme.txt"):
            with self.subTest(relative):
                self.plant(relative, f"\n{NAME}\n")
                self.flagged(selfcheck.check_name_literal, f"{relative}:")
                self.setUp()

    def test_the_name_in_a_file_name_still_fails_even_in_a_public_folder(self):
        self.plant(f"assets/brand/{NAME}.svg", "<svg/>")
        self.flagged(selfcheck.check_name_literal, f"assets/brand/{NAME}.svg: path contains the product name")

    def test_a_sibling_project_name_in_a_public_page_is_not_a_use_of_the_name(self):
        self.plant("README.md", f"See {NAME}-eval and {NAME}-skill.\n")
        self.assertEqual(selfcheck.check_name_literal(self.root), [])

    def test_the_list_of_public_files_is_what_is_documented(self):
        self.assertEqual(set(PUBLIC_FILES), {"README.md", "docs/BRAND.md", "release/scan-allowlist.txt", "assets/*.svg",
                                           "assets/brand/*.svg", "site/*.html", "site/*.txt", "site/*.xml", "site/assets/*.svg",
                                           "evals/*", "evals/*/*", "evals/*/*/*"})
        self.assertFalse(is_public(Path("docs/REFERENCE.md")))


def set_constant(skill, name):
    config = skill / "scripts" / "_config.py"
    config.write_text(selfcheck.NAME_LINE.sub(lambda m: m[1] + name + m[3], config.read_text(encoding="utf-8")), encoding="utf-8")


def uses(text, name):
    return re.findall(r"(?<![\w-])" + re.escape(name) + r"(?![\w-])", text)


class RenameThePublicPages(TempTree):
    def test_a_rename_rewrites_every_use_of_the_name_in_the_public_pages(self):
        before = {relative: (self.root / relative).read_text(encoding="utf-8") for relative in PUBLIC}
        self.assertTrue(all(uses(text, NAME) for text in before.values()))
        set_constant(self.skill, NEW_NAME)
        done = self.run_script("rename.py")
        self.assertEqual(done.returncode, 0, done.stderr)
        for relative, original in before.items():
            with self.subTest(relative):
                text = (self.root / relative).read_text(encoding="utf-8")
                self.assertEqual(uses(text, NAME), [])
                self.assertEqual(len(uses(text, NEW_NAME)), len(uses(original, NAME)))
                self.assertEqual(text, re.sub(r"(?<![\w-])" + re.escape(NAME) + r"(?![\w-])", NEW_NAME, original))
        self.assertEqual(selfcheck.run_all(self.root), [])

    def test_a_rename_leaves_a_sibling_name_and_other_pages_alone(self):
        readme = self.root / "README.md"
        readme.write_text(readme.read_text(encoding="utf-8") + f"\nSee {NAME}-eval.\n", encoding="utf-8")
        reference = (self.root / "docs" / "REFERENCE.md").read_text(encoding="utf-8")
        set_constant(self.skill, NEW_NAME)
        self.assertEqual(self.run_script("rename.py").returncode, 0)
        self.assertIn(f"{NAME}-eval", readme.read_text(encoding="utf-8"))
        self.assertEqual((self.root / "docs" / "REFERENCE.md").read_text(encoding="utf-8"), reference)

    def test_a_dry_run_names_the_public_files_and_changes_nothing(self):
        before = {relative: (self.root / relative).read_bytes() for relative in PUBLIC}
        set_constant(self.skill, NEW_NAME)
        done = self.run_script("rename.py", "--dry-run")
        self.assertEqual(done.returncode, 0, done.stderr)
        for relative in PUBLIC:
            self.assertIn(f"would rewrite {relative}", done.stdout)
            self.assertEqual((self.root / relative).read_bytes(), before[relative])
        self.assertTrue(self.skill.is_dir())

    def test_a_missing_public_file_is_not_an_error(self):
        (self.root / "docs" / "BRAND.md").unlink()
        set_constant(self.skill, NEW_NAME)
        self.assertEqual(self.run_script("rename.py").returncode, 0)


if __name__ == "__main__":
    unittest.main()
