"""`demote.py move` and `demote.py promote`: what changes, what must not, and that the printed undo undoes it exactly.

The oracle is the bytes: AGENTS.md outside its managed block must be identical before and after, the block must lose
exactly the one line, and after the undo the whole file must be the original bytes.
"""
# Assisted-by: Claude Code (agent worker), approved by the project owner
import unittest
from pathlib import Path

from demotecli import BEGIN, DEFAULT_SKILL, DemoteCase, END, EARLY_SKIPS, block_lines, outside_block, rule_after
from exportcli import judged
from _config import RULE_END
import ledger
from samples import rule

LINE = b"- Instruction for py-flow-001. (py-flow-001)"


class Setup(DemoteCase):
    def stale(self, **options):
        """py-flow-001 was skipped three times since it was exported; py-flow-002 and the enforced rule are untouched."""
        kept = rule(id="py-flow-002", tier="instructed", detection={"method": "script"}, instruction="Instruction for py-flow-002.")
        self.build([rule_after("py-flow-001", EARLY_SKIPS), kept, rule()], **options)


class Move(Setup):
    def test_without_write_it_shows_the_change_and_writes_nothing(self):
        self.stale()
        before = self.tree()
        done = self.move("py-flow-001")
        self.assertEqual(done.returncode, 0, done.stderr)
        out = done.stdout.decode()
        self.assertIn("dry run", out + done.stderr.decode())
        self.assertIn("-" + LINE.decode(), out)
        self.assert_nothing_changed(before)

    def test_write_removes_exactly_that_one_line_from_the_block_and_nothing_else_in_the_file(self):
        self.stale()
        original = self.read("AGENTS.md")
        done = self.move("py-flow-001", "--write")
        self.assertEqual(done.returncode, 0, done.stderr)
        changed = self.read("AGENTS.md")
        self.assertEqual(outside_block(changed), outside_block(original))
        self.assertEqual(block_lines(changed), [line for line in block_lines(original) if line != LINE])
        self.assertEqual(len(block_lines(original)) - len(block_lines(changed)), 1)

    def test_the_rule_is_written_into_a_skill_file_with_its_text_source_and_rationale(self):
        self.stale()
        self.assertEqual(self.move("py-flow-001", "--write").returncode, 0)
        text = self.skill_text()
        self.assertTrue(text.startswith("---\nname: demoted-rules\ndescription: "), text[:80])
        for expected in ("Instruction for py-flow-001.", "Because of py-flow-001.", "Title of py-flow-001", "py-flow-001",
                         "ruff S110", "https://docs.astral.sh/ruff/rules/try-except-pass/"):
            self.assertIn(expected, text)
        description = text.split("\n")[2]
        self.assertIn("Title of py-flow-001", description)
        self.assertLessEqual(len(description), 1024)

    def test_the_ledger_records_the_demotion_without_counting_a_decision(self):
        self.stale()
        before = self.ledger_rule("py-flow-001")
        self.assertEqual(self.move("py-flow-001", "--write", "--date", "2026-11-20", "--note", "too noisy").returncode, 0)
        after = self.ledger_rule("py-flow-001")
        self.assertEqual(after["status"], "demoted")
        self.assertEqual(after["decision"]["date"], "2026-11-20")
        self.assertIn(str(DEFAULT_SKILL), after["decision"]["note"])
        self.assertIn("too noisy", after["decision"]["note"])
        self.assertIn("block line removed", after["decision"]["note"])
        self.assertEqual(after["history"][:-1], before["history"])
        self.assertEqual(after["history"][-1], {"date": "2026-11-20", "summary": "status skipped -> demoted"})
        self.assertEqual(after["counts"], before["counts"])
        done = self.cli("ledger.py", "--file", str(self.root / ledger.DEFAULT_FILE), "validate")
        self.assertEqual(done.returncode, 0, done.stderr)

    def test_what_is_tool_checked_does_not_change(self):
        self.stale()
        enforced_before = self.ledger_rule("py-err-001")
        command = ledger.load_valid(self.root / ledger.DEFAULT_FILE)["export"]["check_command"]
        self.assertEqual(self.move("py-flow-001", "--write").returncode, 0)
        self.assertEqual(self.ledger_rule("py-err-001"), enforced_before)
        self.assertEqual(ledger.load_valid(self.root / ledger.DEFAULT_FILE)["export"]["check_command"], command)
        self.assertIn(f"run `{command}`".encode(), self.read("AGENTS.md"))
        self.assertIn(b"(py-flow-002)", self.read("AGENTS.md"))

    def test_the_next_export_does_not_put_a_demoted_rule_back(self):
        self.stale()
        self.assertEqual(self.move("py-flow-001", "--write").returncode, 0)
        dry = self.export()
        self.assertEqual(dry.returncode, 0, dry.stderr)
        self.assertNotIn(b"py-flow-001", dry.stdout)
        self.assertEqual(self.export("--write").returncode, 0)
        self.assertNotIn(b"(py-flow-001)", self.read("AGENTS.md"))

    def test_a_model_judged_rule_keeps_its_unchecked_label_in_the_skill(self):
        entry = rule_after("agent-test-001", EARLY_SKIPS, tier="advisory",
                           detection=judged().get("detection"), instruction=judged().get("instruction"))
        self.build([entry], export_args=("--include-model-judged", "agent-test-001"))
        self.assertIn(b"[unchecked", self.read("AGENTS.md"))
        self.assertEqual(self.move("agent-test-001", "--write").returncode, 0)
        self.assertIn("\nModel-judged: no tool verifies it.\n", self.skill_text())
        self.assertNotIn(b"agent-test-001", self.read("AGENTS.md"))
        self.assertEqual(self.ledger_rule("agent-test-001")["tier"], "advisory")

    def test_a_crlf_file_stays_crlf_outside_and_inside_the_block(self):
        self.stale(crlf=True)
        original = self.read("AGENTS.md")
        self.assertEqual(self.move("py-flow-001", "--write").returncode, 0)
        changed = self.read("AGENTS.md")
        self.assertEqual(outside_block(changed), outside_block(original))
        self.assertEqual(changed.count(b"\n"), changed.count(b"\r\n"))
        self.assertEqual(block_lines(changed), [line for line in block_lines(original) if line != LINE + b"\r"])

    def test_text_that_looks_like_a_marker_in_the_rule_cannot_break_the_skill_file(self):
        hostile = f"Keep markers out: {RULE_END.format(id='py-flow-001')} and --> too."
        self.build([rule_after("py-flow-001", EARLY_SKIPS, rationale=hostile)])
        original = self.read("AGENTS.md")
        self.assertEqual(self.move("py-flow-001", "--write").returncode, 0)
        done = self.promote("py-flow-001", "--write")
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(self.read("AGENTS.md"), original)
        self.assertFalse((self.root / DEFAULT_SKILL).exists())

    def test_an_alternative_skills_folder_is_used_and_the_undo_names_it(self):
        self.stale()
        done = self.move("py-flow-001", "--write", "--skills-dir", ".agents/skills")
        self.assertEqual(done.returncode, 0, done.stderr)
        where = Path(".agents/skills/demoted-rules/SKILL.md")
        self.assertIn("Instruction for py-flow-001.", self.skill_text(where))
        self.assertFalse((self.root / DEFAULT_SKILL).exists())
        self.assertIn(".agents/skills", " ".join(self.undo_command(done)))
        self.assertEqual(self.promote("py-flow-001", "--write").returncode, 0, "the ledger remembers where it went")
        self.assertFalse((self.root / where).exists())


