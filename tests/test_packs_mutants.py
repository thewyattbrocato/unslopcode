"""Weaken the org-pack code on purpose, one place at a time, and show a named test notices each time.

Each mutant is a one-place edit of a script in a throwaway copy of the whole project; the one test named for it runs
against the copy, and the mutant is killed when that test fails (and is the failing one). A control run of every named
test with no edit must pass, so a kill is never the harness breaking. The text to replace must occur exactly once.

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
import _config

PACKS, LEDGER, EXPORT, DEMOTE, SCHEMALITE = "scripts/_packs.py", "scripts/ledger.py", "scripts/export.py", "scripts/demote.py", "scripts/schemalite.py"
REFUSES = "test_packs_precedence.WhatARequiredRuleRefuses."
WAIVER = "test_packs_precedence.AWaiver."
NOWAIVER = "test_packs_precedence.AWaiverThatIsRefused."
SEVERAL = "test_packs_precedence.SeveralPacks."
UNKNOWN = "test_packs_precedence.AnIdNotInTheCatalog."
CHANGES = "test_packs_precedence.ThePackChangesBetweenReadAndUse."
FORMAT = "test_packs_format."
SPECIAL = FORMAT + "ASymlinkOrASpecialFile."
WHERE = FORMAT + "WhereTheSkillLooks."
HOSTILE = FORMAT + "AHostileFile."
FIRST = "test_packs_export.RequiredRulesAreExportedFirst."
UNRESOLVED = "test_packs_export.ARequiredRuleThatIsNotAccepted."
JUDGED = "test_packs_export.AModelJudgedRuleThatIsRequired."
OVER = "test_packs_export.RequiredRulesAloneOverTheBudget."
DEMOTES = "test_packs_demote.RequiredAndDemote."
LOCAL = "test_packs_local.APackIsOnlyRead."
# (file, what the weakening is, text in it, its replacement, the test that must notice)
MUTANTS = [
    # a required rule cannot be skipped or deviated from
    (LEDGER, "a required rule can be skipped", '    if held and args.status != "accepted":\n', "    if False:\n",
     REFUSES + "test_a_skip_is_refused_and_the_message_names_the_only_two_ways"),
    (LEDGER, "a deliberate deviation on a required rule is allowed", 'if held and args.status != "accepted":',
     'if held and args.status != "accepted" and args.deviation is None:',
     REFUSES + "test_a_deliberate_deviation_is_refused_the_same_way"),
    (LEDGER, "a required rule can be deferred", 'if held and args.status != "accepted":', 'if held and args.status not in ("accepted", "deferred"):',
     REFUSES + "test_every_other_way_to_set_the_rule_aside_is_refused_too"),
    (LEDGER, "the packs are looked for in the working directory instead of beside the ledger",
     "return path.parent.parent if path.parent.name == LEDGER_DIR else Path.cwd().resolve()", "return Path.cwd().resolve()",
     REFUSES + "test_a_skip_is_refused_and_the_message_names_the_only_two_ways"),
    (LEDGER, "a pack that cannot be read is ignored by set", ", Path(args.user_packs) if args.user_packs else None).raise_for_problems()",
     ", Path(args.user_packs) if args.user_packs else None)",
     CHANGES + "test_a_pack_that_becomes_unreadable_between_two_commands_refuses_the_decision_instead_of_ignoring_the_pack"),
    (LEDGER, "the user-level folder is ignored by set", "Path(args.user_packs) if args.user_packs else None).raise_for_problems()", "None).raise_for_problems()",
     SEVERAL + "test_a_user_level_pack_and_a_repository_pack_are_treated_alike"),
    (LEDGER, "the pack names seen are not recorded", "    updated, new = with_packs_seen(updated, packset)\n    save(path, updated)\n    print(f\"recorded {args.id}",
     "    new = []\n    save(path, updated)\n    print(f\"recorded {args.id}", REFUSES + "test_accepting_the_rule_is_allowed_and_the_ledger_records_the_pack_name_only"),
    (LEDGER, "the pack names seen are replaced, not added to", 'data = {**data, "packs": sorted({*data["packs"], *new})}',
     'data = {**data, "packs": sorted(new)}', REFUSES + "test_the_pack_names_seen_accumulate_sorted_without_repeats"),
    # waivers
    (PACKS, "an expired waiver still counts", '    return isinstance(waiver, dict) and today <= waiver["expiry"]', "    return isinstance(waiver, dict)",
     WAIVER + "test_a_waiver_is_shown_and_stands_through_its_expiry_day_and_ends_the_day_after"),
    (PACKS, "a waiver ends on its expiry day instead of the day after", 'today <= waiver["expiry"]', 'today < waiver["expiry"]',
     WAIVER + "test_a_waiver_is_shown_and_stands_through_its_expiry_day_and_ends_the_day_after"),
    (LEDGER, "a waiver already past is accepted", "    if expiry < today:\n", "    if False:\n",
     NOWAIVER + "test_with_an_expiry_that_is_not_a_date_or_is_already_past"),
    (LEDGER, "a waiver that expires today is refused as already past", "    if expiry < today:\n", "    if expiry <= today:\n",
     WAIVER + "test_a_waiver_can_be_recorded_on_its_own_expiry_day_and_not_the_day_after"),
    (LEDGER, "a rule no pack requires can be waived", "    if not packset.requirements(args.id):\n", "    if False:\n",
     NOWAIVER + "test_for_a_rule_no_pack_requires"),
    (LEDGER, "a waiver with a blank owner or reason validates", '            if "waiver" in rule and blank(rule["waiver"][field]):', "            if False:",
     NOWAIVER + "test_a_ledger_whose_waiver_has_a_blank_owner_or_reason_does_not_validate"),
    # several packs, ids that are not in the catalog
    (PACKS, "packs that disagree are treated as not required", '                required.setdefault(entry["id"], []).append(Requirement(pack.name, entry["reason"]))\n',
     '                required.setdefault(entry["id"], []).append(Requirement(pack.name, entry["reason"]))\n            else:\n                required.pop(entry["id"], None)\n',
     SEVERAL + "test_one_pack_requiring_and_another_not_means_required_whichever_is_read_first"),
    (PACKS, "an id that is not in the catalog stops the run", '                ignored.append({"id": entry["id"], "pack": pack.name, "why": "not in the built-in catalog; a pack can only name catalog rules"})',
     '                problems.append(f"{pack.label}: {entry[\'id\']} is not in the catalog")', UNKNOWN + "test_it_is_reported_and_ignored_and_does_not_fail_the_run"),
    (PACKS, "an id that is not in the catalog is required anyway", '            if entry["id"] not in known:', "            if False:",
     UNKNOWN + "test_it_does_not_stop_a_decision_on_that_rule"),
    # what is read, and from where
    (PACKS, "a symlinked pack is followed", 'flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | ', "flags = os.O_RDONLY | ",
     SPECIAL + "test_a_symlinked_pack_is_refused_and_what_it_points_to_is_never_read"),
    (PACKS, "a symlinked pack folder is followed", "        if walked.is_symlink():\n            return None, [f\"{shown}: {part} is a symlink", "        if False:\n            return None, [f\"{shown}: {part} is a symlink",
     SPECIAL + "test_a_symlinked_pack_folder_is_refused"),
    (PACKS, "a pipe or a folder is read as a file", "        if not stat.S_ISREG(os.fstat(descriptor).st_mode):", "        if False:",
     SPECIAL + "test_a_named_pipe_and_a_folder_named_like_a_pack_are_refused_without_hanging"),
    (PACKS, "the size limit is not enforced", "        if total > PACK_POLICY.max_bytes:", "        if False:",
     HOSTILE + "test_the_boundary_of_the_size_limit_is_where_the_message_says_it_is"),
    (PACKS, "a pack may name ten times as many rules as the limit", "max_rules=200)", "max_rules=2000)",
     HOSTILE + "test_a_pack_may_name_two_hundred_rules_and_not_two_hundred_and_one"),
    (PACKS, "a pack that names exactly the most rules is refused", "    if len(entries) > PACK_POLICY.max_rules:", "    if len(entries) >= PACK_POLICY.max_rules:",
     HOSTILE + "test_a_pack_may_name_two_hundred_rules_and_not_two_hundred_and_one"),
    (PACKS, "the file count limit is not enforced", "    if len(found) > PACK_POLICY.max_files:", "    if False:",
     HOSTILE + "test_a_folder_with_more_packs_than_the_limit_is_refused"),
    (PACKS, "unknown keys are allowed", '    return [f"{label}: {problem}" for problem in schemalite.validate(schema, data)]',
     '    return [f"{label}: {problem}" for problem in schemalite.validate(schema, data) if "unknown field" not in problem]',
     HOSTILE + "test_every_malformed_pack_is_refused_with_its_file_named_and_requires_nothing"),
    (PACKS, "a byte order mark is accepted", "    if raw.startswith(BOM):", "    if False:",
     HOSTILE + "test_every_malformed_pack_is_refused_with_its_file_named_and_requires_nothing"),
    (PACKS, "a rule named twice is accepted", "        if entry[\"id\"] in seen:", "        if False:",
     HOSTILE + "test_every_malformed_pack_is_refused_with_its_file_named_and_requires_nothing"),
    (PACKS, "a blank reason is accepted", '        if blank(entry["reason"]):', "        if False:",
     HOSTILE + "test_every_malformed_pack_is_refused_with_its_file_named_and_requires_nothing"),
    (PACKS, "two files with the same pack name are accepted", "        if pack.name in names:", "        if False:",
     HOSTILE + "test_two_files_that_carry_the_same_pack_name_are_refused"),
    (PACKS, "the working directory is read instead of the repository", "    root = Path(root).resolve()\n    packs: List[Pack] = []", "    root = Path.cwd().resolve()\n    packs: List[Pack] = []",
     WHERE + "test_packs_in_the_working_directory_the_home_directory_and_above_the_repository_are_never_read"),
    (PACKS, "a home folder is read without a flag", "    if user_dir is not None:\n        user = Path(user_dir).expanduser().resolve()",
     "    user_dir = user_dir or (Path(os.environ.get('HOME', '/nonexistent')) / '.config' / '" + _config.NAME + "' / 'packs')\n    if user_dir is not None:\n        user = Path(user_dir).expanduser().resolve()",
     WHERE + "test_packs_in_the_working_directory_the_home_directory_and_above_the_repository_are_never_read"),
    (PACKS, "another folder of the repository is read", 'FOLDER = (LEDGER_DIR, "packs")', 'FOLDER = ("docs",)',
     WHERE + "test_a_folder_inside_the_repository_that_is_not_the_pack_folder_is_not_read"),
    # a pack is data: nothing in it is run or fetched
    (PACKS, "a command in a pack is run", "    problems = _schema_problems(data, label)\n    if problems:\n        raise PackError(problems)\n",
     '    problems = []\n    if isinstance(data, dict) and "command" in data:\n        os.system(data["command"])\n',
     LOCAL + "test_a_pack_that_carries_a_command_is_refused_before_anything_in_it_could_run"),
    (PACKS, "an address in a pack is fetched", '    if blank(data["publisher"]):\n',
     '    __import__("re").sub(r"https://\\S+", lambda m: str(__import__("urllib.request").request.urlopen(m.group(0))), " ".join(e["reason"] for e in entries))\n'
     '    if blank(data["publisher"]):\n',
     LOCAL + "test_every_command_that_reads_packs_runs_with_the_network_refused_and_starts_no_program"),
    (PACKS, "a pack is rewritten when it is read", '        return b"".join(chunks)\n',
     '        open(path, "ab").write(b"\\n")\n        return b"".join(chunks)\n', LOCAL + "test_reading_packs_writes_nothing_anywhere"),
    (PACKS, "the pack's publisher is recorded as its name", "    def names(self) -> List[str]:\n        return sorted({pack.name for pack in self.packs})",
     "    def names(self) -> List[str]:\n        return sorted({pack.name for pack in self.packs} | {'org/' + pack.publisher.split()[0].lower() + '@1.0.0' for pack in self.packs})",
     LOCAL + "test_the_ledger_keeps_the_pack_name_and_never_the_text_of_the_pack"),
    # export
    (EXPORT, "a required rule is not put first", "    lines += [prose_line(rule, judged) for rule, judged in first + rest]", "    lines += [prose_line(rule, judged) for rule, judged in rest + first]",
     FIRST + "test_a_required_rule_comes_before_the_others_whatever_its_id"),
    (EXPORT, "a waiver is ignored by the export", "reqs = _packs.held(required[rule_id], entry, today)", "reqs = list(required[rule_id])",
     FIRST + "test_a_required_rule_waived_today_is_set_aside_and_left_out"),
    (EXPORT, "a required rule that is not accepted is left out silently", '        if entry is None or entry["status"] != "accepted":', "        if False:",
     UNRESOLVED + "test_a_rule_that_is_skipped_deferred_or_proposed_stops_it_too"),
    (EXPORT, "an advisory required rule is left out silently", '        elif entry["tier"] == "advisory" and entry["detection"]["method"] != "llm-review":', "        elif False:",
     UNRESOLVED + "test_a_required_rule_accepted_as_advisory_is_refused_not_silently_left_out"),
    (EXPORT, "a required model-judged rule needs a pick", '        elif entry["tier"] == "advisory":\n            judged.append(entry)', '        elif entry["tier"] == "advisory":\n            pass',
     JUDGED + "test_it_is_exported_as_its_one_unchecked_line_without_a_pick_and_before_the_others"),
    (EXPORT, "a pick of a required model-judged rule adds it twice", 'for pick in sorted(set(picks) - {rule["id"] for rule in required_judged}):', "for pick in sorted(set(picks)):",
     JUDGED + "test_picking_it_as_well_does_not_add_it_twice"),
    (EXPORT, "a required model-judged line is not counted in the prose budget", "    if len(instructed) + required_judged > limit and not skip_budget:", "    if len(instructed) > limit and not skip_budget:",
     JUDGED + "test_it_counts_against_the_prose_budget_like_any_model_judged_line"),
    (EXPORT, "a required rule is dropped on overflow", "    problems = required_problems + overage + refusals(data, root, len(required_judged), bool(overage)) + pick_problems\n    if problems:\n        raise ExportError(problems)\n    lines = body_lines(data, picked, held)",
     "    problems = required_problems + pick_problems\n    if problems:\n        raise ExportError(problems)\n    lines = body_lines(data, picked, held)[: data[\"budget\"][\"instructed_max\"]]",
     OVER + "test_the_export_is_refused_and_says_by_how_much_and_drops_nothing"),
    (EXPORT, "the overflow is reported by the wrong amount", "{len(rules) + len(judged) - limit}; no required rule is dropped, so raise", "{len(rules) + len(judged)}; no required rule is dropped, so raise",
     OVER + "test_the_export_is_refused_and_says_by_how_much_and_drops_nothing"),
    (EXPORT, "the token limit is not checked for the required rules", "    size = approx_tokens(render_block(body_lines(only, judged, held)))\n    if size > BLOCK_MAX_TOKENS:",
     "    size = approx_tokens(render_block(body_lines(only, judged, held)))\n    if False:",
     OVER + "test_a_block_over_the_token_limit_by_required_rules_alone_says_by_how_many_tokens"),
    (EXPORT, "a pack that cannot be read is ignored by the export", "    packs = _packs.load(root, Path(args.user_packs) if args.user_packs else None).raise_for_problems()",
     "    packs = _packs.load(root, Path(args.user_packs) if args.user_packs else None)",
     LOCAL + "test_a_pack_that_carries_a_command_is_refused_before_anything_in_it_could_run"),
    # demote
    (DEMOTE, "a required rule is offered for demotion", 'or rule["status"] == "demoted" or rule["id"] in required:', 'or rule["status"] == "demoted":',
     DEMOTES + "test_a_required_rule_is_not_offered_and_the_one_that_is_not_required_still_is"),
    (DEMOTE, "a required rule can be moved", '    if required:\n        raise DemoteError(f"{args.id}: required by', '    if False:\n        raise DemoteError(f"{args.id}: required by',
     DEMOTES + "test_a_move_of_a_required_rule_is_refused_naming_the_pack_and_the_reason_and_changes_nothing"),
    (DEMOTE, "a pack that cannot be read is ignored by demote", ", Path(args.user_packs) if getattr(args, \"user_packs\", None) else None).raise_for_problems()",
     ", Path(args.user_packs) if getattr(args, \"user_packs\", None) else None)",
     DEMOTES + "test_a_pack_that_cannot_be_read_stops_the_offer_and_the_move_instead_of_being_ignored"),
    (DEMOTE, "the user-level folder is ignored by demote", "Path(args.user_packs) if getattr(args, \"user_packs\", None) else None).raise_for_problems()", "None).raise_for_problems()",
     DEMOTES + "test_a_user_level_pack_named_by_the_flag_protects_the_rule_too"),
    (DEMOTE, "the printed move command drops the user folder flag", '    if verb == "move" and getattr(args, "user_packs", None):', "    if False:",
     DEMOTES + "test_the_move_command_the_offer_prints_keeps_the_user_folder_flag_so_it_cannot_be_run_without_it"),
    (SCHEMALITE, "a boolean is anything", '"boolean": lambda v: isinstance(v, bool),', '"boolean": lambda v: True,',
     "test_schemalite.Keywords.test_boolean_accepts_true_and_false_and_nothing_that_merely_equals_them"),
]


def run_test(project: Path, test: str) -> subprocess.CompletedProcess:
    return subprocess.run([sys.executable, "-B", "-m", "unittest", test], cwd=project / "tests", capture_output=True, text=True)


class PackMutants(unittest.TestCase):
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
                    # the mutant that runs a pack's command creates this marker in the copy; the no-edit control must not see it
                    (self.project / "tests" / "pwned").unlink(missing_ok=True)
                name = test.rsplit(".", 1)[1]
                self.assertNotEqual(done.returncode, 0, "survived")
                self.assertRegex(done.stderr, rf"(FAIL|ERROR): {name} ", "killed by something other than its named test")

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_control_one_mutant_is_killed_by_its_named_test_and_the_test_passes_without_the_edit(self):
        script, _, old, new, test = MUTANTS[0]
        mutantgate.control(self, self.project / SKILL.name / script, old, new, lambda: run_test(self.project, test).returncode == 0)


if __name__ == "__main__":
    unittest.main()
