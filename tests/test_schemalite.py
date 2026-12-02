import unittest

import helpers  # noqa: F401  (puts the skill's scripts on sys.path)
import schemalite


def check(schema, value):
    return schemalite.validate(schema, value)


class Keywords(unittest.TestCase):
    def test_type_enum_and_bounds(self):
        self.assertEqual(check({"type": "integer", "minimum": 1, "maximum": 3}, 2), [])
        self.assertEqual(check({"type": "integer"}, True), ["document: expected integer, got bool"])
        self.assertEqual(check({"type": "integer", "maximum": 3}, 4), ["document: 4 is outside the range any to 3"])
        self.assertEqual(check({"enum": ["a", "b"]}, "c"), ["document: 'c' is not one of a, b"])

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_boolean_accepts_true_and_false_and_nothing_that_merely_equals_them(self):
        self.assertEqual(check({"type": "boolean"}, True), [])
        self.assertEqual(check({"type": "boolean"}, False), [])
        for bad, name in ((1, "int"), (0, "int"), ("true", "str"), (None, "NoneType")):
            with self.subTest(bad=bad):
                self.assertEqual(check({"type": "boolean"}, bad), [f"document: expected boolean, got {name}"])

    def test_pattern_must_match_the_whole_string(self):
        schema = {"type": "string", "pattern": "^[a-z]+$", "description": "lowercase letters"}
        self.assertEqual(check(schema, "abc"), [])
        self.assertEqual(check(schema, "abc\n"), ["document: 'abc\\n' is not valid (lowercase letters)"])
        self.assertEqual(check(schema, "ab1"), ["document: 'ab1' is not valid (lowercase letters)"])

    def test_length_limits_report_the_count(self):
        schema = {"type": "string", "minLength": 1, "maxLength": 3}
        self.assertEqual(check(schema, "abcd"), ["document: 4 characters, limit is 3"])
        self.assertEqual(check(schema, ""), ["document: must not be empty"])

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_string_is_refused_only_when_it_is_shorter_than_the_minimum_length(self):
        # JSON Schema: minLength N means at least N characters, so exactly N passes; with no minLength any string passes.
        cases = (
            ({}, "", True), ({}, "a", True),
            ({"minLength": 0}, "", True),
            ({"minLength": 1}, "", False), ({"minLength": 1}, "a", True),
            ({"minLength": 3}, "ab", False), ({"minLength": 3}, "abc", True), ({"minLength": 3}, "abcd", True),
        )
        for keywords, value, valid in cases:
            with self.subTest(keywords=keywords, value=value):
                found = check({"type": "string", **keywords}, value)
                self.assertEqual(found, [] if valid else ["document: must not be empty"])

    def test_dates_must_exist_on_the_calendar(self):
        schema = {"type": "string", "format": "date"}
        self.assertEqual(check(schema, "2028-02-29"), [])
        for bad in ("2026-02-30", "2026-13-01", "26-11-08", "2026-1-8", "20261108"):
            with self.subTest(bad=bad):
                self.assertEqual(len(check(schema, bad)), 1)

    def test_objects_report_missing_unknown_and_nested_fields_with_paths(self):
        schema = {
            "type": "object",
            "additionalProperties": False,
            "required": ["a", "b"],
            "properties": {"a": {"type": "array", "minItems": 1, "items": {"type": "integer"}}, "b": {"type": "string"}},
        }
        self.assertEqual(check(schema, {"a": [1], "b": "x"}), [])
        self.assertEqual(
            check(schema, {"a": [], "c": 1}),
            ["b: required field is missing", "a: needs at least 1 item(s), has 0", "c: unknown field"],
        )
        self.assertEqual(check(schema, {"a": [1, "x"], "b": "y"}), ["a[1]: expected integer, got str"])

    def test_additional_properties_schema_checks_every_value(self):
        schema = {"type": "object", "additionalProperties": {"enum": ["x"]}}
        self.assertEqual(check(schema, {"k": "x"}), [])
        self.assertEqual(check(schema, {"k": "y"}), ["k: 'y' is not one of x"])

    def test_refs_resolve_inside_defs(self):
        schema = {"$defs": {"n": {"type": "integer"}}, "type": "array", "items": {"$ref": "#/$defs/n"}}
        self.assertEqual(check(schema, [1, "x"]), ["[1]: expected integer, got str"])


class SchemaMistakes(unittest.TestCase):
    def test_unsupported_keyword_is_an_error_not_a_silent_pass(self):
        with self.assertRaisesRegex(ValueError, "not supported by schemalite"):
            check({"type": "string", "oneOf": []}, "x")

    def test_unknown_ref_is_an_error(self):
        with self.assertRaisesRegex(ValueError, "unknown"):
            check({"$ref": "#/$defs/missing"}, 1)


if __name__ == "__main__":
    unittest.main()
