"""A ledger with a huge number or a very deep nesting is refused with a message, not a traceback, and counts have a ceiling.

Each test writes a real ledger file with the hostile value in it and runs the commands that read a ledger. The oracle is the
exit status 1, a `refused:` line, no `Traceback` and, for a refusal that follows the one before it, nothing written.
"""
# Assisted-by: Claude Code (agent worker), approved by the project owner
import re
import sys
import unittest
from pathlib import Path

import helpers  # noqa: F401  (puts the skill's scripts on sys.path)
import _config
import ledger
from exportcli import CliCase, instructed
from samples import counts, ledger as make_ledger

MAXIMUM = 1_000_000
# Python 3.9 before 3.9.14, 3.10 before 3.10.7 and the older ones have no limit on the digits of a whole number, so a
# huge count is read and the refusal for it names the value; with the limit the reader refuses it before it has a value.
DIGIT_LIMIT = getattr(sys, "get_int_max_str_digits", lambda: 0)() > 0


class HostileNumbersAndNesting(CliCase):
    def ledger_text(self, edit):
        self.put_ledger(make_ledger(instructed("py-flow-001", counts=counts(accepted=1))))
        path = self.root / ledger.DEFAULT_FILE
        text = path.read_text(encoding="utf-8")
        changed = edit(text)
        self.assertNotEqual(changed, text, "the edit must change the ledger")
        path.write_text(changed, encoding="utf-8")
        return path

    def with_count(self, digits_or_value):
        return self.ledger_text(lambda text: re.sub(r"(\n    counts:\n      accepted: )1\n", rf"\g<1>{digits_or_value}\n", text, count=1))

    def assert_clean_refusal(self, done, digits=0):
        """`digits` is how many digits of a hostile number the ledger holds. The message may name that number once only
        where the interpreter has no digit limit (it then reads the number); where it has one, it must not echo it."""
        self.assertEqual(done.returncode, 1, done.stdout + done.stderr)
        text = done.stderr.decode()
        if Path(done.args[2]).name != "ledger.py":  # ledger.py prints its problem list with no `refused:` prefix
            self.assertIn("refused:", text)
        self.assertTrue(text.strip(), "a refusal says why")
        self.assertNotIn("Traceback", text)
        room = 1000 if DIGIT_LIMIT else 1000 + digits
        self.assertLess(len(text), room, "the message must not echo the number" + ("" if DIGIT_LIMIT else " more than once"))
        if digits and not DIGIT_LIMIT:
            self.assertLess(text.count("9"), digits + 100, "the number is named once, not repeated")

    def commands(self, path):
        return [
            self.cli("ledger.py", "--file", str(path), "validate"),
            self.cli("export.py", "--repo", str(self.root)),
            self.cli("export_counts.py", "--repo", str(self.root), "--date", "2026-11-19"),
        ]

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_count_with_thousands_of_digits_is_a_clean_refusal_in_every_command(self):
        path = self.with_count("9" * 5000)
        for done in self.commands(path):
            with self.subTest(Path(done.args[2]).name):
                self.assert_clean_refusal(done, digits=5000)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_count_over_the_ceiling_is_refused_and_one_at_the_ceiling_is_read(self):
        too_big = self.with_count(MAXIMUM + 1)
        for done in self.commands(too_big):
            with self.subTest(Path(done.args[2]).name):
                self.assert_clean_refusal(done)
                self.assertIn(b"counts.accepted", done.stderr)
        at_ceiling = self.with_count(MAXIMUM)
        for done in self.commands(at_ceiling):
            with self.subTest(f"at the ceiling: {Path(done.args[2]).name}"):
                self.assertEqual(done.returncode, 0, done.stderr)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_count_in_a_small_file_can_not_make_a_large_counts_file(self):
        self.with_count(MAXIMUM)
        done = self.cli("export_counts.py", "--repo", str(self.root), "--date", "2026-11-19")
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertLess(len(done.stdout), 600)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_nesting_thousands_of_levels_deep_is_a_clean_refusal_in_every_command(self):
        path = self.ledger_text(lambda text: text + "".join("  " * level + f"k{level}:\n" for level in range(3000)) + "  " * 3000 + "end: 1\n")
        for done in self.commands(path):
            with self.subTest(Path(done.args[2]).name):
                self.assert_clean_refusal(done)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_pack_with_thousands_of_digits_or_levels_is_a_clean_refusal(self):
        packs_dir = self.root / _config.LEDGER_DIR / "packs"
        packs_dir.mkdir(parents=True)
        hostile = {
            "digits": "a: " + "9" * 5000 + "\n",
            "levels": "".join("  " * level + f"k{level}:\n" for level in range(3000)) + "  " * 3000 + "end: 1\n",
        }
        for name, text in hostile.items():
            (packs_dir / "x.yaml").write_text(text, encoding="utf-8")
            with self.subTest(name):
                done = self.cli("packs.py", "--repo", str(self.root))
                err = done.stderr.decode()
                self.assertNotIn("Traceback", err + done.stdout.decode())
                self.assertNotEqual(done.returncode, 0)
                self.assertTrue(err.strip() or done.stdout.strip())

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_refused_ledger_is_not_rewritten_by_a_command_that_writes(self):
        path = self.with_count("9" * 5000)
        before = path.read_bytes()
        done = self.cli("ledger.py", "--file", str(path), "set", "py-flow-001", "accepted", "--note", "again")
        self.assert_clean_refusal(done, digits=5000)
        self.assertEqual(path.read_bytes(), before)
        self.assertFalse(self.exists("AGENTS.md"))


if __name__ == "__main__":
    unittest.main()
