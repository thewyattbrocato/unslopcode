import re
import unittest

from helpers import SKILL, TempTree
import selfcheck
import validate_skill

NEW_NAME = SKILL.name + "-renamed"


def set_constant(skill, name):
    config = skill / "scripts" / "_config.py"
    text = config.read_text(encoding="utf-8")
    config.write_text(selfcheck.NAME_LINE.sub(lambda m: m[1] + name + m[3], text), encoding="utf-8")


class Rename(TempTree):
    def test_new_constant_yields_a_valid_skill_under_the_new_name(self):
        set_constant(self.skill, NEW_NAME)
        self.assertIn("does not match NAME", selfcheck.check_name_literal(self.root)[0])

        result = self.run_script("rename.py")

        self.assertEqual(result.returncode, 0, result.stderr)
        renamed = self.root / NEW_NAME
        self.assertFalse(self.skill.exists())
        self.assertTrue(renamed.is_dir())
        self.assertEqual(validate_skill.validate(renamed), [])
        self.assertIn(f"name: {NEW_NAME}\n", (renamed / "SKILL.md").read_text(encoding="utf-8"))
        self.assertEqual(selfcheck.run_all(self.root), [])

    def test_second_run_changes_nothing(self):
        set_constant(self.skill, NEW_NAME)
        self.run_script("rename.py")
        again = self.run_script("rename.py", skill=self.root / NEW_NAME)
        self.assertEqual(again.returncode, 0, again.stderr)
        self.assertIn("already named", again.stdout)

    def test_invalid_name_is_refused_and_tree_untouched(self):
        before = (self.skill / "SKILL.md").read_text(encoding="utf-8")
        set_constant(self.skill, "Bad_Name")
        result = self.run_script("rename.py")
        self.assertEqual(result.returncode, 1)
        self.assertIn("must be lowercase", result.stderr)
        self.assertTrue(self.skill.is_dir())
        self.assertEqual((self.skill / "SKILL.md").read_text(encoding="utf-8"), before)

    def test_existing_destination_is_refused(self):
        set_constant(self.skill, NEW_NAME)
        (self.root / NEW_NAME).mkdir()
        result = self.run_script("rename.py")
        self.assertEqual(result.returncode, 1)
        self.assertIn("already exists", result.stderr)
        self.assertTrue(self.skill.is_dir())

    def test_table_without_a_match_is_refused(self):
        set_constant(self.skill, NEW_NAME)
        skill_md = self.skill / "SKILL.md"
        skill_md.write_text(re.sub(r"(?m)^name: ", "title: ", skill_md.read_text(encoding="utf-8")), encoding="utf-8")
        result = self.run_script("rename.py")
        self.assertEqual(result.returncode, 1)
        self.assertIn("no match for the rename table", result.stderr)
        self.assertTrue(self.skill.is_dir())

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_the_slash_command_in_the_description_is_renamed_with_the_name(self):
        set_constant(self.skill, NEW_NAME)
        self.assertEqual(self.run_script("rename.py").returncode, 0)
        text = (self.root / NEW_NAME / "SKILL.md").read_text(encoding="utf-8")
        self.assertIn(f"as in /{NEW_NAME}.\n", text)
        self.assertNotIn(f"/{SKILL.name}.", text)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_description_without_the_slash_command_is_refused_and_nothing_changes(self):
        set_constant(self.skill, NEW_NAME)
        skill_md = self.skill / "SKILL.md"
        text = skill_md.read_text(encoding="utf-8").replace(f", as in /{SKILL.name}.", ".")
        skill_md.write_text(text, encoding="utf-8")
        result = self.run_script("rename.py")
        self.assertEqual(result.returncode, 1)
        self.assertIn("no match for the rename table", result.stderr)
        self.assertTrue(self.skill.is_dir())
        self.assertEqual(skill_md.read_text(encoding="utf-8"), text)


if __name__ == "__main__":
    unittest.main()
