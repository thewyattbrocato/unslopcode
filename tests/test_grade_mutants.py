"""Weaken the grade, corroboration and migration code on purpose and show a named test notices each time.

Each mutant is a one-place edit of a script in a throwaway copy of the whole project; the one test named for it runs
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

GRADES = "scripts/_grades.py"
CONV = "scripts/conventions.py"
LEDGER = "scripts/ledger.py"
SCHEMA = "assets/rules.schema.json"
CONFIG = "scripts/_config.py"
SELFCHECK = "scripts/selfcheck.py"
CORR = "test_conventions_corroboration"
GATES = f"{CORR}.TheLevels.test_every_gate_is_exactly_at_its_threshold"
GRADE_TESTS = "test_ledger_grades"
MIG = "test_ledger_migrate4"
# (file, what the weakening is, text in it, its replacement, the test that must notice)
MUTANTS = [
    # the grade list drifts from the schema's
    (GRADES, "the grade list loses E4", 'CATALOG_GRADES = ("E1", "E2", "E3", "E4", "E5")', 'CATALOG_GRADES = ("E1", "E2", "E3", "E5")',
     f"{GRADE_TESTS}.TheSchemaAndTheGradeList.test_the_schema_grade_list_is_the_one_the_tools_use_in_the_same_order"),
    # a threshold weakened
    (GRADES, "two authors are no longer needed", "MIN_AUTHORS = 2", "MIN_AUTHORS = 1", f"{CORR}.TheLevels.test_one_author_is_none_two_are_not"),
    (GRADES, "an author counts with two sites", "MIN_AUTHOR_SITES = 3", "MIN_AUTHOR_SITES = 2", GATES),
    (GRADES, "four carrying commits are enough", "MIN_PRACTICE_COMMITS = 5", "MIN_PRACTICE_COMMITS = 4", GATES),
    (GRADES, "nine commits are a window", "MIN_WINDOW_COMMITS = 10", "MIN_WINDOW_COMMITS = 9", GATES),
    (GRADES, "a falling share is not told from a steady one", 'if trend["direction"] == "falling":', 'if trend["direction"] == "nothing":',
     f"{CORR}.TheLevels.test_none_when_the_share_is_falling"),
    # none or thin mislabelled, or presented as support
    (GRADES, "a split practice is labelled thin", 'return Corroboration("none", verdict_reason, verdict_reason)',
     'return Corroboration("thin", verdict_reason, verdict_reason)', f"{CORR}.TheLevels.test_none_for_a_split_practice"),
    (GRADES, "a practice with no history is labelled thin", 'return Corroboration("none", history_note,', 'return Corroboration("thin", history_note,',
     f"{CORR}.TheLevels.test_none_without_history"),
    (GRADES, "thin supports", 'return level == "strong"', 'return level != "none"', f"{CORR}.NoneAndThinAreNeverSupport.test_support_is_true_for_strong_and_only_for_strong"),
    (GRADES, "the thin card line stops denying support", '"thin": "Thin is not support."', '"thin": "Thin is support."',
     f"{CORR}.NoneAndThinAreNeverSupport.test_the_card_line_for_each_level_is_the_level_the_reason_and_what_it_does_not_show"),
    (GRADES, "an unmeasurable trend is strong", '"strong" if known else "thin"', '"strong"', f"{CORR}.TheLevels.test_thin_when_the_thresholds_hold_and_the_trend_is_not_measurable"),
    (CONV, "a practice with level none is proposed", 'result["proposed"] = found.level != "none"', 'result["proposed"] = True',
     f"{CORR}.TheLevels.test_a_practice_is_proposed_exactly_when_its_level_is_not_none"),
    (CONV, "the rule file drops the level", '"corroboration": result["corroboration"]["level"],', "",
     f"{CORR}.TheGradeAndTheRuleFile.test_a_rule_for_a_strong_or_thin_practice_carries_the_grade_and_the_level_and_validates"),
    (GRADES, "the repo-convention grade is E5 again", 'REPO_CONVENTION_GRADE = "RC"', 'REPO_CONVENTION_GRADE = "E5"',
     f"{CORR}.TheGradeAndTheRuleFile.test_the_output_names_the_repo_convention_grade_and_what_it_says"),
    # the old field name, the schema and the checks
    (SCHEMA, "the old field name is accepted next to the new one", '"corroboration": {"enum"', '"evidence": {"enum": ["strong", "thin", "likely"]}, "corroboration": {"enum"',
     f"{GRADE_TESTS}.TheCorroborationField.test_the_old_field_name_is_not_accepted_under_any_value"),
    (SCHEMA, "none is recorded", '"enum": ["strong", "thin"], "description": "only on an RC', '"enum": ["strong", "thin", "none"], "description": "only on an RC',
     f"{GRADE_TESTS}.TheCorroborationField.test_none_is_never_recorded"),
    (SCHEMA, "RC is not in the grade list", '"E4", "E5", "RC"]', '"E4", "E5"]', f"{GRADE_TESTS}.TheGradeTable.test_rc_is_accepted_on_a_rule_that_rests_only_on_the_repositorys_practice"),
    (LEDGER, "RC is accepted on a rule with an outside source", "if grade == REPO_CONVENTION_GRADE and not repo_only:", "if False and not repo_only:",
     f"{GRADE_TESTS}.TheGradeTable.test_rc_on_a_rule_with_an_outside_source_is_refused"),
    (LEDGER, "an E grade is accepted on a rule that rests only on the repository", "elif grade != REPO_CONVENTION_GRADE and repo_only:", "elif False:",
     f"{GRADE_TESTS}.TheGradeTable.test_a_rule_that_rests_only_on_the_repositorys_practice_is_refused_with_an_e_grade"),
    (LEDGER, "a rule that is not RC carries a corroboration", 'if "corroboration" in rule and grade != REPO_CONVENTION_GRADE:', "if False:",
     f"{GRADE_TESTS}.TheCorroborationField.test_a_rule_that_is_not_rc_does_not_carry_one"),
    (LEDGER, "a contested rule counts as resting on the repository", 'and "contested" not in rule', "",
     f"{GRADE_TESTS}.TheGradeTable.test_a_contested_rule_with_a_repo_convention_source_keeps_e5"),
    # the migration
    (LEDGER, "the migration is skipped", "3: _v3_to_v4, 4: _v4_to_v5}", "3: lambda data, notes: data, 4: _v4_to_v5}", f"{MIG}.Migrate4.test_migrating_the_golden_v3_ledger_gives_exactly_the_golden_v4_text"),
    (LEDGER, "the migration regrades a rule with a doc source too", "and all(isinstance(source, dict) and source.get(\"kind\") == \"repo-convention\" for source in sources))",
     "and any(isinstance(source, dict) and source.get(\"kind\") == \"repo-convention\" for source in sources))",
     f"{MIG}.OtherOldGrades.test_rules_that_are_not_only_a_repo_convention_keep_their_grade"),
    (LEDGER, "the migration regrades to the wrong grade", 'rule["evidence_grade"] = REPO_CONVENTION_GRADE', 'rule["evidence_grade"] = "E4"',
     f"{MIG}.Migrate4.test_unrelated_rules_and_every_other_field_are_untouched"),
    (LEDGER, "the migration invents a corroboration", 'rule["evidence_grade"] = REPO_CONVENTION_GRADE', 'rule["evidence_grade"] = REPO_CONVENTION_GRADE; rule["corroboration"] = "strong"',
     f"{MIG}.Migrate4.test_a_regraded_rule_does_not_gain_a_corroboration_it_never_recorded"),
    (LEDGER, "an older file whose rules are not a list is not refused", 'if not isinstance(data.get("rules"), list):', "if False:",
     f"{MIG}.HostileLedgers.test_an_older_file_whose_rules_are_not_a_list_ends_in_a_message_not_a_traceback"),
    (LEDGER, "migrate reads the file before it can name a read failure", "    data = load(path)  # names a file it cannot read, or that is not UTF-8, instead of failing on the next line\n    old_text = path.read_text(encoding=\"utf-8\").replace(\"\\r\\n\", \"\\n\")",
     "    old_text = path.read_text(encoding=\"utf-8\").replace(\"\\r\\n\", \"\\n\")\n    data = load(path)",
     f"{MIG}.HostileLedgers.test_a_ledger_that_is_not_utf8_is_refused_and_left_alone"),
    # the version
    (CONFIG, "the format is not bumped", 'rules@5"', 'rules@4"', "test_config.DerivedStrings.test_every_derived_string_is_built_from_the_constant"),
    (SELFCHECK, "a catalog entry may carry RC", "frozenset(_grades.CATALOG_GRADES)", "frozenset(_grades.GRADES)",
     "test_selfcheck.CatalogCompleteness.test_a_catalog_entry_cannot_carry_the_repo_convention_grade"),
]


def run_test(project: Path, test: str) -> bool:
    done = subprocess.run([sys.executable, "-B", "-m", "unittest", test], cwd=project / "tests", capture_output=True, text=True)
    return done.returncode == 0


class GradeMutants(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.scratch = tempfile.TemporaryDirectory()
        cls.project = Path(cls.scratch.name) / "project"
        shutil.copytree(ROOT, cls.project, ignore=shutil.ignore_patterns(".git", "__pycache__"))

    @classmethod
    def tearDownClass(cls):
        cls.scratch.cleanup()

    @mutantgate.full_only
    def test_with_no_edit_every_named_test_passes_in_the_copy(self):
        for test in sorted({mutant[4] for mutant in MUTANTS}):
            with self.subTest(test):
                self.assertTrue(run_test(self.project, test))

    @mutantgate.full_only
    def test_every_mutant_is_killed_by_its_named_test(self):
        for file, what, old, new, test in MUTANTS:
            with self.subTest(f"{file}: {what}"):
                path = self.project / SKILL.name / file
                original = path.read_text(encoding="utf-8")
                self.assertEqual(original.count(old), 1, "the mutant must change exactly one place")
                path.write_text(original.replace(old, new), encoding="utf-8")
                try:
                    self.assertFalse(run_test(self.project, test), "survived")
                finally:
                    path.write_text(original, encoding="utf-8")

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_control_one_mutant_is_killed_by_its_named_test_and_the_test_passes_without_the_edit(self):
        file, _, old, new, test = MUTANTS[0]
        mutantgate.control(self, self.project / SKILL.name / file, old, new, lambda: run_test(self.project, test))


if __name__ == "__main__":
    unittest.main()
