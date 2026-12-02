"""A reason, owner or deviation made only of marks that draw nothing is blank.

`blank()` is the one test the ledger and the org-pack reader use for "shows nothing a reader could see". A combining
mark or a format character on its own draws nothing, so it must not pass for a reason. The hand-written list below is the
oracle; the real `ledger.py` command is the second check, on a reason a person could type.

Every test here is agent-written.
"""
import subprocess
import sys
import tempfile
import unicodedata
import unittest
from pathlib import Path

import helpers  # noqa: F401  (puts the skill's scripts on sys.path)
import _config
import _text
import miniyaml
from helpers import SKILL
from samples import rule

# One character of each kind, named by what it is. Each is a Mn, Me or Cf character that draws nothing by itself.
MARKS = {
    "U+034F combining grapheme joiner": "͏",
    "U+FE0F variation selector-16": "️",
    "U+17B4 khmer inherent vowel": "឴",
    "U+17B5 khmer inherent vowel": "឵",
    "U+180B mongolian free variation selector": "᠋",
    "U+20DD combining enclosing circle": "⃝",
    "U+2060 word joiner": "⁠",
    "U+200D zero width joiner": "‍",
}
SCRIPT = SKILL / "scripts" / "ledger.py"
FIELDS = {k: v for k, v in rule().items() if k not in ("id", "version", "decision", "history", "status", "counts")}


class Marks(unittest.TestCase):
    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_the_list_holds_what_it_says(self):
        for name, mark in MARKS.items():
            with self.subTest(name):
                self.assertIn(unicodedata.category(mark), ("Mn", "Me", "Cf"))

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_lone_mark_is_blank_and_so_is_a_run_of_them_with_spaces(self):
        for name, mark in MARKS.items():
            with self.subTest(name):
                self.assertTrue(_text.blank(mark))
                self.assertTrue(_text.blank(f" {mark}{mark}\t{mark} "))
        self.assertTrue(_text.blank("".join(MARKS.values())))

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_mark_beside_a_visible_character_is_not_blank(self):
        for name, mark in MARKS.items():
            with self.subTest(name):
                self.assertFalse(_text.blank(f"a{mark}"))
                self.assertFalse(_text.blank(f"{mark} why"))
        self.assertFalse(_text.blank("é"), "a letter with its accent")
        self.assertFalse(_text.blank("क्"), "a Devanagari letter with its virama")

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_what_was_blank_before_stays_blank_and_what_draws_stays_visible(self):
        for text in ("", " ", "\t\n", "​", "ㅤ", "⠀", "ᅠ"):
            with self.subTest(repr(text)):
                self.assertTrue(_text.blank(text))
        for text in ("x", ".", "ः", "é", "中"):
            with self.subTest(repr(text)):
                self.assertFalse(_text.blank(text))


class ThroughTheCommand(unittest.TestCase):
    def setUp(self):
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.dir = Path(scratch.name)
        self.path = self.dir / _config.LEDGER_DIR / "rules.yaml"
        self.rule_file = self.dir / "rule.yaml"
        self.rule_file.write_text(miniyaml.dumps(FIELDS), encoding="utf-8")

    def cli(self, *argv):
        return subprocess.run([sys.executable, "-B", str(SCRIPT), "--file", str(self.path), *argv], capture_output=True, text=True)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_deviation_that_is_only_a_mark_is_refused_and_nothing_is_written(self):
        for name, mark in MARKS.items():
            with self.subTest(name):
                self.path.unlink(missing_ok=True)  # a mark an older run let through must not hide the next one
                done = self.cli("set", "py-err-001", "skipped", "--rule", str(self.rule_file), "--deviation", mark)
                self.assertEqual((done.returncode, done.stdout), (1, ""))
                self.assertIn("a deviation needs a reason", done.stderr)
                self.assertFalse(self.path.exists())

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_waiver_owner_or_reason_that_is_only_a_mark_is_refused_and_nothing_is_written(self):
        for name, mark in MARKS.items():
            for option, other in (("--owner", "--reason"), ("--reason", "--owner")):
                with self.subTest(name, option=option):
                    self.path.unlink(missing_ok=True)
                    done = self.cli("waive", "py-err-001", option, mark, other, "a team", "--expiry", "2099-01-01")
                    self.assertEqual((done.returncode, done.stdout), (1, ""))
                    self.assertIn(f"{option}: a waiver needs", done.stderr)
                    self.assertFalse(self.path.exists())

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_deviation_with_a_visible_letter_and_a_mark_is_recorded(self):
        done = self.cli("set", "py-err-001", "skipped", "--rule", str(self.rule_file), "--deviation", "ours\u034f")
        self.assertEqual(done.returncode, 0, done.stderr)


if __name__ == "__main__":
    unittest.main()
