"""A batch that fails any check is put back exactly, and the run stops; what cannot be put back is named, never hidden.

Three modules make three batches (`--max-sites 2`), riskiest first: mod_a, mod_b, mod_c. A test breaks the second, so the first
is committed, the second is restored, the third is never touched. The oracle is the file map and git, worked out before the
run: the first file as the fix leaves it, every other file as it was, HEAD at the first batch's commit.
"""
# Assisted-by: Claude Code (agent worker), approved by the project owner
import json
import subprocess
import time
import unittest
from pathlib import Path

from fixapply_support import STATE_FOLDER
from fixapply_support import (ApplyCase, fixed, git, head_of, log_lines, status_of, test_module, tree_files)


class ThreeBatches(ApplyCase):
    def recovery_command(self, text):
        import shlex
        lines = [line.strip() for line in text.splitlines() if line.strip().startswith("git -C")]
        self.assertEqual(len(lines), 1, text)
        return shlex.split(lines[0])

    def setUp(self):
        super().setUp()
        self.mods = {"mod_a": {"values": 1, "unused": 1}, "mod_b": {"unused": 2, "unsafe": 1}, "mod_c": {"unused": 2}}

    def build(self, body="", extra_files=None, plan_args=("--max-sites", "2"), **kwargs):
        """The three modules; `body` is the extra assertion text of tests/test_mod_b.py (it sees whether the fix was applied)."""
        files = self.standard_files(**self.mods)
        files["tests/test_mod_b.py"] = test_module("mod_b", None, body)
        files.update(extra_files or {})
        self.root = self.committed_repo(files, **kwargs)
        self.plan_path, self.plan_json = self.plan(self.root, *plan_args)
        self.original = tree_files(self.root)
        self.log_before = log_lines(self.root)
        return self.root

    def expect_stopped_at_the_second_batch(self, done, code=4):
        """First batch committed, second batch's file as it was, third untouched; the ledger note records the one commit."""
        self.assertEqual(done.returncode, code, done.stdout + done.stderr)
        self.assertEqual(len(log_lines(self.root)), len(self.log_before) + 2)  # the first batch, and the ledger note about it
        after = tree_files(self.root)
        self.assertEqual(after["mod_a.py"][2], fixed(self.original["mod_a.py"][2]))
        self.assertEqual(after["mod_b.py"], self.original["mod_b.py"])
        self.assertEqual(after["mod_c.py"], self.original["mod_c.py"])
        self.assertEqual(sorted(self.fix_commands()[i][-1] for i in range(len(self.fix_commands()))), ["mod_a.py", "mod_b.py"])
        return after



