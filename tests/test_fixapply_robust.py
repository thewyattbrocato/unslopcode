"""Robustness of the apply and undo commands at the edges: a closed standard output, a signal in the ledger note, a killed fix tool, an undo killed between steps.

Real `fixapply.py` processes run against real repositories, as in test_fixapply_safety.py. The oracle is plain git and the file map,
and for a process group the operating system's own process list, never fixapply.py's state or code.
"""
# Assisted-by: Claude Code (agent worker), approved by the project owner
import os
import shlex
import shutil
import signal
import subprocess
import sys
import time
import unittest
from pathlib import Path

from fixapply_support import FIXAPPLY, LEDGER_FILE
from fixapply_support import ApplyCase, fixed, log_lines, status_of, tree_files
from test_fixapply_safety import Running

# git, but the first `hash-object` of the ledger after the note is in it says so (a file) and waits: the moment in which the
# run reads back what it has written, which is when a stop signal used to leave the ledger changed.
SLOW_HASH_OF_NOTED_LEDGER = """#!/bin/sh
real="{real}"
top=""; prev=""; last=""; hashing=""
for word in "$@"; do
  [ "$prev" = "-C" ] && top="$word"
  [ "$word" = "hash-object" ] && hashing=yes
  prev="$word"; last="$word"
done
if [ -n "$hashing" ] && grep -q "fixes applied by fixapply.py" "$top/$last" 2>/dev/null; then
  : > "{flag}"
  sleep 3
fi
exec "$real" "$@"
"""

# git, but a `revert` that has finished kills the command that asked for it, before that command can write anything down.
KILL_AFTER_REVERT = """#!/bin/sh
real="{real}"
for word in "$@"; do
  [ "$word" = "revert" ] && reverting=yes
done
"$real" "$@"
code=$?
[ -n "$reverting" ] && kill -9 $PPID
exit $code
"""


def git_shim(folder: Path, text: str, **values) -> Path:
    folder.mkdir(exist_ok=True)
    real = shutil.which("git", path="/usr/bin:/opt/homebrew/bin:/usr/local/bin") or "/usr/bin/git"
    (folder / "git").write_text(text.format(real=real, **values))
    (folder / "git").chmod(0o755)
    return folder


class ClosedStandardOutput(ApplyCase):
    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_run_whose_standard_output_is_closed_still_finishes_its_batches_and_commits(self):
        root = self.committed_repo(self.standard_files(mod_a={"unused": 2}))
        plan_path, _ = self.plan(root)
        original, before_log = tree_files(root), log_lines(root)
        process = subprocess.Popen([sys.executable, "-B", str(FIXAPPLY), "apply", plan_path, "--yes-apply", "--run-tests", "--no-ledger"],
                                   stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, env=self.apply_env())
        self.addCleanup(process.kill)
        os.read(process.stdout.fileno(), 65536)  # what the command says it is about to run; then nobody reads, so every later print breaks
        process.stdout.close()
        _, stderr = process.communicate(timeout=300)
        self.assertNotIn("Traceback", stderr)
        self.assertNotIn("a file could not be read or written", stderr)
        self.assertEqual(len(log_lines(root)), len(before_log) + 1)  # the batch was committed
        self.assertEqual(status_of(root), "")
        self.assertEqual(tree_files(root)["mod_a.py"][2], fixed(original["mod_a.py"][2]))


class SignalInTheLedgerNote(Running):
    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_stop_signal_while_the_note_is_read_back_leaves_the_ledger_as_it_was_and_the_run_says_so(self):
        root = self.committed_repo(self.standard_files(mod_a={"unused": 2}))
        plan_path, _ = self.plan(root)
        ledger_before = Path(root, LEDGER_FILE).read_bytes()
        before_log, flag = log_lines(root), self.scratch / "note-written"
        env = self.apply_env()
        env["PATH"] = f"{git_shim(self.scratch / 'gitshim', SLOW_HASH_OF_NOTED_LEDGER, flag=flag)}{os.pathsep}{env['PATH']}"
        run = self.start(plan_path, env=env)
        self.wait_for(flag)
        run.send_signal(signal.SIGHUP)
        out, err = run.communicate(timeout=120)
        self.assertEqual(len(log_lines(root)), len(before_log) + 1, out + err)  # the batch, and no ledger commit
        self.assertEqual(status_of(root), "")  # the ledger is not left changed...
        self.assertEqual(Path(root, LEDGER_FILE).read_bytes(), ledger_before)
        self.assertIn("the ledger was put back as it was", out)  # ...and the run says it is back
        self.assertNotIn("Traceback", err)


