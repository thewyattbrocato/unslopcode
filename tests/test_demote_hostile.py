"""Hostile cases for `demote.py move` and `promote`: each refuses with a message and leaves the whole tree as it was.

The oracle is the whole tree, file by file and byte by byte, taken before the command and compared after it, and for a
symlink or a path out of the repository, the outside folder too.
"""
# Assisted-by: Claude Code (agent worker), approved by the project owner
import contextlib
import io
import os
import stat
import unittest
from unittest import mock

from demotecli import BEGIN, DEFAULT_SKILL, END, DemoteCase, EARLY_SKIPS, rule_after
import demote
import ledger
from samples import rule


class Hostile(DemoteCase):
    def setUp(self):
        super().setUp()
        self.rebuild()

    def rebuild(self):
        kept = rule(id="py-flow-002", tier="instructed", detection={"method": "script"}, instruction="Instruction for py-flow-002.")
        self.build([rule_after("py-flow-001", EARLY_SKIPS), kept, rule()])

    def refused(self, done, *words):
        self.assertEqual(done.returncode, 1, done.stdout.decode() + done.stderr.decode())
        message = done.stderr.decode()
        self.assertNotIn("Traceback", message)
        for word in words:
            self.assertIn(word, message)

    def refuses_and_changes_nothing(self, *words, rule_id="py-flow-001", args=("--write",)):
        before = self.tree()
        done = self.move(rule_id, *args)
        self.refused(done, *words)
        self.assert_nothing_changed(before)

    def agents(self, data: bytes):
        (self.root / "AGENTS.md").write_bytes(data)

    def moves_and_leaves_agents_md_as_it_is(self):
        """A rule whose line the block does not carry is still demoted (the evidence is the ledger's); AGENTS.md is not written."""
        original = self.read("AGENTS.md") if (self.root / "AGENTS.md").exists() else None
        done = self.move("py-flow-001", "--write")
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(self.read("AGENTS.md") if (self.root / "AGENTS.md").exists() else None, original)
        self.assertEqual(self.ledger_rule("py-flow-001")["status"], "demoted")
        self.assertIn("Instruction for py-flow-001.", self.skill_text())


class TheBlock(Hostile):
    def test_no_managed_block_means_no_line_to_remove(self):
        self.agents(b"# Notes only\n")
        self.moves_and_leaves_agents_md_as_it_is()

    def test_no_agents_md_means_no_line_to_remove(self):
        (self.root / "AGENTS.md").unlink()
        self.moves_and_leaves_agents_md_as_it_is()

    def test_two_begin_markers(self):
        data = self.read("AGENTS.md")
        self.agents(data.replace(END, BEGIN + b"\n" + END))
        self.refuses_and_changes_nothing("markers")

    def test_the_end_marker_before_the_begin_marker(self):
        data = self.read("AGENTS.md")
        begin, end = BEGIN, END
        self.agents(data.replace(begin, b"@@").replace(end, begin).replace(b"@@", end))
        self.refuses_and_changes_nothing("markers")

    def test_a_begin_marker_with_no_end(self):
        self.agents(self.read("AGENTS.md").replace(END, b""))
        self.refuses_and_changes_nothing("markers")

    def test_a_file_that_is_not_utf8(self):
        self.agents(self.read("AGENTS.md") + b"\xff\xfe caf\xe9\n")
        self.refuses_and_changes_nothing("UTF-8")

    def test_the_line_of_the_rule_is_not_in_the_block(self):
        self.agents(self.read("AGENTS.md").replace(b"- Instruction for py-flow-001. (py-flow-001)\n", b""))
        self.moves_and_leaves_agents_md_as_it_is()

    def test_the_line_of_the_rule_is_there_twice(self):
        line = b"- Instruction for py-flow-001. (py-flow-001)\n"
        self.agents(self.read("AGENTS.md").replace(line, line + line))
        self.refuses_and_changes_nothing("more than one")

    def test_a_line_that_only_ends_in_a_longer_id_is_not_the_rules_line(self):
        original = self.read("AGENTS.md")
        for name, variant in (("a longer id", b"(xpy-flow-001)"), ("no space before the id", b"X(py-flow-001)")):
            with self.subTest(name):
                self.rebuild()
                self.agents(original.replace(b" (py-flow-001)", b" " + variant if variant.startswith(b"(") else variant))
                kept = self.read("AGENTS.md")
                self.moves_and_leaves_agents_md_as_it_is()
                self.assertEqual(self.read("AGENTS.md"), kept, "the line that only looks like the rule's is not removed")
                self.assertEqual(self.promote("py-flow-001", "--write").returncode, 0)
                self.assertEqual(self.read("AGENTS.md"), kept)


