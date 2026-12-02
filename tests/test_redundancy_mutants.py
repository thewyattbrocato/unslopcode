"""Weaken the redundancy screen on purpose and show the named test notices.

Each mutant is a one-place edit of a script in a throwaway copy of the whole project. Its named test is run on the
copy, alone, and must fail there, and the failing test must be that one: a mutant killed by some other test, or by the
harness breaking, does not count. A control run with no edit must pass first.

Not listed, because the edit changes nothing a command can see: dropping the `rule["detection"]["method"] == "ruff"`
guard of ledger_checks (the screen's own tool dispatch reports a rule another tool backs as not covered, so the same
rule is left out whichever guard says so).
"""
# Assisted-by: Claude Code (agent worker), approved by the project owner
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import mutantgate
import toolskip
from helpers import ROOT, SKILL

REDUNDANCY = "scripts/redundancy.py"
AUTOMATION = "scripts/_automation.py"
RUFFCONF = "scripts/_ruffconf.py"
EXPORT = "scripts/export.py"
MAIN = "test_redundancy.SelectedAndRun."
OTHER = "test_redundancy.OtherTools."
REPORT = "test_redundancy.TheReport."
CATALOG = "test_redundancy_catalog.EveryCatalogRule."
NAMED = "test_redundancy_named.Named."
UNKNOWN = "test_redundancy_unknown.Unknown."
EXPORTED = "test_redundancy_export.ExportNotes."
WORKFLOWS = "test_redundancy_automation.Workflows."
FILES = "test_redundancy_automation.OtherFiles."
ALTERED = "test_redundancy_automation.CommandsThatDoNotCheckTheRepository."
UNREADABLE = "test_redundancy_automation.Unreadable."
CONTINUED = ALTERED + "test_a_continued_command_is_judged_whole_so_an_option_on_the_next_line_counts"
PRE_COMMIT_ARGS = ALTERED + "test_a_pre_commit_hook_given_other_rules_or_no_failure_is_altered_not_a_run"
HEADLINE = MAIN + "test_a_rule_the_pyproject_selects_and_a_workflow_runs_is_enforced_and_run"
CONFIG_ONLY = MAIN + "test_the_same_configuration_with_no_automation_file_is_enforced_by_config_only"
NOT_NAMED = MAIN + "test_a_configuration_that_does_not_name_the_rule_does_not_select_it"
SOURCE_IGNORE = CATALOG + "test_a_per_file_ignore_that_covers_source_files_is_never_called_enforced"
FAILED_RUFF = UNKNOWN + "test_a_ruff_that_fails_with_no_report_is_unknown_and_never_enforced"
MISSING_RUFF = UNKNOWN + "test_ruff_absent_from_path_is_unknown_with_a_reason_and_never_enforced"
NOTE = EXPORTED + "test_a_rule_selected_by_the_configuration_and_run_by_ci_is_listed_with_a_note_and_still_exported"
COMMENTS = WORKFLOWS + "test_a_comment_and_an_echo_are_not_a_run"
# (script, what the weakening is, text in it, its replacement, the test that must fail)
MUTANTS = [
    # --- the four faults the task names
    (REDUNDANCY, "a per-file-ignored rule is treated as enforced", "    if blocking:\n", "    if False:\n", SOURCE_IGNORE),
    (REDUNDANCY, "the automation check is ignored", "    if scan.runs:\n", "    if False:\n", HEADLINE),
    (REDUNDANCY, "a ruff that fails is reported as enforced",
     "rules[check[\"id\"]] = unknown_rule(check, str(failure))",
     "rules[check[\"id\"]] = {**unknown_rule(check, str(failure)), \"outcome\": \"enforced-by-config\"}", FAILED_RUFF),
    (EXPORT, "the export note is dropped", "    if agents is not None:\n        redundancy_notes(root, data)\n", "", NOTE),
    # --- a missing or failing ruff is never the repository's answer
    (REDUNDANCY, "a ruff that fails is reported as not enforced",
     "rules[check[\"id\"]] = unknown_rule(check, str(failure))",
     "rules[check[\"id\"]] = {**unknown_rule(check, str(failure)), \"outcome\": \"not-enforced\"}", FAILED_RUFF),
    (REDUNDANCY, "a missing ruff is reported as not enforced",
     "rules[check[\"id\"]] = unknown_rule(check, str(failure))",
     "rules[check[\"id\"]] = {**unknown_rule(check, str(failure)), \"outcome\": \"not-enforced\"}", MISSING_RUFF),
    (RUFFCONF, "a ruff timeout is called a failure", "raise RuffFailure(\"timeout\", f\"ruff did not finish within {timeout}s\")",
     "raise RuffFailure(\"tool-failed\", f\"ruff did not finish within {timeout}s\")",
     UNKNOWN + "test_a_ruff_that_does_not_finish_is_unknown_with_a_timeout_reason"),
    (RUFFCONF, "an unreadable configuration is called a failure", "\"config-unreadable\" if CONFIG_PROBLEM.search(stderr) else \"tool-failed\"",
     "\"tool-failed\"", UNKNOWN + "test_a_corrupt_configuration_is_unknown_with_ruffs_own_message"),
    (RUFFCONF, "settings that cannot be read are taken as empty", "    if \"linter.rules.enabled = [\" not in text:\n        raise RuffFailure(",
     "    if False:\n        raise RuffFailure(",
     UNKNOWN + "test_a_ruff_that_prints_settings_nobody_can_read_is_unknown_not_enforced"),
    # --- what the repository's own configuration selects
    (REDUNDANCY, "ruff's default selection is counted as the repository's", "(line or not by_default)", "(True)", NOT_NAMED),
    (REDUNDANCY, "a rule with several codes is enforced when one is selected", "if not selected or not all(selected):",
     "if not selected or not any(selected):", CATALOG + "test_an_entry_with_several_codes_of_which_only_one_is_selected_is_not_called_enforced"),
    (RUFFCONF, "a configuration outside the repository counts", "real == base or real.startswith(base + os.sep)", "True",
     MAIN + "test_a_user_level_ruff_configuration_outside_the_repository_is_not_the_repositorys_own"),
    (REDUNDANCY, "a selector is matched only when it is the whole code", "return code in cache[selector]", "return selector == code",
     MAIN + "test_a_prefix_selector_is_attributed_to_its_own_line"),
    (RUFFCONF, "the extended configuration file is not read", "EXTEND_DEPTH = 5", "EXTEND_DEPTH = 1",
     MAIN + "test_a_ruff_toml_and_an_extended_file_are_read_where_the_selection_is"),
    (RUFFCONF, "the line of a selector is off by one", "for number, raw in enumerate(text.splitlines(), 1):", "for number, raw in enumerate(text.splitlines(), 0):", HEADLINE),
    (REDUNDANCY, "a ruff configuration in a subfolder is not noticed", "                if nested:\n", "                if False:\n",
     MAIN + "test_a_ruff_configuration_in_a_subfolder_is_not_resolved_and_is_not_guessed"),
    # --- the line a selector is reported at
    (REDUNDANCY, "a selector is matched by plain prefix, not by ruff's own expansion", "_ruffconf.find_selector(root, chain, code, covered)",
     "_ruffconf.find_selector(root, chain, code)", MAIN + "test_an_unrelated_prefix_selector_does_not_make_a_default_rule_selected_by_the_configuration"),
    (RUFFCONF, "the first covering selector is reported, not the exact or longest one", "min(found, key=lambda entry: entry[:4])", "found[0]",
     MAIN + "test_the_exact_code_is_reported_over_a_prefix_that_also_covers_it"),
    # --- per-file ignores
    (REDUNDANCY, "an ignore of source files is read as an ignore of tests",
     "classes = inventory.classify_path(detect.placeholder_path(ignore.pattern))", "classes = \"test\"", SOURCE_IGNORE),
    (REDUNDANCY, "an ignore of test files blocks the rule", "classes = inventory.classify_path(detect.placeholder_path(ignore.pattern))",
     "classes = None", CATALOG + "test_extend_select_with_a_per_file_ignore_for_tests_is_enforced_for_source_and_the_ignore_is_listed"),
    (REDUNDANCY, "a negated ignore is read like a plain one", "not ignore.negated and classes in SOURCE_FREE", "classes in SOURCE_FREE",
     CATALOG + "test_a_per_file_ignore_of_a_negated_pattern_is_not_read_as_a_tests_only_ignore"),
    # --- outcomes, status and the lines
    (REDUNDANCY, "a rule another tool backs is reported as not enforced", "empty_rule(check, \"not-covered\", NOT_COVERED)",
     "empty_rule(check, \"not-enforced\", NOT_COVERED)", OTHER + "test_a_rule_an_ast_grep_check_backs_is_not_covered_and_nothing_else_is_said"),
    (REDUNDANCY, "findings exit as clean", "STATUS_EXIT = {\"clean\": 0, \"findings\": 1, \"inconclusive\": 2}",
     "STATUS_EXIT = {\"clean\": 0, \"findings\": 0, \"inconclusive\": 2}", HEADLINE),
    (REDUNDANCY, "an inconclusive run exits as findings", "STATUS_EXIT = {\"clean\": 0, \"findings\": 1, \"inconclusive\": 2}",
     "STATUS_EXIT = {\"clean\": 0, \"findings\": 1, \"inconclusive\": 1}", MISSING_RUFF),
    (REDUNDANCY, "an unknown rule leaves the run clean", "status = \"inconclusive\" if counts[\"unknown\"] else",
     "status = \"inconclusive\" if False else", MISSING_RUFF),
    (REDUNDANCY, "unreadable automation is not unknown", "    elif scan.unreadable or scan.altered:\n", "    elif scan.altered:\n",
     UNKNOWN + "test_a_workflow_that_cannot_be_read_leaves_the_automation_unknown"),
    (REDUNDANCY, "a configuration with no automation gets no card line", "    if rule[\"outcome\"] == \"enforced-by-config\":\n        return (f\"Redundancy:",
     "    if False:\n        return (f\"Redundancy:", CONFIG_ONLY),
    (REDUNDANCY, "the card line claims an effect", "; an instruction line may add text without adding enforcement.\"",
     "; an instruction line makes the agent worse.\"", REPORT + "test_the_card_wording_claims_no_harm_and_no_measured_effect"),
    (REDUNDANCY, "the report lists the rules in another order", "ordered = [rules[check[\"id\"]] for check in checks]",
     "ordered = [rules[key] for key in sorted(rules, reverse=True)]", REPORT + "test_the_report_has_a_stable_shape_and_counts_each_outcome"),
    # --- the automation is named, not shown to enforce
    (REDUNDANCY, "the card line says the automation runs the check", "and your automation names a ruff check (", "and your automation runs ruff check (", HEADLINE),
    (REDUNDANCY, "the card line says the automation runs the check, for each unread modifier", "and your automation names a ruff check (",
     "and your automation runs ruff check (", NAMED + "test_each_unread_modifier_still_gives_the_stable_outcome_and_the_word_names"),
    (REDUNDANCY, "the export note says the automation runs the check", "and your automation names a ruff check (", "and your automation runs ruff check (", NOTE),
    (REDUNDANCY, "the limit sentence is dropped from the note", "named by the repository's automation. {LIMIT}\")", "named by the repository's automation.\")",
     NAMED + "test_a_plain_named_check_carries_the_same_limit_sentence"),
    (REDUNDANCY, "the limit sentence is said twice", "named by the repository's automation. {LIMIT}\")", "named by the repository's automation. {LIMIT} {LIMIT}\")",
     NAMED + "test_a_plain_named_check_carries_the_same_limit_sentence"),
    (REDUNDANCY, "the limit sentence claims CI enforcement", "not 'enforced in CI'.\")", "and 'enforced in CI'.\")",
     NAMED + "test_a_plain_named_check_carries_the_same_limit_sentence"),
    (REDUNDANCY, "the configuration-only line says the automation runs the check", "file that names a ruff check\"", "file that runs ruff check\"",
     NAMED + "test_the_configuration_only_line_says_names_too"),
    # --- the export note
    (REDUNDANCY, "the note is printed for a rule the automation does not run",
     "        if rule[\"outcome\"] == \"enforced-and-run\":\n            lines.append(",
     "        if rule[\"outcome\"] in ENFORCED:\n            lines.append(",
     EXPORTED + "test_the_same_setup_without_an_automation_file_gets_no_note"),
    (REDUNDANCY, "the note claims an effect", "its exported line may add text without adding \"\n                         \"enforcement.",
     "its exported line makes the agent worse. \"\n                         \"", EXPORTED + "test_the_note_wording_claims_no_harm_and_no_measured_effect"),
    (REDUNDANCY, "a ruff that is missing is not said", "        lines.append(f\"note: redundancy screen did not run: {reason['message']}\")",
     "        pass", EXPORTED + "test_when_ruff_is_missing_the_export_goes_on_and_says_the_screen_did_not_run"),
    (EXPORT, "a rule that is not exported is screened", "rule[\"tier\"] in (\"enforced\", \"instructed\")]", "True]",
     EXPORTED + "test_a_rule_that_is_not_exported_gets_no_note"),
    # --- which automation runs ruff
    (AUTOMATION, "a command that overrides the configuration is a run", "if changes_check(command) or \"-\" in marks or separator in CONTINUES or command.endswith(\"\\\\\"):",
     "if False:", ALTERED + "test_a_check_that_is_given_other_rules_or_other_configuration_is_altered_not_a_run"),
    (AUTOMATION, "a swallowed failure is a run", " or separator in CONTINUES", "", ALTERED + "test_a_check_whose_failure_is_swallowed_is_altered"),
    (AUTOMATION, "a command continued on a line that cannot be read is a run", " or command.endswith(\"\\\\\")", "",
     ALTERED + "test_a_continuation_that_cannot_be_read_is_never_a_run"),
    (AUTOMATION, "a continued command is judged line by line", "joined[-1][2] + 1 == number", "False",
     ALTERED + "test_a_continued_plain_command_is_one_run"),
    (AUTOMATION, "an option outside the short list leaves a check a run", "not HARMLESS_OPTION.match(word)", "False",
     ALTERED + "test_any_option_outside_the_short_list_of_harmless_ones_makes_a_check_altered"),
    (AUTOMATION, "a harmless option makes a check altered", "|exit-non-zero-on-fix)", ")",
     ALTERED + "test_the_harmless_options_leave_a_check_a_run"),
    (AUTOMATION, "the stdin dash makes a check altered", "word.startswith(\"-\") and len(word) > 1 and", "word.startswith(\"-\") and",
     ALTERED + "test_the_harmless_options_leave_a_check_a_run"),
    (AUTOMATION, "a nox session is judged by the options in quotes only", "\" \".join(re.findall(r\"\"\"[\"']([^\"']*)[\"']\"\"\", text))",
     "\"ruff check\"", ALTERED + "test_a_nox_session_is_judged_by_every_option_it_passes"),
    (AUTOMATION, "a hook named ruff with its own entry is a ruff check run", "        if hook and any(ENTRY.match(line) for line in block):\n            continue\n",
     "", ALTERED + "test_a_hook_named_ruff_that_has_its_own_entry_is_judged_by_that_entry_alone"),
    (AUTOMATION, "a check whose error a leading dash ignores is a run", " or \"-\" in marks", "",
     ALTERED + "test_a_check_whose_error_is_ignored_by_a_leading_dash_is_altered"),
    (AUTOMATION, "a mark in front of a recipe hides the command", "MARKS = re.compile(r\"^[@+\\s-]*\")", "MARKS = re.compile(r\"^[\\s-]*\")",
     ALTERED + "test_the_other_leading_marks_of_a_make_recipe_do_not_change_a_run"),
    (AUTOMATION, "a check followed by a semicolon or a pipe is a run", "CONTINUES = (\"||\", \";\", \"|\")", "CONTINUES = (\"||\",)",
     ALTERED + "test_a_check_followed_by_another_command_after_a_semicolon_or_a_pipe_is_altered"),
    (AUTOMATION, "a list item is joined to the one before it", " \\\n                and not (LIST_ITEM.match(lines[number - 1]) or RUN_KEY.match(lines[number - 1])):",
     ":", ALTERED + "test_a_gitlab_command_with_a_trailing_backslash_is_not_joined_to_the_next_list_item"),
    (AUTOMATION, "a pre-commit hook is judged without its args", "f\"{command} {hook_args(block)}\".strip()", "command", PRE_COMMIT_ARGS),
    (AUTOMATION, "a pre-commit hook takes the args of the hooks after it", "block_after(lines, start, indent_of(lines[start]))",
     "block_after(lines, start, -1)", ALTERED + "test_the_args_of_another_hook_do_not_change_a_plain_one"),
    (AUTOMATION, "the args of a local hook are looked for on the entry line only", "        start -= 1\n", "        break\n",
     ALTERED + "test_a_local_pre_commit_hook_takes_its_args_into_account"),
    (AUTOMATION, "args written as a list are not read", "                items.append(item.group(1))\n", "                pass\n", PRE_COMMIT_ARGS),
    (AUTOMATION, "a step named ruff check is a run", "RUN_KEY = re.compile(r\"^(\\s*)(?:-\\s+)?run:", "RUN_KEY = re.compile(r\"^(\\s*)(?:-\\s+)?(?:run|name):",
     WORKFLOWS + "test_a_step_that_only_names_ruff_check_is_not_a_run"),
    (AUTOMATION, "a comment is a run", " or words[0].startswith(\"#\")", "", COMMENTS),
    (AUTOMATION, "an echo is a run", "NOT_A_RUN = (\"echo\", \"printf\")", "NOT_A_RUN = ()", COMMENTS),
    (AUTOMATION, "ruff format is a check", "(?:^|[\\s/])ruff\\s+check(?![\\w-])", "(?:^|[\\s/])ruff\\s+(?:check|format)(?![\\w-])",
     WORKFLOWS + "test_ruff_format_is_not_ruff_check"),
    (AUTOMATION, "the formatter hook is a check", "(ruff|ruff-check)", "(ruff|ruff-check|ruff-format)",
     FILES + "test_a_pre_commit_hook_for_check_is_a_run_and_the_formatter_hook_is_not"),
    (AUTOMATION, "a Makefile variable is a recipe", "for number, text in enumerate(lines) if text.startswith(\"\\t\")]",
     "for number, text in enumerate(lines)]", FILES + "test_a_makefile_recipe_is_a_run_and_a_variable_or_an_echo_is_not"),
    (AUTOMATION, "the ruff action with format arguments is a check", "else \"ruff action\"))", "else \"ruff check\"))",
     WORKFLOWS + "test_the_ruff_action_runs_check_by_default_and_not_when_given_format"),
    (AUTOMATION, "an unreadable file is not recorded", "            unreadable.append(path)\n", "            pass\n",
     UNREADABLE + "test_a_symlinked_workflow_is_unreadable_not_clean"),
    (AUTOMATION, "a block scalar command is reported one line early", "        found.append((number + 1, text))\n", "        found.append((number, text))\n",
     WORKFLOWS + "test_a_block_scalar_run_reports_the_line_of_the_command_inside_it"),
]


