"""A note in a rule's history is not a decision: nothing counted moves, and the ledger stays valid.

The tests call the ledger function that fixapply.py uses, on real ledgers from samples.py, and compare with expectations written
out here: the history grows by the note, and every count, status and decision is what it was.
"""
# Assisted-by: Claude Code (agent worker), approved by the project owner
import copy
import unittest

import helpers  # noqa: F401  (puts the skill's scripts on sys.path)
import ledger
import samples


def accepted_ledger():
    entry = samples.rule(status="accepted", decision={"date": "2026-11-08", "note": "yes"},
                         history=[{"date": "2026-11-08", "summary": "added as accepted"}])
    entry["counts"] = samples.counts(accepted=1)
    return samples.ledger(entry)


class Note(unittest.TestCase):
    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_the_history_grows_by_the_note_and_nothing_else_changes(self):
        before = accepted_ledger()
        kept = copy.deepcopy(before)
        after = ledger.note_event(before, "py-err-001", "2026-12-01", "fixes applied by fixapply.py: 2 commits, 5 sites")
        self.assertEqual(before, kept, "the ledger passed in is not changed")
        old, new = before["rules"][0], after["rules"][0]
        self.assertEqual(new["history"], old["history"] + [{"date": "2026-12-01", "summary": "fixes applied by fixapply.py: 2 commits, 5 sites"}])
        for field in old:
            if field != "history":
                self.assertEqual(new[field], old[field], field)
        self.assertEqual({k: v for k, v in after.items() if k != "rules"}, {k: v for k, v in before.items() if k != "rules"})
        self.assertEqual(ledger.validate(after), [])
        self.assertEqual(ledger.history_counts(new["history"]), {"accepted": 1, "skipped": 0, "deferred": 0, "deviations": 0})

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_rule_with_no_history_gets_one(self):
        data = accepted_ledger()
        del data["rules"][0]["history"]
        after = ledger.note_event(data, "py-err-001", "2026-12-01", "fixes undone by fixapply.py: 1 commit reverted")
        self.assertEqual(after["rules"][0]["history"], [{"date": "2026-12-01", "summary": "fixes undone by fixapply.py: 1 commit reverted"}])
        self.assertEqual(ledger.validate(after), [])

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_note_that_reads_like_a_status_change_is_refused_because_it_would_count_as_a_decision(self):
        for words in ("added as accepted", "status accepted -> skipped", "status skipped -> accepted (deviation)"):
            with self.subTest(words):
                with self.assertRaises(ledger.LedgerError):
                    ledger.note_event(accepted_ledger(), "py-err-001", "2026-12-01", words)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_rule_the_ledger_does_not_hold_is_refused(self):
        with self.assertRaises(ledger.LedgerError):
            ledger.note_event(accepted_ledger(), "py-new-001", "2026-12-01", "fixes applied by fixapply.py: 1 commit, 1 site")

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_note_longer_than_a_history_line_may_be_is_not_valid_so_it_cannot_be_saved(self):
        after = ledger.note_event(accepted_ledger(), "py-err-001", "2026-12-01", "x" * 300)
        self.assertNotEqual(ledger.validate(after), [])


if __name__ == "__main__":
    unittest.main()
