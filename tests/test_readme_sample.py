"""The README's sample output is what its documented command prints, run again now.

The commands are cut out of the README by their fence marker (`sh sample`) and run by a real shell from the repository
root, on the repository's own invented sample project; the output block (`text sample-output`) is compared with what they
printed. A line of three dots in the block stands for lines left out, and nothing else may differ: the block starts and
ends where the real output does, every shown line is a real line, in order, and the gaps hold only real lines. The
command pins its one date, so no field of the output changes from run to run: VOLATILE, the set of fields this test
ignores, is empty, and a test below shows that two runs agree.
"""
# Assisted-by: Claude Code (agent worker), approved by the project owner
from __future__ import annotations

import os
import re
import subprocess
import tempfile
import unittest
from pathlib import Path

import toolskip
from helpers import ROOT, SKILL
from readmedoc import README, block

VOLATILE: tuple = ()  # regular expressions for output lines that legitimately change between runs; none do
MACHINE = re.compile(r"/Users/|/private/|/var/folders|/tmp/|/home/|[A-Za-z]:\\|\\\\")


def run_sample(commands: str) -> list:
    with tempfile.TemporaryDirectory() as scratch:
        env = {"PATH": os.environ["PATH"], "HOME": scratch, "TMPDIR": scratch, "LC_ALL": "C", "PYTHONDONTWRITEBYTECODE": "1"}
        done = subprocess.run(["sh", "-c", commands], cwd=ROOT, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    if done.returncode:
        raise AssertionError(f"the documented command failed ({done.returncode}):\n{done.stdout}")
    return normalise(done.stdout.splitlines())


def normalise(lines: list) -> list:
    return ["<volatile>" if any(re.search(pattern, line) for pattern in VOLATILE) else line for line in lines]


def explain_mismatch(shown: list, real: list):
    """None when `shown` is `real` with some runs of whole lines replaced by one `...` line, else a reason."""
    segments, current = [], []
    for line in shown:
        if line == "...":
            segments.append(current)
            current = []
        else:
            current.append(line)
    segments.append(current)
    if any(not segment for segment in segments):
        return "an ellipsis must sit between two shown lines"
    if len(segments) == 1:
        return None if segments[0] == real else "with no ellipsis the block must be the whole output"
    position = 0
    for index, segment in enumerate(segments):
        if index == 0:
            start = 0 if real[: len(segment)] == segment else -1
        elif index == len(segments) - 1:
            start = len(real) - len(segment) if len(real) - len(segment) >= position and real[len(real) - len(segment):] == segment else -1
        else:
            start = next((i for i in range(position, len(real) - len(segment) + 1) if real[i : i + len(segment)] == segment), -1)
        if start < 0:
            return f"shown lines are not in the real output where they are claimed: {segment[:2]}"
        position = start + len(segment)
    return None


def documented():
    text = README.read_text(encoding="utf-8")
    return block(text, "sh sample"), normalise(block(text, "text sample-output").splitlines())


class SampleOutput(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.commands, cls.shown = documented()
        cls.real = run_sample(cls.commands)

    # The printed block is the output of a machine that has ruff; without it export.py adds a note about the redundancy screen.
    @toolskip.skip_unless_on_path("ruff")
    def test_the_block_is_the_real_output_with_only_marked_omissions(self):
        self.assertIsNone(explain_mismatch(self.shown, self.real))

    def test_the_documented_command_runs_a_real_script_on_a_fixture_of_this_repository(self):
        self.assertIn(f"{SKILL.name}/scripts/ledger.py", self.commands)
        self.assertIn("tests/sample_repos/inventory-sync", self.commands)
        self.assertTrue((ROOT / "tests" / "sample_repos" / "inventory-sync").is_dir())

    def test_two_runs_print_the_same_so_no_field_needs_to_be_ignored(self):
        self.assertEqual(VOLATILE, ())
        self.assertEqual(run_sample(self.commands), self.real)

    def test_neither_the_commands_nor_the_output_name_a_machine_or_a_private_path(self):
        for label, text in (("commands", self.commands), ("output", "\n".join(self.shown))):
            with self.subTest(label):
                self.assertIsNone(MACHINE.search(text), MACHINE.search(text))
                self.assertNotIn(str(ROOT), text)
                self.assertNotIn(os.path.expanduser("~"), text)
        self.assertIsNone(MACHINE.search("\n".join(self.real)), "the real output names a path")

    def test_the_documented_run_leaves_the_repository_as_it_was(self):
        before = subprocess.run(["git", "status", "--porcelain", "--", "tests/sample_repos"], cwd=ROOT, capture_output=True, text=True).stdout
        run_sample(self.commands)
        after = subprocess.run(["git", "status", "--porcelain", "--", "tests/sample_repos"], cwd=ROOT, capture_output=True, text=True).stdout
        self.assertEqual(before, after)
        self.assertFalse((ROOT / "tests" / "sample_repos" / "inventory-sync" / "AGENTS.md").exists())


class TheComparison(unittest.TestCase):
    """The comparison itself must refuse what it is there to refuse."""

    REAL = ["a", "b", "c", "d", "e"]

    def test_a_faithful_trim_passes(self):
        self.assertIsNone(explain_mismatch(["a", "b", "...", "e"], self.REAL))
        self.assertIsNone(explain_mismatch(["a", "...", "c", "...", "e"], self.REAL))
        self.assertIsNone(explain_mismatch(self.REAL, self.REAL))

    def test_an_edited_invented_reordered_or_missing_line_fails(self):
        for shown in (["a", "B", "...", "e"], ["a", "x", "c", "d", "e"], ["a", "...", "d", "c", "...", "e"], ["a", "b", "c", "d"], ["b", "c", "d", "e"]):
            with self.subTest(shown):
                self.assertIsNotNone(explain_mismatch(shown, self.REAL))

    def test_an_ellipsis_at_an_end_or_doubled_fails(self):
        for shown in (["...", "b", "c", "d", "e"], ["a", "b", "c", "d", "..."], ["a", "...", "...", "e"]):
            with self.subTest(shown):
                self.assertIsNotNone(explain_mismatch(shown, self.REAL))


if __name__ == "__main__":
    unittest.main()