class TheRule(Hostile):
    def test_an_id_the_ledger_does_not_hold(self):
        self.refuses_and_changes_nothing("not in the ledger", rule_id="py-flow-009")

    def test_a_rule_that_does_not_meet_the_trigger(self):
        self.refuses_and_changes_nothing("trigger", rule_id="py-flow-002")

    def test_an_enforced_rule_has_no_line_of_its_own(self):
        self.refuses_and_changes_nothing("check", rule_id="py-err-001")

    def test_a_rule_that_is_already_demoted(self):
        self.assertEqual(self.move("py-flow-001", "--write").returncode, 0)
        self.refuses_and_changes_nothing("already demoted")

    def test_a_ledger_that_is_not_valid(self):
        (self.root / ledger.DEFAULT_FILE).write_text("format: nope\n")
        self.refuses_and_changes_nothing("format")

    def test_a_missing_ledger(self):
        (self.root / ledger.DEFAULT_FILE).unlink()
        self.refuses_and_changes_nothing("no such file")


class TheFilesystem(Hostile):
    def test_a_read_only_agents_md(self):
        path = self.root / "AGENTS.md"
        path.chmod(0o444)
        self.addCleanup(path.chmod, 0o644)
        self.refuses_and_changes_nothing("read-only")

    def test_agents_md_is_a_symlink_and_the_file_it_points_to_is_not_touched(self):
        outside = self.scratch / "outside.md"
        outside.write_bytes(self.read("AGENTS.md"))
        (self.root / "AGENTS.md").unlink()
        os.symlink(outside, self.root / "AGENTS.md")
        before_outside = outside.read_bytes()
        self.refuses_and_changes_nothing("symlink")
        self.assertEqual(outside.read_bytes(), before_outside)

    def test_the_skills_folder_is_a_symlink_out_of_the_repository(self):
        elsewhere = self.scratch / "elsewhere"
        elsewhere.mkdir()
        (self.root / ".claude").mkdir()
        os.symlink(elsewhere, self.root / ".claude" / "skills")
        self.refuses_and_changes_nothing("symlink")
        self.assertEqual(list(elsewhere.rglob("*")), [])

    def test_the_skill_file_is_a_symlink_to_a_file_outside(self):
        outside = self.scratch / "outside-skill.md"
        outside.write_bytes(b"not ours\n")
        folder = self.root / DEFAULT_SKILL.parent
        folder.mkdir(parents=True)
        os.symlink(outside, self.root / DEFAULT_SKILL)
        self.refuses_and_changes_nothing("symlink")
        self.assertEqual(outside.read_bytes(), b"not ours\n")

    def test_a_skills_folder_that_climbs_out_or_is_absolute_or_inside_git(self):
        for folder in ("../escape", "/tmp/escape", ".git/skills", "a/../../b", ""):
            with self.subTest(folder):
                self.refuses_and_changes_nothing("--skills-dir", args=("--write", "--skills-dir", folder))
        self.assertFalse((self.scratch / "escape").exists())

    def test_a_skill_file_that_is_not_ours(self):
        folder = self.root / DEFAULT_SKILL.parent
        folder.mkdir(parents=True)
        (self.root / DEFAULT_SKILL).write_bytes(b"---\nname: demoted-rules\ndescription: mine\n---\nMy own rules.\n")
        self.refuses_and_changes_nothing("not created by")

    def test_a_skill_file_that_is_not_utf8(self):
        (self.root / DEFAULT_SKILL).parent.mkdir(parents=True)
        (self.root / DEFAULT_SKILL).write_bytes(b"\xff\xfe\n")
        self.refuses_and_changes_nothing("UTF-8")

    def test_a_skill_path_that_is_a_folder(self):
        (self.root / DEFAULT_SKILL).mkdir(parents=True)
        self.refuses_and_changes_nothing("not a regular file")


