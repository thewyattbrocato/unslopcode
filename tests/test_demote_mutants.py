"""Weaken demote.py on purpose, one place at a time, and show a named test notices each time.

Each mutant is a one-place edit of the script in a throwaway copy of the whole project; the one test named for it runs
against the copy, and the mutant is killed when that test fails. A control run of every named test with no edit must pass,
so a kill is never the harness breaking. The text to replace must occur exactly once.

Every test here is agent-written.
"""
# Assisted-by: Claude Code (agent worker), approved by the project owner
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from helpers import ROOT, SKILL
import mutantgate

DEMOTE = "scripts/demote.py"
TRIGGER = "test_demote_trigger.TheTriggerBoundary."
MOVE = "test_demote_move.Move."
UNDO = "test_demote_move.Undo."
ABSENT = "test_demote_move.LineAlreadyOutOfTheBlock."
REALISTIC = "test_demote_trigger.TheRealisticOrder."
HOSTILE = "test_demote_hostile."
LEDGER_TEST = MOVE + "test_the_ledger_records_the_demotion_without_counting_a_decision"
UNTOUCHED = MOVE + "test_write_removes_exactly_that_one_line_from_the_block_and_nothing_else_in_the_file"
# (file, what the weakening is, text in it, its replacement, the test that must notice)
MUTANTS = [
    # the trigger
    (DEMOTE, "two skips are enough", "Trigger(min_decisions=3, min_sessions=2)", "Trigger(min_decisions=2, min_sessions=2)",
     TRIGGER + "test_two_skips_over_two_days_are_not_enough"),
    (DEMOTE, "four skips are needed", "Trigger(min_decisions=3, min_sessions=2)", "Trigger(min_decisions=4, min_sessions=2)",
     TRIGGER + "test_three_skips_over_two_days_are_offered_with_their_evidence"),
    (DEMOTE, "one day is enough", "Trigger(min_decisions=3, min_sessions=2)", "Trigger(min_decisions=3, min_sessions=1)",
     TRIGGER + "test_three_skips_on_one_day_are_one_session"),
    (DEMOTE, "three days are needed", "Trigger(min_decisions=3, min_sessions=2)", "Trigger(min_decisions=3, min_sessions=3)",
     TRIGGER + "test_three_skips_over_two_days_are_offered_with_their_evidence"),
    (DEMOTE, "a deferred decision counts as a skip", 'if target == "skipped":', 'if target in ("skipped", "deferred"):',
     TRIGGER + "test_deferred_decisions_are_not_counted"),
    (DEMOTE, "the day of a deferral is a session", "sorted({date for date, _ in decisions})", 'sorted({e["date"] for e in rule.get("history") or []})',
     TRIGGER + "test_the_day_of_a_deferral_is_not_a_session"),
    (DEMOTE, "an accept after the first skip is ignored", "                accepted_since = True\n", "                pass\n",
     TRIGGER + "test_an_accept_after_the_first_skip_ends_the_offer"),
    (DEMOTE, "an accept before the first skip ends the offer", "            if decisions:\n                accepted_since = True", "            if True:\n                accepted_since = True",
     TRIGGER + "test_an_accept_before_the_first_skip_does_not"),
    (DEMOTE, "a rule that was never accepted is offered", "    if not found.accepted_before:\n", "    if False:\n",
     TRIGGER + "test_a_rule_that_was_never_accepted_is_not_offered"),
    (DEMOTE, "a rule that is accepted now is offered when its history does not show it", 'if rule["status"] not in ("skipped", "deferred"):',
     "if False:", TRIGGER + "test_an_accepted_status_the_history_does_not_show_still_blocks_the_offer"),
    (DEMOTE, "a retired rule is offered and moved", '("skipped", "deferred"):', '("skipped", "deferred", "retired"):',
     REALISTIC + "test_a_rule_the_user_has_since_retired_is_not_offered_and_cannot_be_moved"),
    (DEMOTE, "a reason added to a skip is a second decision", "        if source == target:\n            continue\n", "",
     TRIGGER + "test_adding_a_reason_to_a_skip_is_not_a_second_decision"),
    (DEMOTE, "the offer needs the rule's line in the block again", "    found = find_candidates(data, packs.required)\n",
     '    found = [c for c in find_candidates(data, packs.required) if len(rule_lines(block_of(decode(read_agents(root).original, AGENTS))[2], c["id"])) == 1]\n',
     REALISTIC + "test_a_rule_the_export_already_dropped_is_offered_with_its_evidence"),
    (DEMOTE, "the offer needs a readable AGENTS.md again", "    found = find_candidates(data, packs.required)\n", "    read_agents(root)\n    found = find_candidates(data, packs.required)\n",
     TRIGGER + "test_the_offer_does_not_need_a_readable_agents_md"),
    (DEMOTE, "the offer does not say the default is provisional", "(a provisional owner-delegated default that the owner may change)",
     "(a default)", "test_demote_trigger.WhatTheOfferShows.test_the_text_offer_shows_counts_dates_and_the_provisional_default_plainly"),
    # the move
    (DEMOTE, "the trigger is not required to move", "    if why:\n", "    if False:\n", HOSTILE + "TheRule.test_a_rule_that_does_not_meet_the_trigger"),
    (DEMOTE, "an enforced rule can be moved", 'if rule["tier"] == "enforced":\n        raise', 'if False:\n        raise',
     HOSTILE + "TheRule.test_an_enforced_rule_has_no_line_of_its_own"),
    (DEMOTE, "the line is left in the block", 'block[2][:index] + block[2][index + 1:]', "block[2]", UNTOUCHED),
    (DEMOTE, "the next line is removed instead", 'block[2][:index] + block[2][index + 1:]', "block[2][:index + 1] + block[2][index + 2:]", UNTOUCHED),
    (DEMOTE, "text after the block is touched", "block[2][index + 1:]) + text[block[1]:]", "block[2][index + 1:]) + text[block[1]:].replace('\\n\\n', '\\n')", UNTOUCHED),
    (DEMOTE, "text before the block is touched", "new_text = text[:block[0]] + \"\\n\".join(block[2][:index]", "new_text = text[:block[0]].rstrip() + '\\n' + \"\\n\".join(block[2][:index]", UNTOUCHED),
    (DEMOTE, "the ledger record is skipped", 'updated = ledger.record(data, args.id, "demoted", day,', 'updated = ledger.record(data, args.id, "skipped", day,', LEDGER_TEST),
    (DEMOTE, "the ledger is not written", "ledger_write = Write(source, ledger_bytes, ledger.dumps(updated).encode(\"utf-8\"))\n    summary = (f\"{args.id}: \" + (\"line removed",
     "ledger_write = Write(source, ledger_bytes, ledger_bytes)\n    summary = (f\"{args.id}: \" + (\"line removed", LEDGER_TEST),
    (DEMOTE, "the description is not rebuilt", "    return with_description(text, titles_in(text))", "    return text",
     MOVE + "test_the_rule_is_written_into_a_skill_file_with_its_text_source_and_rationale"),
    (DEMOTE, "a model-judged rule loses its label", 'if detection["method"] == "llm-review"', "if False",
     MOVE + "test_a_model_judged_rule_keeps_its_unchecked_label_in_the_skill"),
    (DEMOTE, "text that looks like a marker is kept as it is", '    return text.replace("<!--", "<! --").replace("-->", "-- >")', "    return text",
     MOVE + "test_text_that_looks_like_a_marker_in_the_rule_cannot_break_the_skill_file"),
    # the undo
    (DEMOTE, "the line goes back one place late", "segments.insert(max(1, min(index, len(segments) - 1)), line)",
     "segments.insert(max(1, min(index + 1, len(segments) - 1)), line)", UNDO + "test_the_printed_command_restores_agents_md_to_the_original_bytes"),
    (DEMOTE, "the line loses its carriage return", '{"index": index, "line": segment}', '{"index": index, "line": segment.rstrip("\\r")}',
     UNDO + "test_and_it_does_so_for_a_crlf_file"),
    (DEMOTE, "the section stays in the skill file", "new_skill = remove_section(text, span, target)", "new_skill = text",
     UNDO + "test_the_printed_command_restores_agents_md_to_the_original_bytes"),
    (DEMOTE, "an empty skill file is kept", "return None if rest == skeleton([], newline_of(text)) else rest", "return rest",
     UNDO + "test_the_printed_command_restores_agents_md_to_the_original_bytes"),
    (DEMOTE, "the skill folder is left behind", "step.path.parent.rmdir()  #", "pass  #",
     UNDO + "test_the_printed_command_restores_agents_md_to_the_original_bytes"),
    (DEMOTE, "the undo does not record the rule as accepted", 'updated = ledger.record(data, args.id, "accepted", dated(args), args.note)',
     "updated = data", UNDO + "test_the_printed_command_restores_agents_md_to_the_original_bytes"),
    (DEMOTE, "the undo forgets where the rule went", "if noted and args.skills_dir == DEFAULT_SKILLS_DIR and", "if False and",
     MOVE + "test_an_alternative_skills_folder_is_used_and_the_undo_names_it"),
    (DEMOTE, "the undo prints no command", '        print(f"undo: {undo}")', "        pass",
     UNDO + "test_the_printed_command_restores_agents_md_to_the_original_bytes"),
    (DEMOTE, "the move forgets whether a block line was removed", '{"index": index, "line": segment}', '{"index": None, "line": None}',
     UNDO + "test_the_printed_command_restores_agents_md_to_the_original_bytes"),
    (DEMOTE, "the undo adds a line to a block that never carried it", "    if line is not None:\n        agents = read_agents(root)",
     "    if True:\n        agents = read_agents(root)", ABSENT + "test_the_printed_undo_restores_every_byte_and_the_ledger"),
    (DEMOTE, "the undo reads the semicolon after the path as part of it", 'r"moved to ([^\\s;]+)"', 'r"moved to (\\S+)"',
     MOVE + "test_an_alternative_skills_folder_is_used_and_the_undo_names_it"),
    # the hostile cases
    (DEMOTE, "a symlink is read as a file", "    if path.is_symlink():\n        raise DemoteError(f\"{label}: is a symlink; refusing to read or write through it\")",
     "    if False:\n        raise DemoteError(f\"{label}: is a symlink; refusing to read or write through it\")",
     HOSTILE + "TheFilesystem.test_agents_md_is_a_symlink_and_the_file_it_points_to_is_not_touched"),
    (DEMOTE, "a symlinked skills folder is followed", "        if walked.is_symlink():", "        if False:",
     HOSTILE + "TheFilesystem.test_the_skills_folder_is_a_symlink_out_of_the_repository"),
    (DEMOTE, "a folder that climbs out is accepted", 'for part in parts)):', "for part in parts if part == '.git')):",
     HOSTILE + "TheFilesystem.test_a_skills_folder_that_climbs_out_or_is_absolute_or_inside_git"),
    (DEMOTE, "a read-only AGENTS.md is written over", "    if index is not None:\n        require_writable(agents.path, AGENTS)\n    skill_bytes = read_file(target", "    skill_bytes = read_file(target",
     HOSTILE + "TheFilesystem.test_a_read_only_agents_md"),
    (DEMOTE, "a skill file this project did not write is added to", "    if found is None or SKILL_MARKER not in text:", "    if False:",
     HOSTILE + "TheFilesystem.test_a_skill_file_that_is_not_ours"),
    (DEMOTE, "a file that is not UTF-8 is read leniently", 'return data.decode("utf-8")', 'return data.decode("utf-8", "replace")',
     HOSTILE + "TheBlock.test_a_file_that_is_not_utf8"),
    (DEMOTE, "a change made while it ran is not noticed", "if step.path.is_symlink() or (step.path.read_bytes() if step.path.is_file() else None) != step.original:",
     "if False:", HOSTILE + "TheWrites.test_an_edit_to_agents_md_between_the_read_and_the_write_is_not_overwritten"),
    (DEMOTE, "an earlier write is not put back", "        for step in reversed(done):", "        for step in []:",
     HOSTILE + "TheWrites.test_a_ledger_that_cannot_be_written_undoes_the_two_writes_before_it"),
    (DEMOTE, "a line with a longer id is taken for the rule's", 'segment.rstrip("\\r").endswith(f" ({rule_id})")', 'segment.rstrip("\\r").endswith(f"({rule_id})")',
     HOSTILE + "TheBlock.test_a_line_that_only_ends_in_a_longer_id_is_not_the_rules_line"),
    (DEMOTE, "two lines for the rule are not refused", "    if len(lines) > 1:", "    if False:", HOSTILE + "TheBlock.test_the_line_of_the_rule_is_there_twice"),
    (DEMOTE, "a promote over a line already in the block is allowed", "        if rule_lines(segments, args.id):\n            raise DemoteError(f\"{args.id}: its line is already",
     "        if False:\n            raise DemoteError(f\"{args.id}: its line is already", HOSTILE + "ThePromoteRefusals.test_the_line_is_already_back_in_the_block"),
    (DEMOTE, "a rule that is not demoted can be promoted", 'if rule["status"] != "demoted":', "if False:",
     UNDO + "test_promoting_a_rule_that_was_never_demoted_is_refused"),
]


