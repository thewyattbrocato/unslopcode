"""How a required rule is exported: first, before the budget, never dropped, and a model-judged one still unchecked.

Every test runs export.py as a command on a real repository folder and compares AGENTS.md bytes, or the command's own
refusal, with a value written out by hand. The budget numbers are the ledger's (`budget.instructed_max`) and the
documented block limit of about 2000 tokens, counted as characters divided by 4 and rounded up.
"""
# Assisted-by: Claude Code (agent worker), approved by the project owner
import math
import re
import unittest

import helpers  # noqa: F401  (puts the skill's scripts on sys.path)
import _config
from helpers import SKILL
from packcli import ORG, PackCase, REASON, accepted_instructed, judged, pack_text, rule, stderr_of, stdout_of
from samples import counts

BEGIN, END = _config.BLOCK_BEGIN, _config.BLOCK_END
HEADER = (f"Generated from `{_config.LEDGER_DIR}/rules.yaml`. "
          "Edit the ledger and export again; edits inside this block are overwritten.")
LABEL = "[unchecked: model-judged, no tool verifies it]"
WEAKEN = "Never weaken a test to make a change pass."
UNTIL = "2026-12-01"


def block(*lines):
    return f"{BEGIN}\n{HEADER}\n\n" + "".join(line + "\n" for line in lines) + f"{END}\n"


def line(rule_id, instruction=None):
    return f"- {instruction or f'Instruction for {rule_id}.'} ({rule_id})"


def waived(rule_id="py-err-003"):
    return accepted_instructed(rule_id) | {
        "status": "skipped", "decision": {"date": "2026-11-10"}, "counts": counts(accepted=1, skipped=1),
        "history": [{"date": "2026-11-09", "summary": "added as accepted"}, {"date": "2026-11-10", "summary": "status accepted -> skipped"}],
        "waiver": {"owner": "Dana Lee", "reason": "Next quarter.", "expiry": UNTIL}}


class RequiredRulesAreExportedFirst(PackCase):
    def test_a_required_rule_comes_before_the_others_whatever_its_id(self):
        self.put_pack(pack_text(rules=[("py-sql-001", True, REASON)]))
        self.put_rules(accepted_instructed("py-err-003"), accepted_instructed("py-err-004"), accepted_instructed("py-sql-001"))
        done = self.export_on(None, "--write")
        self.assertEqual(done.returncode, 0, stderr_of(done))
        self.assertEqual(self.read("AGENTS.md"), block(line("py-sql-001"), line("py-err-003"), line("py-err-004")).encode())

    def test_the_one_enforced_line_still_leads_and_required_prose_follows_it(self):
        self.put_pack(pack_text(rules=[("py-sql-001", True, REASON), ("py-err-001", True, "Silent failures hide bugs.")]))
        self.put_rules(rule(id="py-err-001"), accepted_instructed("py-err-003"), accepted_instructed("py-sql-001"))
        done = self.export_on(None, "--write")
        self.assertEqual(done.returncode, 0, stderr_of(done))
        self.assertEqual(
            self.read("AGENTS.md"),
            block("- Before finishing, run `ruff check src`; it covers every enforced rule.", line("py-sql-001"), line("py-err-003")).encode())

    def test_without_a_pack_the_block_is_what_it_always_was(self):
        self.put_rules(accepted_instructed("py-err-003"), accepted_instructed("py-sql-001"))
        done = self.export_on(None, "--write")
        self.assertEqual(done.returncode, 0, stderr_of(done))
        self.assertEqual(self.read("AGENTS.md"), block(line("py-err-003"), line("py-sql-001")).encode())

    def test_a_required_rule_waived_today_is_set_aside_and_left_out(self):
        self.put_pack(pack_text())
        self.put_rules(waived(), accepted_instructed("py-err-004"))
        done = self.export_on(UNTIL, "--write")
        self.assertEqual(done.returncode, 0, stderr_of(done))
        self.assertEqual(self.read("AGENTS.md"), block(line("py-err-004")).encode())


