"""Weaken the sharded runner on purpose, one place at a time, and show a named test notices each time.

Each mutant is a one-place edit of tests/run_suite.py or tests/suite_shards.py in a throwaway copy of the whole project; the one
test named for it runs against the copy, and the mutant is killed when that test fails. A control run of every named test with
no edit must pass, so a kill is never the harness breaking. The text to replace must occur exactly once.

Every test here is agent-written.
"""
# Assisted-by: Claude Code (agent worker), approved by the project owner
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from helpers import ROOT
import mutantgate

SHARDS = "tests/suite_shards.py"
SUITE = "tests/run_suite.py"
TOTALS = "test_run_suite_shards.Totals."
SCHEDULE = "test_run_suite_shards.Schedule."
ISOLATION = "test_run_suite_shards.Isolation."
CHILDREN = "test_run_suite_shards.Children."
INTERFACE = "test_run_suite_shards.Interface."
# (file, what the weakening is, text in it, its replacement, the test that must notice)
MUTANTS = [
    # the merge
    (SHARDS, "each child's count replaces the total", "    merged.ran += data[\"ran\"]\n", "    merged.ran = data[\"ran\"]\n",
     TOTALS + "test_one_and_three_shards_give_the_totals_of_plain_discovery_and_the_same_exit_code"),
    (SHARDS, "the total is not compared with discovery", "if any(miscounted(outcome, counts[module]) for module, outcome in outcomes.items()):", "if False:",
     CHILDREN + "test_a_total_that_differs_from_the_discovery_count_is_exit_two_with_a_plain_message"),
    (SHARDS, "a total that is too big passes", "ran != expected and", "ran < expected and",
     CHILDREN + "test_a_total_that_is_too_big_is_refused_as_well"),
    (SHARDS, "a total that is too small passes", "ran != expected and", "ran > expected and",
     CHILDREN + "test_a_total_that_differs_from_the_discovery_count_is_exit_two_with_a_plain_message"),
    (SHARDS, "the skips are not merged", "    merged.skipped += [(description, reason) for description, reason in data[\"skipped\"]]\n", "",
     TOTALS + "test_a_passing_directory_gives_the_same_ok_line_and_the_same_incomplete_line"),
    (SHARDS, "the failures are not merged", "    merged.failures += [[description, text, outcome[\"module\"]] for description, text in data[\"failures\"]]\n", "",
     TOTALS + "test_every_failing_test_is_printed_with_its_traceback_and_its_output"),
    (SHARDS, "the errors are not merged", "    merged.errors += [[description, text, outcome[\"module\"]] for description, text in data[\"errors\"]]\n", "",
     TOTALS + "test_one_and_three_shards_give_the_totals_of_plain_discovery_and_the_same_exit_code"),
    (SHARDS, "a child that sent no report breaks the run", "        except (OSError, ValueError):\n            title", "        except ValueError:\n            title",
     CHILDREN + "test_a_child_that_exits_with_status_zero_but_sent_no_report_is_still_a_failure"),
    (SHARDS, "a class that skips in setUpClass is refused as a wrong total", " and not (ran < expected and outcome[\"report\"][\"setup\"])", "",
     CHILDREN + "test_a_class_that_skips_in_setup_class_passes_with_the_totals_and_exit_code_of_the_serial_run"),
    (SHARDS, "any error anywhere switches the count check off", "for module, outcome in outcomes.items()):", "for module, outcome in outcomes.items()) and not merged.errors:",
     CHILDREN + "test_a_module_that_loses_tests_is_refused_next_to_an_unrelated_failing_module"),
    (SHARDS, "a failing subtest is filed under the unittest module", "merged.failures += [[description, text, outcome[\"module\"]]",
     "merged.failures += [[description, text, \"unittest.case\"]",
     INTERFACE + "test_a_failing_subtest_and_a_failing_setup_class_get_the_serial_command_of_their_own_module"),
    (SHARDS, "the rerun command names the wrong file", "name = module.rsplit(\".\", 1)[-1] + \".py\"", "name = module + \"_x.py\"",
     INTERFACE + "test_each_failing_module_gets_the_exact_serial_command_and_it_reproduces_the_failure"),
    # the schedule
    (SHARDS, "the lightest module starts first", "key=lambda name: (-weight[name], name)", "key=lambda name: (weight[name], name)",
     SCHEDULE + "test_the_heaviest_modules_start_first"),
    (SHARDS, "the cost file is ignored", "costs.get(name, count * SECONDS_PER_TEST)", "count * SECONDS_PER_TEST",
     SCHEDULE + "test_a_cost_file_next_to_the_tests_overrides_the_test_count"),
    (SHARDS, "an unreadable cost file stops the run", "except (OSError, ValueError, TypeError, AttributeError):", "except OSError:",
     SCHEDULE + "test_a_cost_file_that_cannot_be_read_is_ignored"),
    (SHARDS, "one child too many runs at once", "while queue and len(running) < workers:", "while queue and len(running) <= workers:",
     SCHEDULE + "test_at_most_n_modules_run_at_once_and_n_really_do_run_at_once"),
    (SHARDS, "one child fewer runs at once", "workers = min(shards, len(queue))", "workers = min(shards, len(queue)) - 1",
     SCHEDULE + "test_at_most_n_modules_run_at_once_and_n_really_do_run_at_once"),
    (SHARDS, "the time limit is never reached", "late = alive and time.time() - job.began > limit", "late = False",
     SCHEDULE + "test_a_module_that_runs_past_the_time_limit_is_ended_and_is_a_failure"),
    (SHARDS, "a module is queued twice", "return sorted(counts, key=", "return 2 * sorted(counts, key=",
     SCHEDULE + "test_more_shards_than_modules_still_runs_each_module_once_and_totals_right"),
    # the children
    (SHARDS, "a child keeps the parent's temporary folder", "env.update(TMPDIR=str(self.tmp), PYTHONDONTWRITEBYTECODE=\"1\")",
     "env.update(PYTHONDONTWRITEBYTECODE=\"1\")",
     ISOLATION + "test_a_module_that_writes_a_fixed_name_passes_because_each_child_has_its_own_temporary_folder"),
    (SHARDS, "a child may write bytecode", "TMPDIR=str(self.tmp), PYTHONDONTWRITEBYTECODE=\"1\")", "TMPDIR=str(self.tmp))",
     ISOLATION + "test_a_module_that_writes_a_fixed_name_passes_because_each_child_has_its_own_temporary_folder"),
    (SHARDS, "the variable that asked for shards reaches the tests", "env = {key: value for key, value in os.environ.items() if key != ENV_VAR}",
     "env = dict(os.environ)", SCHEDULE + "test_the_variable_that_asked_for_shards_is_not_passed_to_the_tests"),
    (SHARDS, "the temporary folders are left behind", "        shutil.rmtree(outer, ignore_errors=True)\n", "",
     ISOLATION + "test_the_temporary_folders_are_removed_afterwards_and_the_working_directory_is_kept"),
    # the options
    (SUITE, "a shard count of zero is accepted", "or int(given) < 1:", "or int(given) < 0:",
     INTERFACE + "test_a_shard_count_that_is_not_a_whole_number_of_one_or_more_is_an_error"),
    (SUITE, "the environment wins over the flag", "            where = \"--shards\"\n            break", "            where = \"--shards\"\n            given = os.environ.get(SHARDS_ENV) or given\n            break",
     INTERFACE + "test_the_environment_turns_sharding_on_and_the_flag_wins_over_it"),
    (SUITE, "two shards are run in process", "if shards > 1:", "if shards > 2:",
     INTERFACE + "test_the_environment_turns_sharding_on_and_the_flag_wins_over_it"),
]


def run_test(project: Path, test: str) -> subprocess.CompletedProcess:
    return subprocess.run([sys.executable, "-B", "-m", "unittest", test], cwd=project / "tests", capture_output=True, text=True)


class RunSuiteShardsMutants(unittest.TestCase):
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
                self.assertEqual(done.returncode, 0, done.stderr[-1500:])

    @mutantgate.full_only
    def test_every_mutant_is_killed_by_its_named_test(self):
        for file, what, old, new, test in MUTANTS:
            with self.subTest(what), mutantgate.planted(self.project / file, old, new):
                self.assertNotEqual(run_test(self.project, test).returncode, 0, f"survived: {what}")

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_control_one_mutant_is_killed_by_its_named_test_and_the_test_passes_without_the_edit(self):
        file, _, old, new, test = next(mutant for mutant in MUTANTS if mutant[1] == "the lightest module starts first")
        mutantgate.control(self, self.project / file, old, new, lambda: run_test(self.project, test).returncode == 0)


if __name__ == "__main__":
    unittest.main()