class Stopped(ThreeBatches):
    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_red_run_after_the_fix_reverts_the_batch_and_stops(self):
        self.build("        self.assertIn('# UNUSED mod_b 0', open('mod_b.py').read())\n")
        done = self.apply(self.plan_path)
        self.expect_stopped_at_the_second_batch(done)
        self.assertEqual(status_of(self.root), "")  # the ledger note is committed, and nothing else is left
        self.assertIn("Stopped at batch 2 of 3, step tests-after", done.stdout)
        self.assertIn("restoration was verified", done.stdout)
        self.assertEqual(head_of(self.root), log_lines(self.root)[0].split()[0])
        self.assertEqual(self.runs_logged(), 1 + 1 + 1)  # baseline, after batch 1, after batch 2: batch 3 never ran

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_test_command_that_hangs_is_killed_at_the_timeout_and_the_batch_is_reverted(self):
        self.build("        if '# UNUSED mod_b 0' not in open('mod_b.py').read():\n            import time\n            time.sleep(120)\n")
        started = time.monotonic()
        done = self.apply(self.plan_path, "--test-timeout", "3")
        self.assertLess(time.monotonic() - started, 60)
        self.expect_stopped_at_the_second_batch(done)
        self.assertIn("timeout", done.stdout)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_tool_that_changes_a_line_outside_the_reported_sites_fails_the_changed_lines_check(self):
        self.build()
        self.behaviour(only_for="mod_b.py", extra_delete=[["mod_b.py", 2]])
        done = self.apply(self.plan_path)
        # A change outside the sites cannot be told from a save of the user's, so the file is left as the tool wrote it, named, with the
        # command that puts it back; nothing else of the batch is committed and the third file is untouched.
        self.assertEqual(done.returncode, 5, done.stdout + done.stderr)
        after = tree_files(self.root)
        lines = self.original["mod_b.py"][2].splitlines(keepends=True)
        self.assertEqual(after["mod_b.py"][2], fixed(b"".join(lines[:1] + lines[2:])))  # the tool's fix and its stray deletion of line 2
        self.assertEqual(after["mod_c.py"], self.original["mod_c.py"])
        self.assertEqual(len(log_lines(self.root)), len(self.log_before) + 1)  # the first batch; no ledger note, the tree is not clean
        self.assertEqual(status_of(self.root), " M mod_b.py\0")
        self.assertIn("STATE LEFT, NOT VERIFIED", done.stdout)
        self.assertIn("git -C", done.stdout)
        self.assertIn("step changed-lines", done.stdout)
        self.assertIn("not inside the lines of any reported site", done.stdout)
        self.assertEqual(self.runs_logged(), 1 + 1)  # the tests were not run on a change the check had already refused

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_tool_that_leaves_a_site_unfixed_or_writes_to_another_tracked_file_fails_and_is_reverted(self):
        self.build()
        self.behaviour(only_for="mod_b.py", append=[["mod_c.py", "# a stray edit\n"]])
        done = self.apply(self.plan_path)
        self.assertEqual(done.returncode, 5, done.stdout)  # the stray edit of another file is not this command's to undo
        self.assertIn("STATE LEFT", done.stdout)
        self.assertIn("mod_c.py", done.stdout)
        self.assertEqual(tree_files(self.root)["mod_b.py"], self.original["mod_b.py"])

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_tool_that_crashes_after_editing_is_reverted(self):
        self.build()
        self.behaviour(only_for="mod_b.py", exit=2)
        self.expect_stopped_at_the_second_batch(self.apply(self.plan_path))

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_tool_that_hangs_is_killed_and_the_batch_is_reverted(self):
        self.build()
        self.behaviour(only_for="mod_b.py", sleep=100)
        started = time.monotonic()
        done = self.apply(self.plan_path, "--tool-timeout", "2")
        self.assertLess(time.monotonic() - started, 60)
        self.expect_stopped_at_the_second_batch(done)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_tool_that_prints_without_end_is_cut_off_and_only_the_tail_reaches_the_report(self):
        self.build()
        self.behaviour(only_for="mod_b.py", flood=True)
        done = self.apply(self.plan_path, "--tool-timeout", "3")
        self.expect_stopped_at_the_second_batch(done)
        report = next((Path(self.root) / ".git" / STATE_FOLDER).glob("*.report.txt"))
        self.assertLess(report.stat().st_size, 400_000)
        self.assertNotIn("xxxxxxxxxxxxxxxxxxxx", done.stdout)  # the output is stored in the report, never echoed

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_tool_that_adds_deletes_retypes_or_changes_the_mode_of_a_file_is_caught(self):
        cases = {"mode": dict(chmod=[["mod_b.py", 0o755]]), "delete": dict(delete_file=["mod_b.py"]),
                 "symlink": dict(symlink=[["mod_b.py", "mod_a.py"]]), "stage": dict(stage=["mod_b.py"])}
        for label, behaviour in cases.items():
            with self.subTest(label):
                self.build()
                self.behaviour(only_for="mod_b.py", **behaviour)
                done = self.apply(self.plan_path)
                self.expect_stopped_at_the_second_batch(done)
                self.setUp()

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_tool_that_creates_a_file_is_caught_and_the_new_file_is_reported_not_deleted(self):
        self.build()
        self.behaviour(only_for="mod_b.py", create=["new_by_tool.py"])
        done = self.apply(self.plan_path)
        self.assertEqual(done.returncode, 5, done.stdout)
        self.assertIn("step changed-lines", done.stdout)
        self.assertIn("STATE LEFT", done.stdout)
        self.assertIn("new_by_tool.py", done.stdout)
        self.assertEqual(len(log_lines(self.root)), len(self.log_before) + 1)  # no commit was made for the batch that wrote a file
        self.assertTrue(Path(self.root, "new_by_tool.py").exists())  # this command never runs git clean or deletes what it did not make
        self.assertEqual(tree_files(self.root)["mod_b.py"], self.original["mod_b.py"])

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_the_size_cap_is_enforced_again_on_the_real_diff(self):
        self.build(plan_args=("--max-sites", "2", "--max-lines", "2"))  # each batch is two sites, estimated at one changed line each
        self.behaviour(only_for="mod_b.py", rewrite="# UNUSED\n")  # each site cut down to a shorter line: a line out and a line in, as git counts it
        done = self.apply(self.plan_path)
        self.expect_stopped_at_the_second_batch(done)
        self.assertIn("over the cap of 2", done.stdout)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_tool_that_grows_a_site_into_many_lines_is_stopped_because_the_edit_does_not_explain_them_and_the_file_is_left(self):
        self.build()
        self.behaviour(only_for="mod_b.py", grow=150)  # two sites, each replaced by 150 lines: inside the sites' lines, far more than their edits add
        done = self.apply(self.plan_path)
        self.assertEqual(done.returncode, 5, done.stdout + done.stderr)
        self.assertIn("step changed-lines", done.stdout)
        self.assertIn("more than the tool's own edit", done.stdout)
        self.assertIn("STATE LEFT, NOT VERIFIED", done.stdout)
        self.assertEqual(self.recovery_command(done.stdout)[3:], ["checkout", "HEAD", "--", "mod_b.py"])
        self.assertEqual(len(log_lines(self.root)), len(self.log_before) + 1)  # the first batch only
        self.assertEqual(tree_files(self.root)["mod_c.py"], self.original["mod_c.py"])

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_test_command_that_edits_a_file_outside_the_batch_stops_the_run_and_names_what_it_left(self):
        self.build("        if '# UNUSED mod_b 0' not in open('mod_b.py').read():\n            open('mod_c.py', 'a').write('# poked by the tests\\n')\n")
        done = self.apply(self.plan_path)
        self.assertEqual(done.returncode, 5, done.stdout)
        self.assertEqual(tree_files(self.root)["mod_b.py"], self.original["mod_b.py"])
        self.assertIn("STATE LEFT", done.stdout)
        self.assertIn("mod_c.py", done.stdout)
        self.assertEqual(len(log_lines(self.root)), len(self.log_before) + 1)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_test_command_that_edits_the_batch_file_after_the_fix_is_caught_and_the_file_is_left_not_overwritten(self):
        self.build("        if '# UNUSED mod_b 0' not in open('mod_b.py').read():\n            open('mod_b.py', 'a').write('# poked by the tests\\n')\n")
        done = self.apply(self.plan_path)
        self.assertEqual(done.returncode, 5, done.stdout + done.stderr)  # an edit made while the tests ran cannot be told from a user's
        self.assertEqual(tree_files(self.root)["mod_b.py"][2], fixed(self.original["mod_b.py"][2]) + b"# poked by the tests\n")
        self.assertEqual(len(log_lines(self.root)), len(self.log_before) + 1)  # the first batch; the tree is not clean, so no ledger note
        self.assertIn("STATE LEFT, NOT VERIFIED", done.stdout)
        self.assertIn("mod_b.py", done.stdout)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_head_moving_during_the_run_stops_it_and_nothing_of_the_new_head_is_touched(self):
        body = ("        if '# UNUSED mod_b 0' not in open('mod_b.py').read():\n            import subprocess\n"
                "            subprocess.run(['git', 'commit', '-q', '--allow-empty', '-m', 'moved by someone else'], check=True)\n")
        self.build(body)
        done = self.apply(self.plan_path)
        self.assertEqual(done.returncode, 5, done.stdout)
        self.assertIn("moved", done.stdout)
        subjects = [line.split(" ", 1)[1] for line in log_lines(self.root)]
        self.assertEqual(subjects[0], "moved by someone else")  # the other party's commit stands
        self.assertEqual(len(subjects), len(self.log_before) + 2)
        self.assertIn("batch 1 of 3", subjects[1])
        self.assertEqual(tree_files(self.root)["mod_b.py"][2], fixed(self.original["mod_b.py"][2]))  # the edit is left in the file, not touched

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_rerun_of_a_plan_that_stopped_does_not_run_past_the_failed_batch(self):
        self.build("        self.assertIn('# UNUSED mod_b 0', open('mod_b.py').read())\n")
        self.assertEqual(self.apply(self.plan_path, "--no-ledger").returncode, 4)
        before = self.snapshot(self.root)
        done = self.apply(self.plan_path, "--no-ledger")
        self.assertEqual(done.returncode, 2, done.stdout + done.stderr)
        self.assertIn("batch 2", done.stderr)
        self.assert_untouched(self.root, before)