class ARequiredRuleThatIsNotAccepted(PackCase):
    def setUp(self):
        super().setUp()
        self.put_pack(pack_text())

    def refused(self, *words, date=None):
        done = self.export_on(date, "--write")
        self.assertEqual(done.returncode, 1, stdout_of(done))
        message = stderr_of(done)
        self.assertNotIn("Traceback", message)
        for word in ("py-err-003", ORG, REASON, "accept", "waive", *words):
            self.assertIn(word, message)
        self.assertFalse(self.exists("AGENTS.md"), "nothing is written when the export is refused")

    def test_a_rule_the_ledger_does_not_hold_stops_the_export(self):
        self.put_rules(accepted_instructed("py-err-004"))
        self.refused()

    def test_a_rule_that_is_skipped_deferred_or_proposed_stops_it_too(self):
        history = [{"date": "2026-11-09", "summary": "added as accepted"}]
        skipped = accepted_instructed("py-err-003") | {
            "status": "skipped", "decision": {"date": "2026-11-10"}, "counts": counts(accepted=1, skipped=1),
            "history": history + [{"date": "2026-11-10", "summary": "status accepted -> skipped"}]}
        deferred = accepted_instructed("py-err-003") | {
            "status": "deferred", "decision": {"date": "2026-11-10", "revisit_after": "2027-01-01"}, "counts": counts(accepted=1, deferred=1),
            "history": history + [{"date": "2026-11-10", "summary": "status accepted -> deferred"}]}
        proposed = {k: v for k, v in accepted_instructed("py-err-003").items() if k not in ("decision", "history", "counts")} | {"status": "proposed"}
        for label, entry in (("skipped", skipped), ("deferred", deferred), ("proposed", proposed)):
            with self.subTest(label):
                self.put_rules(entry, accepted_instructed("py-err-004"))
                self.refused()

    def test_an_expired_waiver_stops_it_and_says_the_rule_is_required_again(self):
        self.put_rules(waived())
        self.refused("required again", UNTIL, date="2026-12-02")

    def test_the_expiry_day_itself_is_still_waived_and_exports(self):
        self.put_rules(waived(), accepted_instructed("py-err-004"))
        self.assertEqual(self.export_on(UNTIL, "--write").returncode, 0)

    def test_a_required_rule_accepted_as_advisory_is_refused_not_silently_left_out(self):
        self.put_rules(accepted_instructed("py-err-003") | {"tier": "advisory"})
        self.refused("advisory")


class AModelJudgedRuleThatIsRequired(PackCase):
    def setUp(self):
        super().setUp()
        self.put_pack(pack_text(rules=[("agent-test-001", True, "Weakened tests hid two regressions.")]))

    def test_it_is_exported_as_its_one_unchecked_line_without_a_pick_and_before_the_others(self):
        self.put_rules(accepted_instructed("py-err-003"), judged())
        done = self.export_on(None, "--write")
        self.assertEqual(done.returncode, 0, stderr_of(done))
        self.assertEqual(self.read("AGENTS.md"), block(f"- {LABEL} {WEAKEN} (agent-test-001)", line("py-err-003")).encode())

    def test_picking_it_as_well_does_not_add_it_twice(self):
        self.put_rules(accepted_instructed("py-err-003"), judged())
        done = self.export_on(None, "--include-model-judged", "agent-test-001", "--write")
        self.assertEqual(done.returncode, 0, stderr_of(done))
        self.assertEqual(self.read("AGENTS.md").count(b"(agent-test-001)"), 1)

    def test_it_counts_against_the_prose_budget_like_any_model_judged_line(self):
        self.put_rules(accepted_instructed("py-err-003"), accepted_instructed("py-err-004"), judged(), instructed_max=2)
        done = self.export_on(None, "--write")
        self.assertEqual(done.returncode, 1)
        self.assertFalse(self.exists("AGENTS.md"))
        self.assertIn("prose budget", stderr_of(done))
        self.assertIn("3", stderr_of(done))

    def test_a_model_judged_rule_that_is_only_proposed_stops_the_export(self):
        entry = judged()
        for key in ("decision", "history", "counts"):
            entry.pop(key)
        entry["status"] = "proposed"
        self.put_rules(accepted_instructed("py-err-003"), entry)
        done = self.export_on(None, "--write")
        self.assertEqual(done.returncode, 1)
        self.assertIn("agent-test-001", stderr_of(done))
        self.assertFalse(self.exists("AGENTS.md"))