class LineAlreadyOutOfTheBlock(DemoteCase):
    """The realistic order: the export that followed the skips already dropped the rule's line, and the demotion is still offered."""

    def setUp(self):
        super().setUp()
        self.lived([rule_after("py-flow-002", [("2026-11-01", "accepted")])], EARLY_SKIPS)
        self.assertNotIn(b"py-flow-001", self.read("AGENTS.md"))

    def test_the_move_writes_the_skill_and_the_ledger_and_leaves_agents_md_alone(self):
        original = self.read("AGENTS.md")
        done = self.move("py-flow-001", "--write", "--date", "2026-11-20", "--note", "too noisy")
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(self.read("AGENTS.md"), original)
        self.assertIn("Instruction for py-flow-001.", self.skill_text())
        self.assertIn("already out of the managed block", self.skill_text())
        after = self.ledger_rule("py-flow-001")
        self.assertEqual(after["status"], "demoted")
        self.assertIn("no block line", after["decision"]["note"])
        self.assertNotIn("block line removed", after["decision"]["note"])
        self.assertIn("too noisy", after["decision"]["note"])
        self.assertEqual(after["history"][-1], {"date": "2026-11-20", "summary": "status skipped -> demoted"})
        self.assertIn("promote", self.undo_command(done))

    def test_without_write_it_shows_the_skill_file_and_writes_nothing(self):
        before = self.tree()
        done = self.move("py-flow-001")
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertIn("+Rule: Instruction for py-flow-001.", done.stdout.decode())
        self.assertNotIn("+++ b/AGENTS.md", done.stdout.decode())
        self.assert_nothing_changed(before)

    def test_the_printed_undo_restores_every_byte_and_the_ledger(self):
        original, ledger_before = self.read("AGENTS.md"), self.ledger_rule("py-flow-001")
        moved = self.move("py-flow-001", "--write")
        self.assertEqual(moved.returncode, 0, moved.stderr)
        import subprocess
        done = subprocess.run(self.undo_command(moved), capture_output=True)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(self.read("AGENTS.md"), original, "no line is added to a block that never carried it when it was demoted")
        self.assertFalse((self.root / DEFAULT_SKILL).exists())
        self.assertFalse((self.root / DEFAULT_SKILL).parent.exists())
        after = self.ledger_rule("py-flow-001")
        self.assertEqual(after["status"], "accepted")
        self.assertEqual(after["counts"]["accepted"], ledger_before["counts"]["accepted"] + 1)
        self.assertEqual(after["history"][-1]["summary"], "status demoted -> accepted")

    def test_the_move_and_the_undo_need_no_agents_md_at_all(self):
        (self.root / "AGENTS.md").unlink()
        moved = self.move("py-flow-001", "--write")
        self.assertEqual(moved.returncode, 0, moved.stderr)
        self.assertFalse((self.root / "AGENTS.md").exists())
        self.assertEqual(self.promote("py-flow-001", "--write").returncode, 0)
        self.assertFalse((self.root / "AGENTS.md").exists())
        self.assertEqual(self.ledger_rule("py-flow-001")["status"], "accepted")

    def test_a_block_that_is_not_there_or_a_read_only_file_is_no_obstacle(self):
        agents = self.root / "AGENTS.md"
        agents.write_bytes(b"# Notes only\n")
        agents.chmod(0o444)
        self.addCleanup(agents.chmod, 0o644)
        self.assertEqual(self.move("py-flow-001", "--write").returncode, 0)
        self.assertEqual(agents.read_bytes(), b"# Notes only\n")
        self.assertEqual(self.promote("py-flow-001", "--write").returncode, 0)
        self.assertEqual(agents.read_bytes(), b"# Notes only\n")

    def test_the_undo_does_not_need_the_block_either(self):
        self.assertEqual(self.move("py-flow-001", "--write").returncode, 0)
        agents = self.root / "AGENTS.md"
        agents.write_bytes(agents.read_bytes().replace(BEGIN, b"").replace(END, b""))
        changed = agents.read_bytes()
        done = self.promote("py-flow-001", "--write")
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(agents.read_bytes(), changed)


