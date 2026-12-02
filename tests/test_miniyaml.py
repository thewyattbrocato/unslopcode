import unittest

import helpers  # noqa: F401  (puts the skill's scripts on sys.path)
import miniyaml

TRICKY_STRINGS = [
    "", " ", " leading", "trailing ", "a: b", "- dash", "# hash", "x #y", 'say "hi"', "back\\slash",
    "two\nlines", "tab\there", "true", "False", "null", "yes", "No", "on", "y", "123", "-7", "1.5",
    "2026-11-08", "src/**", "~", "é ü 漢字", "emoji \U0001f600", "line\u2028sep", "{x: 1}", "[a]",
    "&anchor", "*alias", "!tag", "'single'", "key:", "a/b.c@d-e_f", "ruff",
]


class RoundTrip(unittest.TestCase):
    def assert_round_trip(self, value):
        text = miniyaml.dumps(value)
        self.assertEqual(miniyaml.loads(text), value)
        self.assertEqual(miniyaml.dumps(miniyaml.loads(text)), text)

    def test_every_tricky_string_survives_as_value_and_as_item(self):
        for string in TRICKY_STRINGS:
            with self.subTest(string=string):
                self.assert_round_trip({"k": string, "items": [string, {"inner": string}]})

    def test_scalar_types_keep_their_type(self):
        value = {"a": 1, "b": -20, "c": 0, "d": True, "e": False, "f": None, "g": "1", "h": "true"}
        self.assert_round_trip(value)
        loaded = miniyaml.loads(miniyaml.dumps(value))
        self.assertIs(loaded["d"], True)
        self.assertEqual(loaded["g"], "1")

    def test_nesting_and_empty_collections(self):
        self.assert_round_trip(
            {"a": {"b": {"c": [1, 2]}, "e": [], "f": {}}, "list": [{"x": 1, "y": [{"z": "q"}]}, "s", 3]}
        )
        self.assert_round_trip([{"a": 1}, {"b": {}}])

    def test_output_is_canonical(self):
        text = miniyaml.dumps({"b": 1, "a": {"y": [1], "x": "s p"}, "id": "k", "format": "f", "title": "t", "status": "s"})
        self.assertEqual(
            text,
            'format: f\nid: k\ntitle: t\nstatus: s\na:\n  x: "s p"\n  y:\n    - 1\nb: 1\n',
        )

    def test_hand_written_variants_load_to_the_same_data(self):
        canonical = {"a": [{"x": 1, "y": 2}], "b": "text here"}
        hand = 'b: "text here"\n\n\na:\n  - y: 2\n    x: 1\n'
        self.assertEqual(miniyaml.loads(hand), canonical)
        self.assertEqual(miniyaml.loads(hand.rstrip("\n")), canonical)

    def test_non_canonical_plain_values_load(self):
        self.assertEqual(miniyaml.loads("a: b\nn: 5\nflag: true\nnone: null\n"), {"a": "b", "n": 5, "flag": True, "none": None})


class Rejections(unittest.TestCase):
    CASES = [
        ("# comment\na: 1\n", "line 1: comments are not supported"),
        ("a: 1\n\t- b\n", "line 2: tabs"),
        ("a: 1 \n", "line 1: tabs and trailing whitespace"),
        ("a: {b: 1}\n", "line 1: unsupported value"),
        ("a: [1, 2]\n", "line 1: unsupported value"),
        ("a: 1.5\n", "line 1: unsupported value"),
        ("a: &x 1\n", "line 1: unsupported value"),
        ("a: 'single'\n", "line 1: unsupported value"),
        ("a: yes\n", "line 1: 'yes' is ambiguous"),
        ("a: 1\na: 2\n", "line 2: duplicate key 'a'"),
        ("a:\nb: 1\n", "line 1: key 'a' has no value"),
        ("a:\n- x\n", "line 1: key 'a' has no value"),
        ("a:\n    b: 1\n", "line 1: key 'a' has no value"),
        ("a: 1\n  b: 2\n", "line 2: unexpected indentation"),
        ('a: "open\n', "line 1: text after a quoted string, or an unterminated string"),
        ('a: "x" # c\n', "line 1: text after a quoted string"),
        ('a: "bad \\q escape"\n', "line 1: invalid escape"),
        ("a:\n  - - x\n", "line 2: unsupported value"),
        ("a:\n  -\n", "line 2: expected `- item`"),
        ("just text\n", "line 1: expected `key: value`"),
        ("a: 1\n- b\n", "line 2: expected `key: value`"),
        ("", "empty document"),
        ("\n\n", "empty document"),
    ]

    def test_each_case_is_rejected_with_its_line_and_reason(self):
        for text, fragment in self.CASES:
            with self.subTest(text=text):
                with self.assertRaises(miniyaml.YamlError) as caught:
                    miniyaml.loads(text)
                self.assertIn(fragment, str(caught.exception))


class AmbiguousWords(unittest.TestCase):
    """Words some YAML readers turn into a boolean or null: written bare they are refused, and stored they are quoted."""

    WORDS = ["yes", "no", "on", "off", "y", "n", "Yes", "NO", "On", "OFF", "Y", "N"]

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_each_bare_word_is_refused_and_names_itself(self):
        for word in self.WORDS:
            with self.subTest(word=word):
                with self.assertRaises(miniyaml.YamlError) as caught:
                    miniyaml.loads(f"a: {word}\n")
                self.assertIn(f"line 1: {word!r} is ambiguous", str(caught.exception))

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_each_word_is_stored_in_quotes_so_that_any_reader_gets_the_text_back(self):
        for word in self.WORDS:
            with self.subTest(word=word):
                self.assertEqual(miniyaml.dumps({"a": word}), f'a: "{word}"\n')
                self.assertEqual(miniyaml.loads(f'a: "{word}"\n'), {"a": word})


class DumpLimits(unittest.TestCase):
    def test_unsupported_values_raise(self):
        for bad in ({"a": 1.5}, {"a": {1, 2}}, {"a": (1, 2)}, {"a": [[1]]}, {1: "x"}, {"bad key": 1}, {}, [], "text"):
            with self.subTest(bad=bad):
                with self.assertRaises(TypeError):
                    miniyaml.dumps(bad)


if __name__ == "__main__":
    unittest.main()