def run_test(project: Path, test: str) -> subprocess.CompletedProcess:
    return subprocess.run([sys.executable, "-B", "-m", "unittest", test], cwd=project / "tests", capture_output=True, text=True)


@toolskip.skip_unless_on_path("ruff")
class RedundancyMutants(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.scratch = tempfile.TemporaryDirectory()
        cls.project = Path(cls.scratch.name) / "project"
        shutil.copytree(ROOT, cls.project, ignore=shutil.ignore_patterns(".git", "__pycache__"))

    @classmethod
    def tearDownClass(cls):
        cls.scratch.cleanup()

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    @mutantgate.full_only
    def test_with_no_edit_every_named_test_passes_through_the_copy(self):
        for test in sorted({mutant[4] for mutant in MUTANTS}):
            with self.subTest(test):
                done = run_test(self.project, test)
                self.assertEqual(done.returncode, 0, done.stderr)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    @mutantgate.full_only
    def test_every_mutant_is_killed_by_its_named_test(self):
        for script, what, old, new, test in MUTANTS:
            with self.subTest(f"{script}: {what}"):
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
        script, _, old, new, test = MUTANTS[1]
        mutantgate.control(self, self.project / SKILL.name / script, old, new, lambda: run_test(self.project, test).returncode == 0)


if __name__ == "__main__":
    unittest.main()