def run_test(project: Path, test: str) -> subprocess.CompletedProcess:
    return subprocess.run([sys.executable, "-B", "-m", "unittest", test], cwd=project / "tests", capture_output=True, text=True)


class DemoteMutants(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.scratch = tempfile.TemporaryDirectory()
        cls.project = Path(cls.scratch.name) / "project"
        shutil.copytree(ROOT, cls.project, ignore=shutil.ignore_patterns(".git", "__pycache__"))

    @classmethod
    def tearDownClass(cls):
        cls.scratch.cleanup()

    @mutantgate.full_only
    def test_with_no_edit_every_named_test_passes_through_the_copy(self):
        for test in sorted({mutant[4] for mutant in MUTANTS}):
            with self.subTest(test):
                done = run_test(self.project, test)
                self.assertEqual(done.returncode, 0, done.stderr)

    @mutantgate.full_only
    def test_every_mutant_is_killed_by_its_named_test(self):
        for script, what, old, new, test in MUTANTS:
            with self.subTest(what):
                path = self.project / SKILL.name / script
                original = path.read_text(encoding="utf-8")
                self.assertEqual(original.count(old), 1, "the mutant must change exactly one place")
                path.write_text(original.replace(old, new), encoding="utf-8")
                try:
                    done = run_test(self.project, test)
                finally:
                    path.write_text(original, encoding="utf-8")
                name = test.rsplit(".", 1)[1]
                self.assertNotEqual(done.returncode, 0, "survived")
                self.assertRegex(done.stderr, rf"(FAIL|ERROR): {name} ", "killed by something other than its named test")

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_control_one_mutant_is_killed_by_its_named_test_and_the_test_passes_without_the_edit(self):
        script, _, old, new, test = MUTANTS[0]
        mutantgate.control(self, self.project / SKILL.name / script, old, new, lambda: run_test(self.project, test).returncode == 0)


if __name__ == "__main__":
    unittest.main()
