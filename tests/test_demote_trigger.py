"""`demote.py candidates` offers a rule only on the provisional owner-delegated trigger, and nothing else.

The trigger: the rule was accepted (and so exported), then skipped or deviated at least 3 times over at least 2 distinct
calendar days in its own history, with no acceptance after the first of those. The evidence is the ledger history alone:
whether the managed block of AGENTS.md still carries the rule's line, or AGENTS.md exists, does not matter. Deferred does
not count, and neither do another rule's counts, a waiver or a bare count with no dated history.
"""
# Assisted-by: Claude Code (agent worker), approved by the project owner
import unittest

from demotecli import BEGIN, DemoteCase, EARLY_SKIPS, rule_after
import ledger


class TheTriggerBoundary(DemoteCase):
    def offered_after(self, steps, **overrides) -> list:
        self.build([rule_after("py-flow-001", steps, **overrides)])
        return self.offered()

    def test_two_skips_over_two_days_are_not_enough(self):
        steps = [("2026-11-01", "accepted"), ("2026-11-02", "skipped"), ("2026-11-03", "deferred"), ("2026-11-04", "skipped")]
        self.assertEqual(self.offered_after(steps), [])

    def test_three_skips_on_one_day_are_one_session(self):
        steps = [("2026-11-01", "accepted"), ("2026-11-02", "skipped"), ("2026-11-02", "deferred"), ("2026-11-02", "skipped"),
                 ("2026-11-02", "deferred"), ("2026-11-02", "skipped")]
        self.assertEqual(self.offered_after(steps), [])

    def test_three_skips_over_two_days_are_offered_with_their_evidence(self):
        steps = [("2026-11-01", "accepted"), ("2026-11-02", "skipped"), ("2026-11-02", "deferred"), ("2026-11-02", "skipped"),
                 ("2026-11-04", "deferred"), ("2026-11-04", "skipped")]
        self.build([rule_after("py-flow-001", steps)])
        found = self.candidates()
        self.assertEqual([entry["id"] for entry in found["candidates"]], ["py-flow-001"])
        entry = found["candidates"][0]
        self.assertEqual(entry["sessions"], ["2026-11-02", "2026-11-04"])
        self.assertEqual([(d["date"], d["kind"]) for d in entry["decisions"]],
                         [("2026-11-02", "skipped"), ("2026-11-02", "skipped"), ("2026-11-04", "skipped")])
        self.assertEqual(found["trigger"], {"min_decisions": 3, "min_sessions": 2})

    def test_an_accept_after_the_first_skip_ends_the_offer(self):
        steps = [("2026-11-01", "accepted"), ("2026-11-02", "skipped"), ("2026-11-03", "accepted"), ("2026-11-04", "skipped"),
                 ("2026-11-05", "deferred"), ("2026-11-06", "skipped")]
        self.assertEqual(self.offered_after(steps), [])

    def test_an_accept_before_the_first_skip_does_not(self):
        self.assertEqual(self.offered_after(EARLY_SKIPS), ["py-flow-001"])

    def test_a_rule_that_is_accepted_now_is_not_offered(self):
        steps = [*EARLY_SKIPS, ("2026-11-06", "accepted")]
        self.assertEqual(self.offered_after(steps), [])

    def test_an_accepted_status_the_history_does_not_show_still_blocks_the_offer(self):
        self.build([rule_after("py-flow-001", EARLY_SKIPS, status="accepted", decision={"date": "2026-11-06"})])
        self.assertEqual(self.offered(), [])

    def test_adding_a_reason_to_a_skip_is_not_a_second_decision(self):
        history = [{"date": "2026-11-01", "summary": "added as accepted"},
                   {"date": "2026-11-02", "summary": "status accepted -> skipped"},
                   {"date": "2026-11-03", "summary": "status skipped -> skipped (deviation)"},
                   {"date": "2026-11-04", "summary": "status skipped (deviation) -> deferred"},
                   {"date": "2026-11-05", "summary": "status deferred -> skipped"}]
        entry = rule_after("py-flow-001", EARLY_SKIPS, history=history, decision={"date": "2026-11-05"},
                           counts={"accepted": 1, "skipped": 2, "deferred": 1, "deviations": 1})
        self.build([entry])
        self.assertEqual(self.offered(), [])

    def test_a_deviation_is_a_skipped_decision_and_counts_once(self):
        steps = [("2026-11-01", "accepted"), ("2026-11-02", "deviated"), ("2026-11-03", "deferred"), ("2026-11-04", "skipped"),
                 ("2026-11-05", "deferred"), ("2026-11-06", "deviated")]
        self.build([rule_after("py-flow-001", steps)])
        entry = self.candidates()["candidates"][0]
        self.assertEqual([d["kind"] for d in entry["decisions"]], ["deviated", "skipped", "deviated"])

    def test_deferred_decisions_are_not_counted(self):
        steps = [("2026-11-01", "accepted"), ("2026-11-02", "skipped"), ("2026-11-03", "deferred"), ("2026-11-04", "skipped"),
                 ("2026-11-05", "deferred")]
        self.assertEqual(ids_of(self, steps), [])

    def test_the_day_of_a_deferral_is_not_a_session(self):
        steps = [("2026-11-01", "accepted"), ("2026-11-02", "skipped"), ("2026-11-02", "deferred"), ("2026-11-02", "skipped"),
                 ("2026-11-02", "deferred"), ("2026-11-02", "skipped"), ("2026-11-09", "deferred")]
        self.assertEqual(ids_of(self, steps), [])

    def test_a_count_with_no_dated_history_is_not_evidence(self):
        entry = rule_after("py-flow-001", [("2026-11-01", "accepted"), ("2026-11-02", "skipped")], history=[],
                           counts={"accepted": 1, "skipped": 9, "deferred": 0, "deviations": 0})
        self.build([entry])
        self.assertEqual(self.offered(), [])

    def test_another_rules_decisions_are_not_this_rules(self):
        weak = rule_after("py-flow-001", [("2026-11-01", "accepted"), ("2026-11-02", "skipped")])
        strong = rule_after("py-flow-002", EARLY_SKIPS)
        self.build([weak, strong])
        self.assertEqual(self.offered(), ["py-flow-002"])

    def test_a_waiver_is_not_a_decision(self):
        steps = [("2026-11-01", "accepted"), ("2026-11-02", "skipped"), ("2026-11-03", "deferred"), ("2026-11-04", "skipped")]
        self.assertEqual(self.offered_after(steps, waiver={"owner": "platform", "reason": "one-off", "expiry": "2027-01-01"}), [])

    def test_a_rule_that_was_never_accepted_is_not_offered(self):
        steps = [("2026-11-01", "skipped"), ("2026-11-02", "deferred"), ("2026-11-03", "skipped"), ("2026-11-04", "deferred"),
                 ("2026-11-05", "skipped")]
        self.assertEqual(self.offered_after(steps), [])

    def test_a_rule_whose_line_is_not_in_the_block_is_offered_all_the_same(self):
        self.build([rule_after("py-flow-001", EARLY_SKIPS)])
        agents = self.root / "AGENTS.md"
        agents.write_bytes(agents.read_bytes().replace(b"- Instruction for py-flow-001. (py-flow-001)\n", b""))
        self.assertNotIn(b"py-flow-001", agents.read_bytes())
        self.assertEqual(self.offered(), ["py-flow-001"])

    def test_an_enforced_rule_has_no_line_of_its_own_and_is_not_offered(self):
        self.build([rule_after("py-flow-001", EARLY_SKIPS, tier="enforced", detection={"method": "ruff", "ref": "S110"})])
        self.assertEqual(self.offered(), [])

    def test_a_demoted_rule_is_not_offered_again(self):
        self.build([rule_after("py-flow-001", EARLY_SKIPS)])
        self.assertEqual(self.move("py-flow-001", "--write").returncode, 0)
        self.assertEqual(self.offered(), [])

    def test_the_offer_does_not_need_a_readable_agents_md(self):
        for name, damage in (("no file", None), ("no block", b"# Notes only\n"), ("not UTF-8", b"\xff\xfe caf\xe9\n"),
                             ("broken markers", BEGIN + b"\nno end\n")):
            with self.subTest(name):
                self.build([rule_after("py-flow-001", EARLY_SKIPS)])
                agents = self.root / "AGENTS.md"
                agents.unlink() if damage is None else agents.write_bytes(damage)
                done = self.cli("demote.py", "candidates", "--repo", str(self.root))
                self.assertEqual(done.returncode, 0, done.stderr)
                self.assertIn("py-flow-001", done.stdout.decode())
                self.assertEqual(self.offered(), ["py-flow-001"])