class RequiredRulesAloneOverTheBudget(PackCase):
    IDS = ["py-err-003", "py-err-004", "py-sql-001", "py-sec-001"]

    def test_the_export_is_refused_and_says_by_how_much_and_drops_nothing(self):
        self.put_pack(pack_text(rules=[(i, True, REASON) for i in self.IDS[:3]]))
        self.put_rules(*[accepted_instructed(i) for i in self.IDS], instructed_max=2)
        done = self.export_on(None, "--write")
        self.assertEqual(done.returncode, 1, stdout_of(done))
        message = stderr_of(done)
        self.assertRegex(message, r"over by 1\b")
        for word in ("required", "3", "budget.instructed_max", "2"):
            self.assertIn(word, message)
        self.assertFalse(self.exists("AGENTS.md"), "no required rule is dropped to fit")
        self.assertEqual(stdout_of(done), "", "no partial block is shown")

    def test_exactly_at_the_budget_is_not_over_it(self):
        self.put_pack(pack_text(rules=[(i, True, REASON) for i in self.IDS[:2]]))
        self.put_rules(*[accepted_instructed(i) for i in self.IDS[:2]], instructed_max=2)
        done = self.export_on(None, "--write")
        self.assertEqual(done.returncode, 0, stderr_of(done))
        self.assertEqual(self.read("AGENTS.md"), block(line("py-err-003"), line("py-err-004")).encode())

    def test_other_rules_that_push_the_total_over_the_budget_are_refused_as_before_and_not_blamed_on_the_required_ones(self):
        self.put_pack(pack_text(rules=[(i, True, REASON) for i in self.IDS[:2]]))
        self.put_rules(*[accepted_instructed(i) for i in self.IDS], instructed_max=3)
        done = self.export_on(None, "--write")
        self.assertEqual(done.returncode, 1)
        self.assertFalse(self.exists("AGENTS.md"))
        self.assertIn("over the prose budget", stderr_of(done))
        self.assertNotIn("over by", stderr_of(done))

    def test_a_block_over_the_token_limit_by_required_rules_alone_says_by_how_many_tokens(self):
        found = [i for path in sorted((SKILL / "assets" / "catalog").glob("*.yaml"))
                 for i in re.findall(r"^\s*- id: ([a-z]+-[a-z]+-[0-9]{3})\s*$", path.read_text(), re.M)]
        ids = [i for i in dict.fromkeys(found) if not i.startswith("agent-")][:40]
        self.assertEqual(len(ids), 40)
        text = "x" * 190
        self.put_pack(pack_text(rules=[(i, True, REASON) for i in ids]))
        self.put_rules(*[accepted_instructed(i, f"{text}{n:03d}.") for n, i in enumerate(ids)], instructed_max=40)
        body = [f"- {text}{n:03d}. ({i})" for n, i in enumerate(ids)]
        wanted = math.ceil(len(block(*body)) / 4) - 2000
        self.assertGreater(wanted, 0)
        done = self.export_on(None, "--write")
        self.assertEqual(done.returncode, 1, stdout_of(done))
        self.assertRegex(stderr_of(done), rf"over by {wanted} tokens")
        self.assertFalse(self.exists("AGENTS.md"))


if __name__ == "__main__":
    unittest.main()
