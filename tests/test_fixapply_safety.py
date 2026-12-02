"""A run that is edited, signalled or killed while it works: the user's edits are never destroyed, and what is left is named.

Real `fixapply.py` processes run against real repositories. A test command that waits (for a file the test creates) gives the
test a moment in which the fix is applied and the tests are running, which is when a user saves a file, a terminal closes or
the process is killed. The oracle is the file map and plain git, worked out from the lines the test planted.
"""
# Assisted-by: Claude Code (agent worker), approved by the project owner
import os
import shlex
import signal
import subprocess
import sys
import time
import unittest
from pathlib import Path

from fixapply_support import FIXAPPLY
from fixapply_support import (ApplyCase, fixed, git, log_lines, status_of, test_module, tree_files, tree_of)
from fixplan_support import GIT_ENV

LAUNCHER = ("import os, runpy, signal, sys\n"
            "for name in ('SIGHUP', 'SIGINT', 'SIGQUIT', 'SIGTERM'):\n"
            "    signal.signal(getattr(signal, name), signal.SIG_DFL)\n"
            "signal.signal(signal.SIGINT, signal.default_int_handler)\n"
            "sys.argv = sys.argv[1:]\n"
            "sys.path.insert(0, os.path.dirname(sys.argv[0]))\n"
            "runpy.run_path(sys.argv[0], run_name='__main__')\n")

LAUNCHER_IGNORING_HUP = LAUNCHER.replace("sys.argv = sys.argv[1:]\n", "signal.signal(signal.SIGHUP, signal.SIG_IGN)\nsys.argv = sys.argv[1:]\n")  # as under nohup

GIT_AFTER_SHIM = """#!/bin/sh
real="{real}"
for word in "$@"; do
  case "$word" in
    commit) after=commit ;;
    checkout) after=checkout ;;
  esac
done
"$real" "$@"
code=$?
case "$after" in
  commit) {after_commit} ;;
  checkout) {after_checkout} ;;
esac
exit $code
"""


def waiting(marker_file, signal_file, go_file, before="", seconds=60):
    """Test-command text for a test that, once the fix is in `marker_file`, says so and waits until `go_file` exists."""
    return (f"        if '# UNUSED {marker_file[:-3]} 0' not in open({marker_file!r}).read():\n"
            f"            import os, time\n{before}"
            f"            open({str(signal_file)!r}, 'w').write(str(os.getpid()))\n"
            f"            for _ in range({seconds * 10}):\n"
            f"                if os.path.exists({str(go_file)!r}):\n                    break\n"
            f"                time.sleep(0.1)\n")


class Running(ApplyCase):
    """Helpers for a run that is watched from outside while it works."""

    def setUp(self):
        super().setUp()
        self.signalled, self.go = self.scratch / "tests-after-started", self.scratch / "go"
        self.started = []
        self.addCleanup(self.stop_everything)

    def stop_everything(self):
        self.go.write_text("x")
        for process in self.started:
            if process.poll() is None:
                process.kill()
                process.wait()

    def start(self, plan_path, *args, env=None, launcher=LAUNCHER):
        process = subprocess.Popen([sys.executable, "-B", "-c", launcher, str(FIXAPPLY), "apply", plan_path, "--yes-apply", "--run-tests", *args],
                                   stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, env=env or self.apply_env(), start_new_session=True)
        self.started.append(process)
        return process

    def wait_for(self, path, seconds=60):
        for _ in range(seconds * 10):
            if Path(path).exists():
                return
            time.sleep(0.1)
        self.fail(f"{path} never appeared")

    def wait_gone(self, pid, seconds=20):
        for _ in range(seconds * 10):
            try:
                os.kill(pid, 0)
            except ProcessLookupError:
                return True
            time.sleep(0.1)
        return False

    def two_modules(self, wait_for="mod_a.py", before=""):
        files = self.standard_files(mod_a={"unused": 2}, mod_b={"unused": 2})
        files["tests/test_mod_a.py"] = test_module("mod_a", None, waiting(wait_for, self.signalled, self.go, before))
        self.root = self.committed_repo(files)
        self.plan_path, self.plan_json = self.plan(self.root)
        self.assertEqual(len(self.plan_json["batches"]), 1)
        self.original = tree_files(self.root)
        self.log_before = log_lines(self.root)
        return self.root

    def recovery_command(self, text):
        lines = [line.strip() for line in text.splitlines() if line.strip().startswith("git -C")]
        self.assertEqual(len(lines), 1, text)
        return shlex.split(lines[0])