class TheRealisticOrder(DemoteCase):
    """accept, export --write, skip on three decisions over two days, export --write again: the line is gone, the offer is not."""

    def test_a_rule_the_export_already_dropped_is_offered_with_its_evidence(self):
        steps = [("2026-11-01", "accepted"), ("2026-11-02", "skipped"), ("2026-11-03", "deferred"), ("2026-11-04", "skipped"),
                 ("2026-11-05", "deferred"), ("2026-11-05", "skipped")]
        self.lived([], steps)
        self.assertNotIn(b"py-flow-001", self.read("AGENTS.md"), "the second export took the line out of the block")
        found = self.candidates()
        self.assertEqual([entry["id"] for entry in found["candidates"]], ["py-flow-001"])
        self.assertEqual(found["candidates"][0]["sessions"], ["2026-11-02", "2026-11-04", "2026-11-05"])
        self.assertIn("py-flow-001", self.cli("demote.py", "candidates", "--repo", str(self.root)).stdout.decode())

    def test_two_skips_after_the_export_are_not_enough(self):
        self.lived([], [("2026-11-01", "accepted"), ("2026-11-02", "skipped"), ("2026-11-03", "deferred"), ("2026-11-04", "skipped")])
        self.assertEqual(self.offered(), [])

    def test_three_skips_on_one_day_after_the_export_are_one_session(self):
        self.lived([], [("2026-11-01", "accepted"), ("2026-11-02", "skipped"), ("2026-11-02", "deferred"), ("2026-11-02", "skipped"),
                        ("2026-11-02", "deferred"), ("2026-11-02", "skipped")])
        self.assertEqual(self.offered(), [])

    def test_a_deviation_after_the_export_counts_as_one_skip(self):
        self.lived([], [("2026-11-01", "accepted"), ("2026-11-02", "deviated"), ("2026-11-03", "deferred"), ("2026-11-04", "skipped"),
                        ("2026-11-05", "deferred"), ("2026-11-06", "deviated")])
        self.assertEqual([d["kind"] for d in self.candidates()["candidates"][0]["decisions"]], ["deviated", "skipped", "deviated"])

    def test_a_later_accept_ends_the_offer(self):
        self.lived([], [("2026-11-01", "accepted"), ("2026-11-02", "skipped"), ("2026-11-03", "deferred"), ("2026-11-04", "skipped"),
                        ("2026-11-05", "accepted"), ("2026-11-06", "skipped")])
        self.assertEqual(self.offered(), [])

    def test_another_rules_skips_are_not_this_rules(self):
        self.lived([rule_after("py-flow-002", [("2026-11-01", "accepted")])],
                   [("2026-11-01", "accepted"), ("2026-11-02", "skipped")])
        self.assertEqual(self.offered(), [])

    def test_a_rule_the_user_has_since_retired_is_not_offered_and_cannot_be_moved(self):
        self.lived([], EARLY_SKIPS)
        self.assertEqual(self.offered(), ["py-flow-001"])
        path = self.root / ledger.DEFAULT_FILE
        data = ledger.load_valid(path)
        entry = ledger.find_rule(data, "py-flow-001")
        entry["status"] = "retired"
        entry["decision"] = {"date": "2026-11-10"}
        entry["history"].append({"date": "2026-11-10", "summary": "retired: the team dropped the convention"})
        ledger.save(path, data)
        self.assertEqual(self.offered(), [])
        before = self.tree()
        for flags in ((), ("--write",)):
            done = self.move("py-flow-001", *flags)
            self.assertEqual(done.returncode, 1, done.stdout.decode())
            self.assertIn("retired", done.stderr.decode())
            self.assert_nothing_changed(before)

    def test_a_demoted_rule_is_not_offered_again(self):
        self.lived([], EARLY_SKIPS)
        self.assertEqual(self.offered(), ["py-flow-001"])
        self.assertEqual(self.move("py-flow-001", "--write").returncode, 0)
        self.assertEqual(self.offered(), [])