class Undo(Setup):
    def undo_restores_the_original_bytes(self, **options):
        self.stale(**options)
        original, ledger_before = self.read("AGENTS.md"), self.ledger_rule("py-flow-001")
        moved = self.move("py-flow-001", "--write")
        self.assertEqual(moved.returncode, 0, moved.stderr)
        self.assertNotEqual(self.read("AGENTS.md"), original)
        done = self.cli_command(self.undo_command(moved))
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(self.read("AGENTS.md"), original)
        self.assertFalse((self.root / DEFAULT_SKILL).exists(), "the skill file this move created is removed")
        self.assertFalse((self.root / DEFAULT_SKILL).parent.exists(), "and so is its folder")
        after = self.ledger_rule("py-flow-001")
        self.assertEqual(after["status"], "accepted")
        self.assertEqual(after["counts"]["accepted"], ledger_before["counts"]["accepted"] + 1)
        self.assertEqual(after["history"][-1]["summary"], "status demoted -> accepted")
        return original

    def cli_command(self, argv):
        import subprocess
        return subprocess.run(argv, capture_output=True)

    # The command is run exactly as the move printed it.
    def test_the_printed_command_restores_agents_md_to_the_original_bytes(self):
        self.undo_restores_the_original_bytes()

    def test_and_it_does_so_for_a_crlf_file(self):
        self.undo_restores_the_original_bytes(crlf=True)

    def test_and_for_a_file_with_nothing_before_the_block_and_no_final_newline_after_it(self):
        self.undo_restores_the_original_bytes(before=b"", after=b"")

    def test_after_the_undo_the_next_export_has_nothing_to_change(self):
        original = self.undo_restores_the_original_bytes()
        dry = self.export()
        self.assertNotIn(b"a/AGENTS.md", dry.stdout)
        self.assertEqual(self.read("AGENTS.md"), original)

    def test_the_undo_shows_its_change_first_and_writes_only_with_write(self):
        self.stale()
        moved = self.move("py-flow-001", "--write")
        command = [word for word in self.undo_command(moved) if word != "--write"]
        before = self.tree()
        done = self.cli_command(command)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertIn(b"dry run", done.stdout + done.stderr)
        self.assert_nothing_changed(before)

    def test_content_the_user_added_to_the_skill_file_survives_a_later_move_and_undo(self):
        self.build([rule_after("py-flow-001", EARLY_SKIPS), rule_after("py-flow-003", EARLY_SKIPS)])
        self.assertEqual(self.move("py-flow-001", "--write").returncode, 0)
        path = self.root / DEFAULT_SKILL
        path.write_bytes(path.read_bytes() + b"\nMy own note, kept.\n")
        first = path.read_bytes()
        moved = self.move("py-flow-003", "--write")
        self.assertEqual(moved.returncode, 0, moved.stderr)
        text = self.skill_text()
        self.assertLess(text.index("py-flow-001"), text.index("My own note, kept."))
        self.assertLess(text.index("My own note, kept."), text.index("Instruction for py-flow-003."))
        self.assertEqual(self.cli_command(self.undo_command(moved)).returncode, 0)
        self.assertEqual(path.read_bytes(), first, "the file is what it was before the second move, byte for byte")

    def test_a_crlf_skill_file_stays_crlf(self):
        self.build([rule_after("py-flow-001", EARLY_SKIPS), rule_after("py-flow-003", EARLY_SKIPS)])
        self.assertEqual(self.move("py-flow-001", "--write").returncode, 0)
        path = self.root / DEFAULT_SKILL
        path.write_bytes(path.read_bytes().replace(b"\n", b"\r\n"))
        crlf = path.read_bytes()
        moved = self.move("py-flow-003", "--write")
        self.assertEqual(moved.returncode, 0, moved.stderr)
        self.assertEqual(path.read_bytes().count(b"\n"), path.read_bytes().count(b"\r\n"))
        self.assertEqual(self.cli_command(self.undo_command(moved)).returncode, 0)
        self.assertEqual(path.read_bytes(), crlf)

    def test_what_the_undo_puts_back_is_the_line_the_move_took_out_wherever_it_was(self):
        self.stale()
        original = self.read("AGENTS.md")
        moved = self.move("py-flow-001", "--write")
        self.assertEqual(moved.returncode, 0, moved.stderr)
        self.assertEqual(outside_block(self.read("AGENTS.md")), outside_block(original))
        self.assertEqual(self.cli_command(self.undo_command(moved)).returncode, 0)
        self.assertEqual(block_lines(self.read("AGENTS.md")), block_lines(original))
        self.assertEqual(outside_block(self.read("AGENTS.md")), outside_block(original))

    def test_promoting_a_rule_that_was_never_demoted_is_refused(self):
        self.stale()
        before = self.tree()
        done = self.promote("py-flow-002", "--write")
        self.assertEqual(done.returncode, 1)
        self.assertIn("not demoted", done.stderr.decode())
        self.assert_nothing_changed(before)


if __name__ == "__main__":
    unittest.main()
