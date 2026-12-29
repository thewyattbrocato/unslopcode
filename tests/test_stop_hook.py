"""scripts/stop_hook_check.py holds an agent's stop while the fast checks fail, and never for more than three stops in a row.

Each test builds a throwaway git repository that holds a copy of the script and a small Makefile whose three fast targets
pass, fail or hang depending on which files the test plants. The script is then run as a command, the way the two hook
configurations run it, and its exit status, its output and the count it keeps are read. The shipped configurations
(.agents/hooks.json, .claude/settings.json) are run from a copy too, and the commands in .no-mistakes.yaml are compared
with what `make check` runs by asking make itself. A configuration file this tree does not hold yet, or holds empty, is
skipped: its test starts to run when the file lands.
"""
import json
import os
import shlex
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

import miniworkflow
from helpers import ROOT

SCRIPT = ROOT / "scripts" / "stop_hook_check.py"
EN_DASH, EM_DASH = "\u2013", "\u2014"
MAKEFILE = (
    ".PHONY: validate selfcheck site-check\n"
    "validate:\n"
    "\t@if [ -e fail-validate ]; then echo 'validate: planted failure'; exit 1; fi\n"
    "selfcheck:\n"
    "\t@if [ -e slow ]; then sleep 60; fi\n"
    "site-check:\n"
    "\t@echo site ok\n"
)


@unittest.skipUnless(shutil.which("git") and shutil.which("make"), "needs git and make")
class HookCase(unittest.TestCase):
    def shipped(self, relative):
        """The parsed JSON of a hook file of this repository; the test skips when the tree does not hold it."""
        path = ROOT / relative
        if not path.is_file():
            self.skipTest(f"not in this tree: {relative}")
        return json.loads(path.read_text(encoding="utf-8"))

    def setUp(self):
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.state = Path(scratch.name).resolve() / "state"
        self.state.mkdir()
        self.repo = Path(scratch.name).resolve() / "repo"
        (self.repo / "scripts").mkdir(parents=True)
        shutil.copy(SCRIPT, self.repo / "scripts" / SCRIPT.name)
        (self.repo / "Makefile").write_text(MAKEFILE, encoding="utf-8")
        (self.repo / "old.md").write_text(f"kept {EM_DASH} from before\nsecond line\n", encoding="utf-8")
        self.git("init", "-q")
        self.git("add", "-A")
        self.git("-c", "user.name=Casey", "-c", "user.email=casey@example.test", "commit", "-q", "-m", "start")

    def git(self, *args):
        subprocess.run(["git", "-C", str(self.repo), *args], check=True, capture_output=True)

    def env(self, **extra):
        env = {key: value for key, value in os.environ.items() if not key.startswith("STOP_HOOK_")}
        env["STOP_HOOK_STATE_DIR"] = str(self.state)
        env.update(extra)
        return env

    def hook(self, *args, stdin="", **extra):
        return subprocess.run([sys.executable, "-B", str(self.repo / "scripts" / SCRIPT.name), *args], cwd=self.repo,
                              input=stdin, capture_output=True, text=True, env=self.env(**extra))

    def count(self):
        files = list(self.state.glob("*.count"))
        self.assertLessEqual(len(files), 1, files)
        return int(files[0].read_text(encoding="ascii")) if files else None

    def plant(self, name, text="x\n"):
        (self.repo / name).write_text(text, encoding="utf-8")


