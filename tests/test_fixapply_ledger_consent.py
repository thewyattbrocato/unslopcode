"""The ledger is written only for what the user was shown: apply names the note and its commit first, undo writes one only when asked."""
# Assisted-by: Claude Code (agent worker), approved by the project owner
import unittest
from pathlib import Path

from fixapply_support import LEDGER_DIR, LEDGER_FILE
from fixapply_support import ApplyCase, RULE, log_lines, status_of, tree_files
import ledger


class Consent(ApplyCase):
    def setUp(self):
        super().setUp()
        self.root = self.committed_repo(self.standard_files(mod_a={"unused": 2}, mod_b={}))
        self.plan_path, _ = self.plan(self.root, "--max-sites", "2")
        self.ledger_path = Path(self.root, LEDGER_DIR, "rules.yaml")
        self.original = tree_files(self.root)
        self.log_before = log_lines(self.root)

    def summaries(self):
        return [h["summary"] for h in ledger.find_rule(ledger.load_valid(self.ledger_path), RULE)["history"]]

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_the_confirmation_names_the_ledger_note_and_the_extra_commit_before_anything_is_written(self):
        before = self.snapshot(self.root)
        done = self.apply(self.plan_path, flags=False)
        self.assertEqual(done.returncode, 2, done.stdout)
        for words in (LEDGER_FILE, "one dated note", "one more commit", "--no-ledger", RULE):
            self.assertIn(words, done.stdout)
        self.assertEqual(self.snapshot(self.root), before)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_with_no_ledger_the_confirmation_says_the_ledger_is_left_alone_and_nothing_is_written_or_committed(self):
        done = self.apply(self.plan_path, "--no-ledger", flags=False)
        self.assertIn("ledger is not touched", done.stdout)
        self.assertNotIn("one more commit", done.stdout)
        applied = self.apply(self.plan_path, "--no-ledger")
        self.assertEqual(applied.returncode, 0, applied.stdout + applied.stderr)
        self.assertEqual(self.ledger_path.read_bytes(), self.original[LEDGER_FILE][2])
        self.assertEqual(len(log_lines(self.root)), len(self.log_before) + 2)  # the two batches, no ledger commit

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_undo_without_the_flag_writes_no_ledger_note_leaves_the_ledger_as_the_apply_made_it_and_the_tree_clean(self):
        self.assertEqual(self.apply(self.plan_path).returncode, 0)
        applied = self.ledger_path.read_bytes()
        done = self.undo(self.digest_of(self.plan_path), self.root)
        self.assertEqual((done.returncode, done.stderr), (0, ""), done.stdout)
        self.assertEqual(self.ledger_path.read_bytes(), applied)  # no note of the undo, and the apply's note is a record that stays
        self.assertEqual(status_of(self.root), "")
        self.assertIn("--ledger-note", done.stdout)
        after, before = tree_files(self.root), self.original
        self.assertEqual({k: v for k, v in after.items() if k != LEDGER_FILE}, {k: v for k, v in before.items() if k != LEDGER_FILE})

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_undo_with_the_flag_commits_the_note_as_its_own_commit_and_the_tree_is_clean(self):
        self.assertEqual(self.apply(self.plan_path).returncode, 0)
        done = self.undo(self.digest_of(self.plan_path), self.root, "--ledger-note")
        self.assertEqual((done.returncode, done.stderr), (0, ""), done.stdout)
        self.assertEqual(status_of(self.root), "")
        self.assertTrue(self.summaries()[-1].startswith("fixes undone by fixapply.py: 2 commits reverted"), self.summaries())
        self.assertIn("ledger note", log_lines(self.root)[0])
        self.assertEqual(self.summaries()[-2][:len("fixes applied by fixapply.py")], "fixes applied by fixapply.py")  # the apply's note stays, the undo's follows
        self.assertIn("committed", done.stdout)


if __name__ == "__main__":
    unittest.main()