class ConcurrentEdit(Running):
    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_an_edit_saved_to_a_batch_file_while_the_tests_run_is_kept_not_overwritten_and_the_unedited_file_is_restored(self):
        self.two_modules()
        run = self.start(self.plan_path, "--no-ledger")
        self.wait_for(self.signalled)
        note = b"# MY PRECIOUS UNCOMMITTED NOTE: do not lose\n"
        with open(Path(self.root, "mod_b.py"), "ab") as handle:
            handle.write(note)
        self.go.write_text("x")
        out, err = run.communicate(timeout=120)
        self.assertEqual(run.returncode, 5, out + err)
        after = tree_files(self.root)
        self.assertEqual(after["mod_b.py"][2], fixed(self.original["mod_b.py"][2]) + note)  # the user's bytes are in the file
        self.assertEqual(after["mod_a.py"], self.original["mod_a.py"])  # the file nobody else touched is put back
        self.assertEqual(status_of(self.root), " M mod_b.py\0")
        self.assertEqual(log_lines(self.root), self.log_before)
        self.assertIn("STATE LEFT, NOT VERIFIED", out)
        self.assertIn("mod_b.py", out)
        self.assertNotIn("byte-for-byte", out)
        self.assertNotIn("restoration was verified", out)
        command = self.recovery_command(out)
        self.assertEqual(command[3:6], ["checkout", "HEAD", "--"])
        self.assertEqual(command[6:], ["mod_b.py"])

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_an_edit_that_is_also_staged_is_kept_in_the_file_and_in_the_index(self):
        self.two_modules()
        run = self.start(self.plan_path, "--no-ledger")
        self.wait_for(self.signalled)
        note = b"# MY STAGED NOTE\n"
        with open(Path(self.root, "mod_a.py"), "ab") as handle:
            handle.write(note)
        git(self.root, "add", "mod_a.py")
        self.go.write_text("x")
        out, err = run.communicate(timeout=120)
        self.assertEqual(run.returncode, 5, out + err)
        self.assertEqual(tree_files(self.root)["mod_a.py"][2], fixed(self.original["mod_a.py"][2]) + note)
        staged = git(self.root, "diff", "--cached", "--name-only").stdout.decode().split()
        self.assertEqual(staged, ["mod_a.py"])
        self.assertEqual(log_lines(self.root), self.log_before)
        self.assertNotIn("byte-for-byte", out)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_an_index_entry_someone_else_staged_while_the_tests_run_is_not_discarded_even_if_the_file_still_holds_the_fix(self):
        self.two_modules()
        run = self.start(self.plan_path, "--no-ledger")
        self.wait_for(self.signalled)
        blob = subprocess.run(["git", "-C", self.root, "hash-object", "-w", "--stdin"], input=b"# staged elsewhere\n", capture_output=True,
                              check=True, env=GIT_ENV).stdout.decode().strip()
        git(self.root, "update-index", "--cacheinfo", f"100644,{blob},mod_a.py")
        self.go.write_text("x")
        out, err = run.communicate(timeout=120)
        self.assertEqual(run.returncode, 5, out + err)
        entry = git(self.root, "ls-files", "-s", "--", "mod_a.py").stdout.decode().split()
        self.assertEqual(entry[1], blob)  # their staged content is still there
        after = tree_files(self.root)
        self.assertEqual(after["mod_a.py"][2], fixed(self.original["mod_a.py"][2]))  # and the file is left as the fix made it
        self.assertEqual(after["mod_b.py"], self.original["mod_b.py"])  # while the file nobody touched is put back
        self.assertEqual(log_lines(self.root), self.log_before)
        self.assertIn("STATE LEFT, NOT VERIFIED", out)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_test_command_that_edits_a_batch_file_cannot_be_told_from_the_user_so_the_file_is_left_and_named(self):
        files = self.standard_files(mod_a={"unused": 2})
        files["tests/test_mod_a.py"] = test_module("mod_a", None, "        if '# UNUSED mod_a 0' not in open('mod_a.py').read():\n"
                                                                    "            open('mod_a.py', 'a').write('# poked by the tests\\n')\n")
        root = self.committed_repo(files)
        plan_path, _ = self.plan(root)
        original = tree_files(root)
        done = self.apply(plan_path, "--no-ledger")
        self.assertEqual(done.returncode, 5, done.stdout + done.stderr)
        self.assertEqual(tree_files(root)["mod_a.py"][2], fixed(original["mod_a.py"][2]) + b"# poked by the tests\n")
        self.assertIn("STATE LEFT, NOT VERIFIED", done.stdout)
        self.assertIn("mod_a.py", done.stdout)
        self.assertEqual(len(log_lines(root)), 1)