class Gate(HookCase):
    # Assisted-by: Antigravity, approved by the project owner
    def test_a_clean_tree_is_let_through_without_running_anything(self):
        done = self.hook()
        self.assertEqual((done.returncode, done.stdout, done.stderr), (0, "", ""))
        self.assertIsNone(self.count())

    # Assisted-by: Antigravity, approved by the project owner
    def test_a_change_that_passes_is_let_through_and_clears_the_count(self):
        self.plant("fail-validate")
        self.assertEqual(self.hook().returncode, 2)
        self.assertEqual(self.count(), 1)
        (self.repo / "fail-validate").unlink()
        self.plant("new.md", "plain - text\n")
        done = self.hook()
        self.assertEqual((done.returncode, done.stdout, done.stderr), (0, "", ""))
        self.assertEqual(self.count(), 0)

    # Assisted-by: Antigravity, approved by the project owner
    def test_a_failing_fast_target_blocks_with_its_output_on_stderr(self):
        self.plant("fail-validate")
        done = self.hook()
        self.assertEqual(done.returncode, 2)
        self.assertEqual(done.stdout, "")
        self.assertIn("validate: planted failure", done.stderr)
        self.assertIn("failure 1 of 3", done.stderr)

    # Assisted-by: Antigravity, approved by the project owner
    def test_three_stops_are_blocked_and_the_fourth_goes_through_until_a_reset(self):
        self.plant("fail-validate")
        self.assertEqual([self.hook().returncode for _ in range(3)], [2, 2, 2])
        self.assertEqual(self.count(), 3)
        for _ in range(2):  # the cap holds for every later stop, and the count does not grow
            capped = self.hook()
            self.assertEqual((capped.returncode, capped.stdout), (0, ""))
            self.assertIn("3 stops in a row", capped.stderr)
        self.assertEqual(self.count(), 3)
        reset = self.hook("--reset")
        self.assertEqual((reset.returncode, reset.stdout, reset.stderr), (0, "", ""))
        self.assertEqual(self.count(), 0)
        self.assertEqual(self.hook().returncode, 2)

    # Assisted-by: Antigravity, approved by the project owner
    def test_a_check_that_hangs_is_stopped_at_the_time_limit_and_counts_as_a_failure(self):
        self.plant("slow")
        start = time.monotonic()
        done = self.hook(STOP_HOOK_TIMEOUT="1")
        self.assertLess(time.monotonic() - start, 10)
        self.assertEqual(done.returncode, 2)
        self.assertIn("did not finish within 1 seconds", done.stderr)
        self.assertEqual(self.count(), 1)

    # Assisted-by: Antigravity, approved by the project owner
    def test_the_time_limit_can_be_shortened_but_never_extended(self):
        self.plant("slow")
        start = time.monotonic()
        done = self.hook(STOP_HOOK_TIMEOUT="600")
        self.assertLess(time.monotonic() - start, 45)
        self.assertEqual(done.returncode, 2)
        self.assertIn("did not finish within 25 seconds", done.stderr)

    # Assisted-by: Antigravity, approved by the project owner
    def test_a_planted_link_in_place_of_the_count_is_replaced_and_not_written_through(self):
        self.plant("fail-validate")
        self.assertEqual(self.hook().returncode, 2)
        counter = next(self.state.glob("*.count"))
        victim = self.state / "victim.txt"
        victim.write_text("untouched\n", encoding="utf-8")
        counter.unlink()
        counter.symlink_to(victim)
        self.assertEqual(self.hook().returncode, 2)
        self.assertEqual(victim.read_text(encoding="utf-8"), "untouched\n")
        self.assertFalse(counter.is_symlink())

    # Assisted-by: Antigravity, approved by the project owner
    def test_an_unknown_option_is_a_usage_error(self):
        done = self.hook("--no-such-option")
        self.assertEqual(done.returncode, 2)
        self.assertIn("usage:", done.stderr)
        self.assertIsNone(self.count())


class DashScan(HookCase):
    # Assisted-by: Antigravity, approved by the project owner
    def test_a_dash_in_a_new_file_blocks_and_names_the_file_and_the_line(self):
        self.plant("notes.md", f"fine\nan em dash {EM_DASH} here\nan en dash {EN_DASH} here\n")
        done = self.hook()
        self.assertEqual(done.returncode, 2)
        self.assertIn("notes.md:2: em dash (U+2014)", done.stderr)
        self.assertIn("notes.md:3: en dash (U+2013)", done.stderr)

    # Assisted-by: Antigravity, approved by the project owner
    def test_a_staged_new_file_is_scanned_whole(self):
        self.plant("staged.md", f"one\ntwo {EN_DASH}\n")
        self.git("add", "staged.md")
        done = self.hook()
        self.assertEqual(done.returncode, 2)
        self.assertIn("staged.md:2: en dash (U+2013)", done.stderr)

    # Assisted-by: Antigravity, approved by the project owner
    def test_only_the_added_lines_of_a_tracked_file_are_judged(self):
        self.plant("old.md", f"kept {EM_DASH} from before\nsecond line, edited\n")
        clean = self.hook()
        self.assertEqual((clean.returncode, clean.stderr), (0, ""))
        self.plant("old.md", f"kept {EM_DASH} from before\nsecond line, edited\nthird {EM_DASH} added\n")
        done = self.hook()
        self.assertEqual(done.returncode, 2)
        self.assertIn("old.md:3: em dash (U+2014)", done.stderr)
        self.assertNotIn("old.md:1:", done.stderr)

    # Assisted-by: Antigravity, approved by the project owner
    def test_a_file_that_is_not_text_is_left_out(self):
        (self.repo / "blob.bin").write_bytes(b"\xff\xfe\x00" + EM_DASH.encode("utf-8"))
        done = self.hook()
        self.assertEqual((done.returncode, done.stderr), (0, ""))