class TheWrites(Hostile):
    def test_a_ledger_that_cannot_be_written_undoes_the_two_writes_before_it(self):
        folder = self.root / ledger.DEFAULT_FILE.parent
        before = self.tree()
        folder.chmod(0o555)
        self.addCleanup(folder.chmod, 0o755)
        done = self.move("py-flow-001", "--write")
        folder.chmod(0o755)
        self.refused(done, "cannot write")
        self.assert_nothing_changed(before)

    def test_an_edit_to_agents_md_between_the_read_and_the_write_is_not_overwritten(self):
        edited = self.read("AGENTS.md") + b"\nAdded by someone else while we worked.\n"
        real = ledger.write_atomic
        calls = []

        def write_then_let_someone_edit(path, content):
            real(path, content)
            if not calls:  # the first write is the skill file; AGENTS.md is read before it and written after it
                (self.root / "AGENTS.md").write_bytes(edited)
            calls.append(path)

        before = self.tree()
        out, err = io.StringIO(), io.StringIO()
        with mock.patch.object(ledger, "write_atomic", write_then_let_someone_edit), \
                contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            status = demote.main(["move", "py-flow-001", "--repo", str(self.root), "--write"])
        self.assertEqual(status, 1, err.getvalue())
        self.assertIn("changed while", err.getvalue())
        self.assertEqual(self.read("AGENTS.md"), edited, "the other writer's bytes are kept")
        after = self.tree()
        self.assertEqual({k: v for k, v in after.items() if k != "AGENTS.md"}, {k: v for k, v in before.items() if k != "AGENTS.md"})

    def test_a_marker_damaged_between_the_read_and_the_write_is_not_written_over(self):
        real = ledger.write_atomic
        calls = []

        def write_then_damage(path, content):
            real(path, content)
            if not calls:
                (self.root / "AGENTS.md").write_bytes(self.read("AGENTS.md").replace(END, b""))
            calls.append(path)

        out, err = io.StringIO(), io.StringIO()
        with mock.patch.object(ledger, "write_atomic", write_then_damage), contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            status = demote.main(["move", "py-flow-001", "--repo", str(self.root), "--write"])
        self.assertEqual(status, 1, err.getvalue())
        self.assertNotIn(END, self.read("AGENTS.md"))
        self.assertFalse((self.root / DEFAULT_SKILL).exists(), "the skill file written first is taken back")

    def test_the_write_keeps_the_mode_of_agents_md(self):
        path = self.root / "AGENTS.md"
        path.chmod(0o640)
        self.assertEqual(self.move("py-flow-001", "--write").returncode, 0)
        self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o640)


class ThePromoteRefusals(Hostile):
    def moved(self):
        self.assertEqual(self.move("py-flow-001", "--write").returncode, 0)

    def test_the_section_is_gone_from_the_skill_file(self):
        self.moved()
        (self.root / DEFAULT_SKILL).write_text("---\nname: demoted-rules\ndescription: x\n---\n")
        before = self.tree()
        self.refused(self.promote("py-flow-001", "--write"), "no section")
        self.assert_nothing_changed(before)

    def test_the_skill_file_is_gone(self):
        self.moved()
        (self.root / DEFAULT_SKILL).unlink()
        before = self.tree()
        self.refused(self.promote("py-flow-001", "--write"), "no section")
        self.assert_nothing_changed(before)

    def test_the_block_is_gone(self):
        self.moved()
        (self.root / "AGENTS.md").write_bytes(b"# nothing\n")
        before = self.tree()
        self.refused(self.promote("py-flow-001", "--write"), "no managed block")
        self.assert_nothing_changed(before)

    def test_the_line_is_already_back_in_the_block(self):
        self.moved()
        data = self.read("AGENTS.md")
        (self.root / "AGENTS.md").write_bytes(data.replace(b"- Instruction for py-flow-002. (py-flow-002)\n",
                                                           b"- Instruction for py-flow-002. (py-flow-002)\n- Mine. (py-flow-001)\n"))
        before = self.tree()
        self.refused(self.promote("py-flow-001", "--write"), "already in the managed block")
        self.assert_nothing_changed(before)

    def test_a_read_only_agents_md(self):
        self.moved()
        path = self.root / "AGENTS.md"
        path.chmod(0o444)
        self.addCleanup(path.chmod, 0o644)
        before = self.tree()
        self.refused(self.promote("py-flow-001", "--write"), "read-only")
        self.assert_nothing_changed(before)


if __name__ == "__main__":
    unittest.main()