class Signals(Running):
    def hanging_tests(self):
        child = self.scratch / "grandchild-pid"
        before = (f"            import subprocess\n"
                  f"            open({str(child)!r}, 'w').write(str(subprocess.Popen(['sleep', '60']).pid))\n")
        self.two_modules(before=before)
        return child

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_each_terminating_signal_restores_the_batch_and_kills_the_whole_test_group(self):
        for name in ("SIGTERM", "SIGHUP", "SIGINT", "SIGQUIT"):
            with self.subTest(name):
                self.signalled.unlink() if self.signalled.exists() else None
                self.go.unlink() if self.go.exists() else None
                self.scratch.joinpath("grandchild-pid").unlink() if self.scratch.joinpath("grandchild-pid").exists() else None
                child = self.hanging_tests()
                run = self.start(self.plan_path, "--no-ledger")
                self.wait_for(self.signalled)
                self.wait_for(child)
                run.send_signal(getattr(signal, name))
                out, err = run.communicate(timeout=120)
                self.assertEqual(run.returncode, 4, out + err)
                self.assertIn("interrupted", out)
                self.assertEqual(tree_files(self.root), self.original)
                self.assertEqual(log_lines(self.root), self.log_before)
                self.assertEqual(status_of(self.root), "")
                self.assertTrue(self.wait_gone(int(self.signalled.read_text())), "the test process was left running")
                self.assertTrue(self.wait_gone(int(child.read_text())), "a process the tests started was left running")
                self.assertIn("restoration was verified", out)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_signal_the_run_was_started_ignoring_stays_ignored(self):
        self.two_modules()
        run = self.start(self.plan_path, "--no-ledger", launcher=LAUNCHER_IGNORING_HUP)
        self.wait_for(self.signalled)
        run.send_signal(signal.SIGHUP)  # a run started under nohup must not stop for it
        self.go.write_text("x")
        out, err = run.communicate(timeout=120)
        self.assertEqual((run.returncode, err), (0, ""), out)
        self.assertEqual(len(log_lines(self.root)), len(self.log_before) + 1)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_timeout_kills_the_whole_test_group_and_restores_the_batch(self):
        child = self.hanging_tests()
        done = self.apply(self.plan_path, "--no-ledger", "--test-timeout", "4")
        self.assertEqual(done.returncode, 4, done.stdout + done.stderr)
        self.assertIn("timeout", done.stdout)
        self.assertEqual(tree_files(self.root), self.original)
        self.assertTrue(self.wait_gone(int(child.read_text())), "a process the tests started was left running")

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_kill_that_cannot_be_caught_is_recognised_by_the_next_run_which_says_what_was_left_and_the_command_that_puts_it_back(self):
        self.two_modules()
        run = self.start(self.plan_path, "--no-ledger")
        self.wait_for(self.signalled)
        os.kill(run.pid, signal.SIGKILL)
        run.communicate(timeout=30)
        group = self.signalled.read_text()
        while_running = self.apply(self.plan_path, "--no-ledger")  # the killed run's test command is still alive: it is named
        self.assertEqual(while_running.returncode, 2, while_running.stdout)
        self.assertIn(f"process group {group}", while_running.stderr)
        self.go.write_text("x")
        self.assertTrue(self.wait_gone(int(group)))
        self.assertEqual(status_of(self.root).count("\0"), 2)  # the fix of both files is left in the working tree, uncommitted
        for command, args in (("apply", ("--no-ledger",)), ("undo", ())):
            with self.subTest(command):
                before = self.snapshot(self.root)
                done = self.apply(self.plan_path, *args) if command == "apply" else self.undo(self.digest_of(self.plan_path), self.root)
                self.assertEqual(done.returncode, 2, done.stdout + done.stderr)
                self.assertIn("was killed", done.stderr)
                self.assertIn("mod_a.py", done.stderr)
                self.assertIn("mod_b.py", done.stderr)
                self.assertNotIn("Traceback", done.stderr)
                self.assertEqual(self.snapshot(self.root), before)
        command = self.recovery_command(done.stderr)
        self.assertEqual(subprocess.run(command, capture_output=True, text=True, env=self.apply_env()).returncode, 0)
        self.assertEqual(tree_files(self.root), self.original)
        again = self.apply(self.plan_path, "--no-ledger")  # nothing is left of the killed run, so the plan is used as if it had not started
        self.assertEqual((again.returncode, again.stderr), (0, ""), again.stdout)
        self.assertEqual(len(log_lines(self.root)), len(self.log_before) + 1)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_killed_run_whose_files_were_since_edited_by_the_user_is_not_called_clean_by_the_next_run(self):
        self.two_modules()
        run = self.start(self.plan_path, "--no-ledger")
        self.wait_for(self.signalled)
        os.kill(run.pid, signal.SIGKILL)
        run.communicate(timeout=30)
        self.go.write_text("x")
        self.assertTrue(self.wait_gone(int(self.signalled.read_text())))
        with open(Path(self.root, "mod_a.py"), "ab") as handle:
            handle.write(b"# written after the kill\n")
        done = self.apply(self.plan_path, "--no-ledger")
        self.assertEqual(done.returncode, 2, done.stdout)
        self.assertIn("was killed", done.stderr)
        self.assertIn("changed since", done.stderr)
        self.assertEqual(tree_files(self.root)["mod_a.py"][2], fixed(self.original["mod_a.py"][2]) + b"# written after the kill\n")