def ids_of(case, steps) -> list:
    case.build([rule_after("py-flow-001", steps)])
    return case.offered()


class WhatTheOfferShows(DemoteCase):
    def test_the_text_offer_shows_counts_dates_and_the_provisional_default_plainly(self):
        self.build([rule_after("py-flow-001", EARLY_SKIPS)])
        done = self.cli("demote.py", "candidates", "--repo", str(self.root))
        text = done.stdout.decode()
        self.assertEqual(done.returncode, 0, done.stderr)
        for expected in ("py-flow-001", "Title of py-flow-001", "3 times", "2026-11-02", "2026-11-04", "2026-11-05",
                         "provisional owner-delegated default", "nothing moves without your yes", "accepted and exported"):
            self.assertIn(expected, text)

    def test_listing_candidates_writes_nothing(self):
        self.build([rule_after("py-flow-001", EARLY_SKIPS)])
        before = self.tree()
        self.assertEqual(self.cli("demote.py", "candidates", "--repo", str(self.root)).returncode, 0)
        self.assertEqual(self.candidates()["candidates"][0]["id"], "py-flow-001")
        self.assert_nothing_changed(before)

    def test_nothing_to_offer_says_so_and_exits_zero(self):
        self.build([rule_after("py-flow-001", [("2026-11-01", "accepted"), ("2026-11-02", "skipped")])])
        done = self.cli("demote.py", "candidates", "--repo", str(self.root))
        self.assertEqual(done.returncode, 0)
        self.assertIn("no rule meets the demote trigger", done.stdout.decode())


if __name__ == "__main__":
    unittest.main()