class MoreWaysToStop(ThreeBatches):
    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_tool_that_rewrites_a_site_instead_of_fixing_it_fails_the_rule_check_again(self):
        self.build()
        self.behaviour(only_for="mod_b.py", rewrite="# UNUSED\n")  # a site cut down to a shorter line: it is still a site
        done = self.apply(self.plan_path)
        self.expect_stopped_at_the_second_batch(done)
        self.assertIn("step rule-check-again", done.stdout)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_what_a_tool_prints_goes_only_to_the_report_with_control_characters_spelled_out(self):
        self.build()
        self.behaviour(only_for="mod_b.py", exit=2, **{"print": "\x1b[31mDANGER\x1b[0m\x07 from the tool\n"})
        done = self.apply(self.plan_path)
        self.expect_stopped_at_the_second_batch(done)
        self.assertNotIn("DANGER", done.stdout + done.stderr)
        report = next((Path(self.root) / ".git" / STATE_FOLDER).glob("*.report.txt")).read_text()
        self.assertIn("DANGER", report)
        self.assertNotIn("\x1b", report)
        self.assertNotIn("\x07", report)
        self.assertIn("\\x1b", report)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_the_tool_runs_with_a_short_environment_and_never_sees_the_callers_secrets(self):
        self.build()
        dump = self.scratch / "tool-env.json"
        self.behaviour(only_for="mod_b.py", env_file=str(dump))
        done = self.apply(self.plan_path, env=self.apply_env(SECRET_TOKEN="hunter2", RUFF_CONFIG="/elsewhere", GIT_DIR="/nowhere"))
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        names = set(json.loads(dump.read_text()))
        self.assertIn("PATH", names)
        self.assertEqual(names & {"SECRET_TOKEN", "RUFF_CONFIG", "GIT_DIR"}, set())

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_the_test_command_runs_with_the_callers_environment_less_the_variables_that_point_git_at_a_repository(self):
        seen = self.scratch / "test-env.json"
        body = (f"        import json, os\n        open({str(seen)!r}, 'w').write(json.dumps({{k: os.environ[k] for k in os.environ "
                f"if k in ('GIT_DIR', 'GIT_WORK_TREE', 'GIT_INDEX_FILE', 'KEEP_ME')}}))\n")
        self.build(body)
        done = self.apply(self.plan_path, env=self.apply_env(KEEP_ME="yes", GIT_DIR="/nowhere", GIT_WORK_TREE="/nowhere", GIT_INDEX_FILE="/nowhere/idx"))
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertEqual(json.loads(seen.read_text()), {"KEEP_ME": "yes"})