class KilledBeforeAnyChange(Running):
    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_run_killed_while_the_tool_had_changed_nothing_leaves_nothing_for_the_next_run_to_worry_about(self):
        files = self.standard_files(mod_a={"unused": 2})
        root = self.committed_repo(files)
        plan_path, _ = self.plan(root)
        original = tree_files(root)
        self.behaviour(sleep=20, noop=True)  # the tool starts to fix, and takes its time doing nothing
        run = self.start(plan_path, "--no-ledger")
        for _ in range(300):
            if self.fix_commands():
                break
            time.sleep(0.1)
        self.assertTrue(self.fix_commands())
        os.kill(run.pid, signal.SIGKILL)
        run.communicate(timeout=30)
        self.assertEqual(tree_files(root), original)
        self.assertEqual(status_of(root), "")
        self.behaviour()
        again = self.apply(plan_path, "--no-ledger")
        self.assertEqual((again.returncode, again.stderr), (0, ""), again.stdout)
        self.assertEqual(len(log_lines(root)), 2)


class InterruptedCommit(Running):
    def shim(self, after_commit=":", after_checkout=":"):
        folder = self.scratch / "gitshim"
        folder.mkdir(exist_ok=True)
        import shutil
        real = shutil.which("git", path="/usr/bin:/opt/homebrew/bin:/usr/local/bin") or "/usr/bin/git"
        (folder / "git").write_text(GIT_AFTER_SHIM.format(real=real, after_commit=after_commit, after_checkout=after_checkout))
        (folder / "git").chmod(0o755)
        env = self.apply_env()
        env["PATH"] = f"{folder}{os.pathsep}{env['PATH']}"
        return env

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_kill_between_the_commit_and_the_state_write_leaves_a_commit_that_undo_finds_and_reverts(self):
        files = self.standard_files(mod_a={"unused": 2})
        root = self.committed_repo(files)
        plan_path, _ = self.plan(root)
        original = tree_files(root)
        before_log = log_lines(root)
        pids, flag = self.scratch / "shim-pid", self.scratch / "committed"
        env = self.shim(after_commit=f"echo $$ > {pids}; : > {flag}; sleep 60")
        run = self.start(plan_path, "--no-ledger", env=env)
        self.wait_for(flag)
        os.kill(run.pid, signal.SIGKILL)
        run.communicate(timeout=30)
        os.kill(int(pids.read_text()), signal.SIGKILL)
        self.assertEqual(len(log_lines(root)), len(before_log) + 1)  # the commit exists; the state file never heard of it
        blocked = self.apply(plan_path, "--no-ledger")
        self.assertEqual(blocked.returncode, 2, blocked.stdout)
        self.assertIn("interrupted", blocked.stderr)
        self.assertIn("undo", blocked.stderr)
        done = self.undo(self.digest_of(plan_path), root)
        self.assertEqual((done.returncode, done.stderr), (0, ""), done.stdout)
        self.assertEqual(tree_files(root), original)
        self.assertEqual(tree_of(root), tree_of(root, before_log[0].split(" ")[0]))
        self.assertEqual(len(log_lines(root)), len(before_log) + 2)  # the fix and its revert; history is never rewritten
        self.assertEqual(status_of(root), "")

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_stop_signal_during_the_commit_is_held_until_the_commit_is_recorded_and_then_stops_the_run(self):
        files = self.standard_files(mod_a={"unused": 2}, mod_b={})
        root = self.committed_repo(files)
        plan_path, _ = self.plan(root, "--max-sites", "2")
        original, before_log = tree_files(root), log_lines(root)
        flag = self.scratch / "committed"
        env = self.shim(after_commit=f": > {flag}; sleep 4")
        run = self.start(plan_path, "--no-ledger", env=env)
        self.wait_for(flag)
        run.send_signal(signal.SIGTERM)  # the commit is made and git is finishing: the run must not be cut in two here
        out, err = run.communicate(timeout=120)
        self.assertEqual(run.returncode, 4, out + err)
        self.assertIn("it was committed, and the run stopped there", out)
        self.assertEqual(len(log_lines(root)), len(before_log) + 1)  # the second batch never started
        self.assertEqual(status_of(root), "")
        self.assertEqual(len(self.state_of(root, plan_path)["commits"]), 1)  # the commit is written down
        done = self.undo(self.digest_of(plan_path), root)
        self.assertEqual((done.returncode, done.stderr), (0, ""), done.stdout)
        self.assertEqual(tree_files(root), original)

    def killed_after_the_commit(self):
        root = self.committed_repo(self.standard_files(mod_a={"unused": 2}))
        plan_path, _ = self.plan(root)
        run = self.start(plan_path, "--no-ledger", env=self.shim(after_commit="kill -9 $PPID; sleep 1"))
        run.communicate(timeout=120)
        self.assertEqual(run.returncode, -9)
        return root, plan_path

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_commit_that_is_not_the_one_the_killed_run_was_making_is_not_adopted_by_undo(self):
        root, plan_path = self.killed_after_the_commit()
        git(root, "commit", "-q", "--amend", "-m", "my own words for it")  # same parent and files, another subject
        before = self.snapshot(root)
        done = self.undo(self.digest_of(plan_path), root)
        self.assertEqual(done.returncode, 2, done.stdout)
        self.assertIn("does not guess", done.stderr)
        self.assertEqual(self.snapshot(root), before)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_commit_with_more_files_than_the_killed_run_was_making_is_not_adopted_by_undo(self):
        root, plan_path = self.killed_after_the_commit()
        Path(root, "extra.txt").write_text("more\n")
        git(root, "add", "extra.txt")
        git(root, "commit", "-q", "--amend", "--no-edit")
        before = self.snapshot(root)
        done = self.undo(self.digest_of(plan_path), root)
        self.assertEqual(done.returncode, 2, done.stdout)
        self.assertIn("does not guess", done.stderr)
        self.assertEqual(self.snapshot(root), before)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_commit_that_fails_its_check_afterwards_is_still_listed_and_the_printed_undo_reverts_it(self):
        root = self.committed_repo(self.standard_files(mod_a={"unused": 2}))
        plan_path, _ = self.plan(root)
        original = tree_files(root)
        env = self.shim(after_commit=f'echo "# stray" >> "{root}/mod_a.py"')  # git shows a change right after the commit: the check on it fails
        done = self.apply(plan_path, "--no-ledger", env=env)
        self.assertEqual(done.returncode, 5, done.stdout + done.stderr)
        self.assertIn("git still shows changes after the commit", done.stdout)
        self.assertNotIn("Nothing was committed, so there is nothing to undo", done.stdout)
        self.assertIn(f" undo {self.digest_of(plan_path)} --repo ", done.stdout)
        git(root, "checkout", "--", "mod_a.py")  # put the stray line back, as the output says to look at
        undone = self.undo(self.digest_of(plan_path), root)
        self.assertEqual((undone.returncode, undone.stderr), (0, ""), undone.stdout)
        self.assertEqual(tree_files(root), original)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_checkout_that_moves_head_while_a_batch_is_put_back_is_reported_and_not_called_verified(self):
        files = self.standard_files(mod_a={"unused": 2})
        files["tests/test_mod_a.py"] = test_module("mod_a", None, "        self.assertIn('# UNUSED mod_a 0', open('mod_a.py').read())\n")
        root = self.committed_repo(files)
        plan_path, _ = self.plan(root)
        env = self.shim(after_checkout=f'"$real" -C "{root}" commit -q --allow-empty -m "moved during the restore"')
        done = self.apply(plan_path, "--no-ledger", env=env)
        self.assertEqual(done.returncode, 5, done.stdout + done.stderr)
        self.assertIn("HEAD or its tree changed during the restoration", done.stdout)
        self.assertNotIn("restoration was verified", done.stdout)


if __name__ == "__main__":
    unittest.main()
