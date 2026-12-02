import tempfile
import unittest
from pathlib import Path

from helpers import SKILL
import validate_skill


def errors_for(frontmatter, dirname="demo-skill"):
    with tempfile.TemporaryDirectory() as scratch:
        directory = Path(scratch) / dirname
        directory.mkdir()
        (directory / "SKILL.md").write_text(frontmatter, encoding="utf-8")
        return validate_skill.validate(directory)


def skill_md(**fields):
    fields = {"name": "demo-skill", "description": "Does a thing. Use when asked.", **fields}
    body = "".join(f"{key}: {value}\n" for key, value in fields.items() if value is not None)
    return f"---\n{body}---\n\nBody.\n"


class ValidSkills(unittest.TestCase):
    def test_this_repository_skill_is_valid(self):
        self.assertEqual(validate_skill.validate(SKILL), [])

    def test_minimal_and_optional_fields(self):
        self.assertEqual(errors_for(skill_md(license="Apache-2.0", compatibility="needs git")), [])

    def test_quoted_values_and_metadata_map(self):
        text = (
            '---\nname: demo-skill\ndescription: "Says: hello"\n'
            "metadata:\n  author: example-org\n  version: '1.0'\n---\n"
        )
        self.assertEqual(errors_for(text), [])

    def test_comments_and_unicode_name(self):
        text = "---\n# note\nname: café-skill  # trailing\ndescription: ok\n---\n"
        self.assertEqual(errors_for(text, "café-skill"), [])


class InvalidSkills(unittest.TestCase):
    def assert_error(self, text, fragment, dirname="demo-skill"):
        errors = errors_for(text, dirname)
        self.assertTrue(any(fragment in e for e in errors), errors)

    def test_name_rules(self):
        self.assert_error(skill_md(name="Demo-Skill"), "must be lowercase", "Demo-Skill")
        self.assert_error(skill_md(name="-demo"), "cannot start or end with a hyphen", "-demo")
        self.assert_error(skill_md(name="demo-"), "cannot start or end with a hyphen", "demo-")
        self.assert_error(skill_md(name="de--mo"), "consecutive hyphens", "de--mo")
        self.assert_error(skill_md(name="de_mo"), "invalid characters", "de_mo")
        self.assert_error(skill_md(name="a" * 65), "exceeds 64 character limit", "a" * 65)

    def test_name_must_match_directory(self):
        self.assert_error(skill_md(name="other"), "must match skill name")

    def test_missing_required_fields(self):
        self.assert_error(skill_md(name=None), "Missing required field in frontmatter: name")
        self.assert_error(
            skill_md(description=None), "Missing required field in frontmatter: description"
        )

    def test_empty_values(self):
        self.assert_error(skill_md(description='""'), "'description' must be a non-empty string")
        self.assert_error(skill_md(name=""), "'name' must be a non-empty string")

    def test_length_limits(self):
        self.assert_error(skill_md(description="x" * 1025), "Description exceeds 1024")
        self.assert_error(skill_md(compatibility="x" * 501), "Compatibility exceeds 500")

    def test_unexpected_field(self):
        self.assert_error(skill_md(version="1"), "Unexpected fields in frontmatter: version")

    def test_frontmatter_shape(self):
        self.assert_error("name: demo-skill\n", "must start with YAML frontmatter")
        self.assert_error("---\nname: demo-skill\n", "not properly closed")
        self.assert_error("---\nname: a\nname: b\n---\n", "duplicate key 'name'")
        self.assert_error("---\njust words\n---\n", "expected 'key: value'")
        self.assert_error("---\nname: a: b\n---\n", "quote values that contain")
        self.assert_error("---\nname: demo-skill\ndescription: >\n  folded\n---\n", "block scalars")
        self.assert_error("---\nname: demo-skill\ndescription: [a]\n---\n", "unsupported YAML")
        self.assert_error("---\n  name: demo-skill\n---\n", "unexpected indentation")

    def test_missing_file_and_path(self):
        with tempfile.TemporaryDirectory() as scratch:
            self.assertEqual(validate_skill.validate(Path(scratch)), ["Missing required file: SKILL.md"])
            self.assertIn("does not exist", validate_skill.validate(Path(scratch) / "nope")[0])


if __name__ == "__main__":
    unittest.main()