class RestoreIsProved(ApplyCase):
    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_restoration_that_changes_bytes_git_cannot_see_is_reported_and_not_called_verified(self):
        """With autocrlf, git calls a file with mixed line endings clean, and writes it back with one kind: the bytes differ, git says nothing."""
        root = self.scratch / "autocrlf"
        root.mkdir()
        files = self.standard_files(mod_a={"unused": 2})
        files["tests/test_mod_a.py"] = test_module("mod_a", None, "        self.assertIn('# UNUSED mod_a 0', open('mod_a.py').read())\n")
        for name, text in files.items():
            (root / name).parent.mkdir(parents=True, exist_ok=True)
            (root / name).write_bytes(text.encode())
        mixed = (root / "mod_a.py").read_bytes().replace(b"VALUE_0 = 0\n", b"VALUE_0 = 0\r\n", 1)
        (root / "mod_a.py").write_bytes(mixed)
        subprocess.run(["git", "init", "-q", str(root)], check=True)
        git(root, "config", "core.autocrlf", "true")
        git(root, "add", "-A")
        git(root, "commit", "-q", "-m", "fixture")
        self.assertEqual(status_of(root), "")
        plan_path, _ = self.plan(str(root))
        done = self.apply(plan_path)
        self.assertEqual(done.returncode, 5, done.stdout + done.stderr)
        self.assertIn("STATE LEFT, NOT VERIFIED", done.stdout)
        self.assertIn("does not hold the bytes and permissions it held before", done.stdout)
        self.assertEqual(len(log_lines(root)), 1)


class FirstBatchFailsAndNothingIsCommitted(ApplyCase):
    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_when_the_first_batch_is_red_nothing_is_committed_the_tree_hash_is_unchanged_and_no_ledger_note_is_written(self):
        files = self.standard_files(mod_a={"unused": 2})
        files["tests/test_mod_a.py"] = test_module("mod_a", str(self.test_log), "        self.assertIn('# UNUSED mod_a 0', open('mod_a.py').read())\n")
        root = self.committed_repo(files)
        plan_path, _ = self.plan(root)
        before = self.snapshot(root)
        done = self.apply(plan_path)
        self.assertEqual(done.returncode, 4, done.stdout + done.stderr)
        self.assert_untouched(root, before)
        self.assertIn("Nothing was committed, so there is nothing to undo", done.stdout)


if __name__ == "__main__":
    unittest.main()