class Antigravity(HookCase):
    def reply(self, done):
        self.assertEqual(done.returncode, 0, done.stderr)
        return json.loads(done.stdout)

    # Assisted-by: Antigravity, approved by the project owner
    def test_a_failure_is_a_continue_decision_with_the_report_and_exit_status_zero(self):
        self.plant("fail-validate")
        reply = self.reply(self.hook("--antigravity", stdin='{"terminationReason": "NO_TOOL_CALL"}'))
        self.assertEqual(reply["decision"], "continue")
        self.assertIn("validate: planted failure", reply["reason"])
        self.assertEqual(self.count(), 1)

    # Assisted-by: Antigravity, approved by the project owner
    def test_a_pass_a_clean_tree_and_the_cap_all_answer_with_an_empty_object(self):
        self.assertEqual(self.reply(self.hook("--antigravity", stdin="{}")), {})
        self.plant("ok.md")
        self.assertEqual(self.reply(self.hook("--antigravity", stdin="{}")), {})
        self.plant("fail-validate")
        for _ in range(3):
            self.assertEqual(self.reply(self.hook("--antigravity", stdin="{}"))["decision"], "continue")
        self.assertEqual(self.reply(self.hook("--antigravity", stdin="{}")), {})

    # Assisted-by: Antigravity, approved by the project owner
    def test_a_turn_that_did_not_end_normally_is_let_through_and_not_counted(self):
        self.plant("fail-validate")
        for reason in ("TERMINAL_STEP_TYPE", "TERMINAL_CUSTOM_HOOK", "USER_CANCELED", "ERROR", "MAX_INVOCATIONS",
                       "MAX_TOKEN_BUDGET_EXCEEDED"):
            with self.subTest(reason):
                done = self.hook("--antigravity", stdin=json.dumps({"terminationReason": reason}))
                self.assertEqual((self.reply(done), done.stderr), ({}, ""))
                self.assertIsNone(self.count())

    # Assisted-by: Antigravity, approved by the project owner
    def test_stdin_that_is_not_json_does_not_switch_the_gate_off(self):
        self.plant("fail-validate")
        for stdin in ("", "not json", "[1, 2]", '{"terminationReason": 7}'):
            with self.subTest(stdin):
                self.assertEqual(self.reply(self.hook("--antigravity", stdin=stdin))["decision"], "continue")
                self.hook("--reset")


class ShippedConfiguration(HookCase):
    """The two hook files in this repository, run from a copy the way each harness runs them."""

    # Assisted-by: Antigravity, approved by the project owner
    def test_the_antigravity_file_runs_the_gate_from_its_own_folder_within_thirty_seconds(self):
        groups = self.shipped(".agents/hooks.json")
        stops = [hook for group in groups.values() for hook in group.get("Stop", [])]
        self.assertEqual(len(stops), 1)
        self.assertLessEqual(stops[0]["timeout"], 30)
        agents = self.repo / ".agents"
        agents.mkdir()
        self.plant("fail-validate")
        done = subprocess.run(["sh", "-c", stops[0]["command"]], cwd=agents, input="{}", capture_output=True, text=True,
                              env=self.env())
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(json.loads(done.stdout)["decision"], "continue")

    # Assisted-by: Antigravity, approved by the project owner
    def test_the_claude_code_file_runs_the_gate_and_blocks_with_exit_status_two(self):
        settings = self.shipped(".claude/settings.json")
        stops = [hook for group in settings["hooks"]["Stop"] for hook in group["hooks"]]
        self.assertEqual(len(stops), 1)
        self.assertLessEqual(stops[0]["timeout"], 30)
        self.plant("fail-validate")
        done = subprocess.run(["sh", "-c", stops[0]["command"]], cwd=self.repo, input="{}", capture_output=True, text=True,
                              env=self.env(CLAUDE_PROJECT_DIR=str(self.repo)))
        self.assertEqual((done.returncode, done.stdout), (2, ""))
        self.assertIn("validate: planted failure", done.stderr)


@unittest.skipUnless(shutil.which("make"), "needs make")
class GateCommands(unittest.TestCase):
    """.no-mistakes.yaml names the commands the Makefile's own check runs, and keeps gate agents off the project settings."""

    def dry_run(self, *targets):
        done = subprocess.run(["make", "--no-print-directory", "-n", *targets], cwd=ROOT, capture_output=True, text=True)
        self.assertEqual(done.returncode, 0, done.stderr)
        return sorted(line for line in done.stdout.splitlines() if line.strip())

    def targets(self, command):
        words = shlex.split(command)
        self.assertEqual(words[0], "make", command)
        return words[1:]

    # Assisted-by: Antigravity, approved by the project owner
    def test_lint_and_test_together_run_exactly_what_make_check_runs(self):
        config = miniworkflow.loads((ROOT / ".no-mistakes.yaml").read_text(encoding="utf-8"))
        if config is None:
            self.skipTest(".no-mistakes.yaml is empty in this tree")
        self.assertEqual(config["disable_project_settings"], "true")
        self.assertEqual(set(config["commands"]), {"lint", "test"})
        lint, test = self.targets(config["commands"]["lint"]), self.targets(config["commands"]["test"])
        self.assertTrue(lint and test)
        self.assertEqual(self.dry_run(*lint, *test), self.dry_run("check"))
        self.assertFalse(set(self.dry_run(*lint)) & set(self.dry_run(*test)), "lint and test must not repeat each other")


if __name__ == "__main__":
    unittest.main()
