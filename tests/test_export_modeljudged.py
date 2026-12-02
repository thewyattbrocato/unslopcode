"""Exporting a model-judged rule: only on an explicit pick, as one labelled line, inside the budget.

Every test runs export.py as a command on a real repository folder and a real ledger file and compares the
AGENTS.md bytes or the command's own output with a value written out here by hand.
"""
# Assisted-by: Claude Code (agent worker), approved by the project owner
import math
import unittest

import helpers  # noqa: F401  (puts the skill's scripts on sys.path)
import _config
import export
from exportcli import CliCase, instructed, judged
from samples import counts, ledger as make_ledger, mutated, rule

BEGIN, END = _config.BLOCK_BEGIN, _config.BLOCK_END
HEADER = (
    f"Generated from `{_config.LEDGER_DIR}/rules.yaml`. "
    "Edit the ledger and export again; edits inside this block are overwritten."
)
EARLY = "Prefer early returns over nested conditionals."
NAMES = "Name tests after the behaviour they pin down."
WEAKEN = "Never weaken a test to make a change pass."
LABEL = "[unchecked: model-judged, no tool verifies it]"
TOOL_CHECKED_BLOCK = (
    f"{BEGIN}\n{HEADER}\n\n"
    "- Before finishing, run `ruff check src`; it covers every enforced rule.\n"
    f"- {EARLY} (py-flow-001)\n"
    f"- {NAMES} (py-flow-002)\n"
    f"{END}\n"
)


def tool_checked_rules():
    return [rule(id="py-err-001"), instructed("py-flow-001"), instructed("py-flow-002", NAMES)]


class ModelJudgedExport(CliCase):
    def ledger_with(self, *extra, **budget):
        data = make_ledger(*tool_checked_rules(), *extra)
        if budget:
            data = mutated(data, lambda d: d["budget"].update(budget))
        self.put_ledger(data)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_an_accepted_model_judged_rule_is_not_exported_unless_picked(self):
        self.ledger_with(judged())
        done = self.export("--write")
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(self.read("AGENTS.md"), TOOL_CHECKED_BLOCK.encode())
        self.assertNotIn(b"agent-test-001", self.read("AGENTS.md"))
        self.assertNotIn(WEAKEN.encode(), done.stdout)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_pick_adds_one_line_marked_unchecked_after_the_tool_checked_lines(self):
        self.ledger_with(judged())
        done = self.export("--include-model-judged", "agent-test-001", "--write")
        self.assertEqual(done.returncode, 0, done.stderr)
        expected = TOOL_CHECKED_BLOCK.replace(END, f"- {LABEL} {WEAKEN} (agent-test-001)\n{END}")
        self.assertEqual(self.read("AGENTS.md"), expected.encode())

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_the_label_is_on_the_picked_line_and_on_no_tool_checked_line(self):
        self.ledger_with(judged())
        self.export("--include-model-judged", "agent-test-001", "--write")
        labelled = [line for line in self.read("AGENTS.md").decode().splitlines() if "unchecked" in line]
        self.assertEqual(labelled, [f"- {LABEL} {WEAKEN} (agent-test-001)"])

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_ledger_with_no_model_judged_rule_exports_exactly_as_before(self):
        self.ledger_with()
        done = self.export("--write", "--with-claude-md")
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(self.read("AGENTS.md"), TOOL_CHECKED_BLOCK.encode())
        self.assertEqual(self.read("CLAUDE.md"), b"@AGENTS.md\n")

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_two_picks_are_two_lines_in_id_order(self):
        self.ledger_with(judged("agent-test-002", "Run the tests before you finish."), judged())
        done = self.export("--include-model-judged", "agent-test-002", "--include-model-judged", "agent-test-001", "--write")
        self.assertEqual(done.returncode, 0, done.stderr)
        lines = self.read("AGENTS.md").decode().splitlines()
        self.assertEqual(
            lines[-3:-1],
            [f"- {LABEL} {WEAKEN} (agent-test-001)", f"- {LABEL} Run the tests before you finish. (agent-test-002)"],
        )

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_pick_is_not_remembered_by_the_next_export(self):
        self.ledger_with(judged())
        self.export("--include-model-judged", "agent-test-001", "--write")
        self.assertIn(b"agent-test-001", self.read("AGENTS.md"))
        again = self.export("--include-model-judged", "agent-test-001")
        self.assertNotIn(b"b/AGENTS.md", again.stdout)
        self.export("--write")
        self.assertEqual(self.read("AGENTS.md"), TOOL_CHECKED_BLOCK.encode())

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_the_dry_run_shows_the_picked_line_and_writes_nothing(self):
        self.ledger_with(judged())
        done = self.export("--include-model-judged", "agent-test-001")
        self.assertIn(f"+- {LABEL} {WEAKEN} (agent-test-001)".encode(), done.stdout)
        self.assertFalse(self.exists("AGENTS.md"))

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_pick_alone_is_exported_without_an_enforced_or_instructed_rule(self):
        self.put_ledger(make_ledger(judged()))
        done = self.export("--include-model-judged", "agent-test-001", "--write")
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertIn(f"- {LABEL} {WEAKEN} (agent-test-001)\n".encode(), self.read("AGENTS.md"))

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_pick_that_lands_exactly_on_the_prose_limit_is_exported(self):
        self.put_ledger(mutated(
            make_ledger(instructed("py-flow-001"), instructed("py-flow-002", NAMES), judged()),
            lambda d: d["budget"].update(instructed_max=3),
        ))
        done = self.export("--include-model-judged", "agent-test-001", "--write")
        self.assertEqual(done.returncode, 0, done.stderr)
        text = self.read("AGENTS.md").decode()
        self.assertEqual(text.count("(py-flow-00"), 2)
        self.assertIn(f"- {LABEL} {WEAKEN} (agent-test-001)\n", text)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_the_same_id_given_twice_is_one_line(self):
        self.ledger_with(judged())
        done = self.export("--include-model-judged", "agent-test-001", "--include-model-judged", "agent-test-001", "--write")
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(self.read("AGENTS.md").decode().count("(agent-test-001)"), 1)
        self.assertEqual(self.read("AGENTS.md"), TOOL_CHECKED_BLOCK.replace(END, f"- {LABEL} {WEAKEN} (agent-test-001)\n{END}").encode())

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_path_the_instruction_names_that_exists_in_the_repository_is_exported(self):
        self.ledger_with(judged(instruction="Never edit `src/db.py` by hand."))
        done = self.export("--include-model-judged", "agent-test-001", "--write")
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertIn(f"- {LABEL} Never edit `src/db.py` by hand. (agent-test-001)\n", self.read("AGENTS.md").decode())