class FixToolKilledWithTheRun(Running):
    def fix_tool_groups(self):
        """The process groups of the running fake fix tool, from the operating system's process list."""
        listing = subprocess.run(["ps", "-Ao", "pid=,pgid=,command="], capture_output=True, text=True).stdout
        found = []
        for line in listing.splitlines():
            pid, group, command = line.split(None, 2)
            if str(self.bin / "ruff") in command and "--fix" in command:
                found.append(int(group))
        return found

    def wait_until(self, condition, seconds=60):
        for _ in range(seconds * 10):
            if condition():
                return
            time.sleep(0.1)
        self.fail("the condition never held")

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_run_killed_while_the_fix_tool_works_names_the_tools_process_group_to_the_next_run(self):
        root = self.committed_repo(self.standard_files(mod_a={"unused": 2}))
        plan_path, _ = self.plan(root)
        self.behaviour(sleep_after=60)  # the tool edits the file, then keeps running
        run = self.start(plan_path, "--no-ledger")
        self.wait_until(lambda: "# UNUSED mod_a 0" not in Path(root, "mod_a.py").read_text())
        groups = self.fix_tool_groups()
        self.assertEqual(len(groups), 1, groups)
        self.addCleanup(lambda: [os.killpg(group, signal.SIGKILL) for group in groups if self.group_alive(group)])
        os.kill(run.pid, signal.SIGKILL)
        run.communicate(timeout=30)
        self.assertTrue(self.group_alive(groups[0]))  # the kill did not reach the tool: it is still running, in its own group
        done = self.apply(plan_path, "--no-ledger")
        self.assertEqual(done.returncode, 2, done.stdout + done.stderr)
        self.assertIn(f"process group {groups[0]}", done.stderr)
        self.assertIn("fix tool", done.stderr)

    @staticmethod
    def group_alive(group):
        try:
            os.killpg(group, 0)
        except ProcessLookupError:
            return False
        return True


class UndoKilledBetweenSteps(ApplyCase):
    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_the_by_hand_command_after_an_undo_killed_after_a_revert_leaves_out_the_commit_already_reverted(self):
        root = self.committed_repo(self.standard_files(mod_a={"unused": 2}, mod_b={}))
        plan_path, _ = self.plan(root, "--max-sites", "2")
        original, before_log = tree_files(root), log_lines(root)
        done = self.apply(plan_path, "--no-ledger")
        self.assertEqual((done.returncode, done.stderr), (0, ""), done.stdout)
        made = [line.split()[0] for line in log_lines(root)[: len(log_lines(root)) - len(before_log)]]
        self.assertEqual(len(made), 2, made)  # newest first
        env = self.apply_env()
        env["PATH"] = f"{git_shim(self.scratch / 'killshim', KILL_AFTER_REVERT)}{os.pathsep}{env['PATH']}"
        killed = self.undo(self.digest_of(plan_path), root, env=env)
        self.assertEqual(killed.returncode, -9, killed.stdout + killed.stderr)
        self.assertEqual(len(log_lines(root)), len(before_log) + 3)  # one revert commit exists; the state file never heard of it
        again = self.undo(self.digest_of(plan_path), root)
        self.assertEqual(again.returncode, 2, again.stdout + again.stderr)
        self.assertNotIn(made[0][:12], again.stderr)  # the newest batch has its revert already
        self.assertIn(made[1][:12], again.stderr)
        command = shlex.split(again.stderr.split("To revert by hand, newest first:")[1].strip().splitlines()[0])
        by_hand = subprocess.run(command, cwd=root, capture_output=True, text=True, env=self.apply_env())
        self.assertEqual(by_hand.returncode, 0, by_hand.stdout + by_hand.stderr)
        self.assertEqual(tree_files(root), original)  # the command printed puts every file back
        self.assertEqual(status_of(root), "")


if __name__ == "__main__":
    unittest.main()