class PicksThatAreRefused(CliCase):
    def refused(self, pick, expected):
        done = self.export("--include-model-judged", pick, "--write")
        self.assertEqual(done.returncode, 1, done.stdout + done.stderr)
        self.assertIn(expected, done.stderr.decode())
        self.assertFalse(self.exists("AGENTS.md"))

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_an_id_that_is_not_in_the_ledger(self):
        self.put_ledger(make_ledger(judged()))
        self.refused("agent-test-009", "agent-test-009: not in the ledger")

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_pick_beside_enforced_rules_with_no_check_command_is_a_refusal_not_a_crash(self):
        self.put_ledger(mutated(make_ledger(rule(id="py-err-001"), judged()), lambda d: d["export"].pop("check_command")))
        done = self.export("--include-model-judged", "agent-test-001", "--write")
        self.assertEqual(done.returncode, 1, done.stdout + done.stderr)
        self.assertIn("refused: accepted enforced rules need export.check_command", done.stderr.decode())
        self.assertNotIn(b"Traceback", done.stderr)
        self.assertFalse(self.exists("AGENTS.md"))

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_all_and_patterns_are_not_ids(self):
        self.put_ledger(make_ledger(judged()))
        for pick in ("all", "*", "agent-*", "agent-test-001,agent-test-002"):
            with self.subTest(pick):
                self.refused(pick, f"{pick}: a pick names one rule id")

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_tool_checked_rule(self):
        self.put_ledger(make_ledger(rule(id="py-err-001")))
        self.refused("py-err-001", "py-err-001: not a model-judged rule")

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_model_judged_rule_that_is_not_accepted(self):
        moved = {
            "skipped": {"counts": counts(accepted=1, skipped=1), "decision": {"date": "2026-11-09"}},
            "deferred": {"counts": counts(accepted=1, deferred=1), "decision": {"date": "2026-11-09", "revisit_after": "2027-01-15"}},
        }
        for status, extra in moved.items():
            with self.subTest(status):
                history = [
                    {"date": "2026-11-08", "summary": "added as accepted"},
                    {"date": "2026-11-09", "summary": f"status accepted -> {status}"},
                ]
                self.put_ledger(make_ledger(judged(status=status, history=history, **extra)))
                self.refused("agent-test-001", f"agent-test-001: status is {status}")

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_pick_that_would_leave_the_prose_budget(self):
        self.put_ledger(mutated(
            make_ledger(instructed("py-flow-001"), instructed("py-flow-002", NAMES), judged()),
            lambda d: d["budget"].update(instructed_max=2),
        ))
        self.assertEqual(self.export("--write").returncode, 0)
        before = self.read("AGENTS.md")
        done = self.export("--include-model-judged", "agent-test-001", "--write")
        self.assertEqual(done.returncode, 1)
        self.assertIn("agent-test-001: over the prose budget", done.stderr.decode())
        self.assertIn("budget.instructed_max is 2", done.stderr.decode())
        self.assertEqual(self.read("AGENTS.md"), before)
        self.assertIn(b"(py-flow-001)", before)
        self.assertIn(b"(py-flow-002)", before)

    def block_size_case(self, pick_length):
        """A ledger whose block is near 2000 tokens, and the number of characters its block has without the pick."""
        rules = [instructed(f"py-flow-{n:03d}", f"{'x' * 190} {n:03d}") for n in range(1, 37)]
        self.put_ledger(mutated(make_ledger(*rules), lambda d: d["budget"].update(instructed_max=40)))
        self.assertEqual(self.export("--write").returncode, 0)
        block = self.read("AGENTS.md").decode()
        self.assertTrue(block.endswith(END + "\n"))
        self.put_ledger(mutated(
            make_ledger(*rules, judged(instruction="y" * pick_length)), lambda d: d["budget"].update(instructed_max=40)
        ))
        return len(block) - 1, block

    def pick_length_for(self, tokens):
        """The instruction length that makes the block with the pick exactly `tokens` tokens (characters / 4, rounded up)."""
        block_chars, _ = self.block_size_case(1)
        added_around_instruction = 1 + len(f"- {LABEL} ") + len(" (agent-test-001)")
        return tokens * 4 - block_chars - added_around_instruction

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_pick_that_would_make_the_block_pass_2000_tokens_is_refused(self):
        length = self.pick_length_for(2000) + 1
        self.assertTrue(1 <= length <= 200, length)
        _, before = self.block_size_case(length)
        done = self.export("--include-model-judged", "agent-test-001", "--write")
        self.assertEqual(done.returncode, 1)
        self.assertIn("agent-test-001: over the block budget", done.stderr.decode())
        self.assertIn("2000", done.stderr.decode())
        self.assertEqual(self.read("AGENTS.md").decode(), before)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_pick_that_makes_the_block_exactly_2000_tokens_is_exported(self):
        length = self.pick_length_for(2000)
        self.assertTrue(1 <= length <= 200, length)
        self.block_size_case(length)
        done = self.export("--include-model-judged", "agent-test-001", "--write")
        self.assertEqual(done.returncode, 0, done.stderr)
        written = self.read("AGENTS.md").decode()
        self.assertEqual(math.ceil((len(written) - 1) / 4), 2000)
        self.assertIn(f"- {LABEL} {'y' * length} (agent-test-001)\n", written)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_retired_model_judged_rule(self):
        history = [{"date": "2026-11-08", "summary": "added as accepted"}, {"date": "2026-11-09", "summary": "status accepted -> retired"}]
        self.put_ledger(make_ledger(judged(status="retired", history=history, counts=counts(accepted=1))))
        self.refused("agent-test-001", "agent-test-001: status is retired")

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_path_the_instruction_names_that_is_not_in_the_repository(self):
        for path in ("src/missing.py", "../outside.py", "/etc/hosts"):
            with self.subTest(path):
                self.put_ledger(make_ledger(judged(instruction=f"Never edit `{path}` by hand.")))
                self.refused("agent-test-001", f"agent-test-001: instruction names `{path}`, which does not exist")

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_second_pick_that_passes_the_prose_budget_with_the_first_is_refused_and_so_is_the_whole_export(self):
        self.put_ledger(mutated(
            make_ledger(instructed("py-flow-001"), judged(), judged("agent-test-002", "Run the tests before you finish.")),
            lambda d: d["budget"].update(instructed_max=2),
        ))
        done = self.export("--include-model-judged", "agent-test-001", "--include-model-judged", "agent-test-002", "--write")
        self.assertEqual(done.returncode, 1)
        text = done.stderr.decode()
        self.assertIn("agent-test-002: over the prose budget", text)
        self.assertIn("it would be prose line 3 and budget.instructed_max is 2", text)
        self.assertNotIn("agent-test-001: over", text)
        self.assertFalse(self.exists("AGENTS.md"))

    def two_picks_each_exactly_2000_tokens_alone(self):
        """A ledger whose block is 2000 tokens with either pick alone, so the two picks together pass the limit."""
        length = self.pick_length_for(2000)
        self.assertTrue(1 <= length <= 200, length)
        rules = [instructed(f"py-flow-{n:03d}", f"{'x' * 190} {n:03d}") for n in range(1, 37)]
        self.put_ledger(mutated(
            make_ledger(*rules, judged(instruction="y" * length), judged("agent-test-002", "z" * length)),
            lambda d: d["budget"].update(instructed_max=40),
        ))
        return length

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_each_of_two_picks_fits_the_block_alone_and_the_second_is_refused_beside_the_first(self):
        self.two_picks_each_exactly_2000_tokens_alone()
        for pick in ("agent-test-001", "agent-test-002"):
            with self.subTest(alone=pick):
                done = self.export("--include-model-judged", pick)
                self.assertEqual(done.returncode, 0, done.stderr)
        before = self.read("AGENTS.md")  # the tool-checked block the setup exported
        done = self.export("--include-model-judged", "agent-test-001", "--include-model-judged", "agent-test-002", "--write")
        self.assertEqual(done.returncode, 1)
        text = done.stderr.decode()
        self.assertIn("agent-test-002: over the block budget", text)
        self.assertNotIn("agent-test-001: over", text)
        self.assertEqual(self.read("AGENTS.md"), before)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_refused_pick_names_what_to_do_and_drops_no_tool_checked_rule(self):
        self.put_ledger(mutated(
            make_ledger(rule(id="py-err-001"), instructed("py-flow-001"), judged()),
            lambda d: d["budget"].update(instructed_max=1),
        ))
        done = self.export("--include-model-judged", "agent-test-001", "--write")
        self.assertEqual(done.returncode, 1)
        self.assertIn("raise budget.instructed_max or retire a rule", done.stderr.decode())
        self.assertEqual(self.export("--write").returncode, 0)
        text = self.read("AGENTS.md").decode()
        self.assertIn("(py-flow-001)", text)
        self.assertIn("ruff check src", text)


class TheRuleIsStatedAndHeldTwice(CliCase):
    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_the_help_says_a_pick_is_only_for_an_id_the_user_named(self):
        text = " ".join(self.cli("export.py", "--help").stdout.decode().split())
        self.assertIn("--include-model-judged ID", text)
        self.assertIn("only for an id the user named", text)
        self.assertIn("never by default or in an accept-all", text)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_model_judged_rule_marked_instructed_is_never_a_line_even_when_the_ledger_check_missed_it(self):
        """The ledger refuses such a rule (see test_ledger); this holds the export to the same rule on its own, with a
        ledger value that skipped that check, so one broken gate does not put an unlabelled model-judged line in the block."""
        data = make_ledger(instructed("py-flow-001"), {**judged(), "tier": "instructed"}, {**judged("agent-test-002"), "tier": "enforced"})
        self.assertEqual(export.body_lines(data), [f"- {EARLY} (py-flow-001)"])
        self.assertEqual([rule["id"] for rule in export.exported_rules(data)], ["py-flow-001"])


if __name__ == "__main__":
    unittest.main()
