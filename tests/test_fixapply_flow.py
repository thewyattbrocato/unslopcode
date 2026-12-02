"""The apply command on repositories it can fix: what it commits, what it runs, what it prints, and how it is undone.

Every test plans with the real fixplan.py (the fake fix tool in fixapply_support.py), applies with the real fixapply.py on the
command line, and compares the result with plain git and the files themselves: the oracle never reads fixapply.py's state.
"""
# Assisted-by: Claude Code (agent worker), approved by the project owner
import subprocess
import unittest
from pathlib import Path

from fixapply_support import LEDGER_FILE, STATE_FOLDER
from _config import NAME
from fixapply_support import (ApplyCase, RULE, fixed, git, git_dir_of, log_lines, tree_files, tree_of)


def new_commits(root, before_log):
    """The commits made since `before_log`, in the order they were made, as (sha, subject)."""
    return [tuple(line.split(" ", 1)) for line in reversed(log_lines(root)[: len(log_lines(root)) - len(before_log)])]


def files_of(root, sha):
    return git(root, "show", "--name-only", "--format=", sha).stdout.decode().split()


class HappyPath(ApplyCase):
    def three_modules(self):
        files = self.standard_files(mod_a={"values": 1, "unused": 1}, mod_b={"unused": 2}, mod_c={"unused": 2})
        root = self.committed_repo(files)
        return root, *self.plan(root, "--max-sites", "2")

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_one_commit_per_batch_riskiest_first_and_the_tree_is_what_the_oracle_expects(self):
        root, plan_path, plan = self.three_modules()
        self.assertEqual([b["files"] for b in plan["batches"]], [["mod_a.py"], ["mod_b.py"], ["mod_c.py"]])
        before_files, before_log = tree_files(root), log_lines(root)
        done = self.apply(plan_path)
        self.assertEqual((done.returncode, done.stderr), (0, ""), done.stdout)
        made = new_commits(root, before_log)
        self.assertEqual([subject for _, subject in made], [f"{NAME}({RULE}): batch {n} of 3, 2 sites in 1 file" for n in (1, 2, 3)]
                         + [f"{NAME}({RULE}): ledger note, fixes applied by fixapply.py"])  # and the dated note, as the plan's last commit
        self.assertEqual([files_of(root, sha) for sha, _ in made], [["mod_a.py"], ["mod_b.py"], ["mod_c.py"], [LEDGER_FILE]])
        after = tree_files(root)
        for name in ("mod_a.py", "mod_b.py", "mod_c.py"):
            self.assertEqual(after[name][2], fixed(before_files[name][2]), name)
            self.assertEqual(after[name][1], before_files[name][1])
        for name in before_files:
            if name.startswith("tests/"):
                self.assertEqual(after[name], before_files[name], name)
        self.assertEqual(git(root, "status", "--porcelain").stdout, b"")  # the note is committed, so nothing is left in the tree

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_the_fix_is_asked_for_on_the_batch_files_only_with_no_unsafe_fixes_and_never_on_the_whole_repository(self):
        root, plan_path, plan = self.three_modules()
        self.assertEqual(self.apply(plan_path).returncode, 0)
        commands = self.fix_commands()
        self.assertEqual(len(commands), 3)
        for command, name in zip(commands, ("mod_a.py", "mod_b.py", "mod_c.py")):
            self.assertEqual(command[command.index("--") + 1:], [name])
            self.assertIn("--isolated", command)
            self.assertIn("--no-unsafe-fixes", command)
            self.assertNotIn("--unsafe-fixes", command)
            self.assertNotIn(".", command)
            self.assertEqual(command[command.index("--select") + 1], "ZZ100")

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_the_tests_run_once_before_everything_and_once_after_each_batch(self):
        root, plan_path, _ = self.three_modules()
        self.assertEqual(self.apply(plan_path).returncode, 0)
        self.assertEqual(self.runs_logged(), 1 + 3)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_the_summary_leads_with_the_commit_count_then_the_one_undo_command_then_the_sites_the_hint_alone_vouches_for(self):
        root, plan_path, plan = self.three_modules()
        done = self.apply(plan_path)
        lines = done.stdout.splitlines()
        start = next(i for i, line in enumerate(lines) if line.startswith("fixapply: "))
        self.assertTrue(lines[start].startswith(f"fixapply: 4 commits made for {RULE}"), lines[start])
        self.assertIn("3 fixes and 1 ledger note", lines[start])
        digest = self.digest_of(plan_path)
        self.assertIn(f" undo {digest} --repo ", lines[start + 2])
        self.assertIn("only by the plan's file-name and import hint", lines[start + 3 + 1 - 1] + "\n".join(lines[start + 3:start + 6]))
        for site in (s for b in plan["batches"] for s in b["sites"]):
            self.assertIn(f"{site['file']}:{site['line']}", done.stdout)
        self.assertIn("not proof", done.stdout)
        self.assertNotIn("Traceback", done.stdout + done.stderr)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_nothing_is_pushed_and_no_hook_runs(self):
        root, plan_path, _ = self.three_modules()
        remote = self.scratch / "remote.git"
        subprocess.run(["git", "init", "-q", "--bare", str(remote)], check=True)
        git(root, "remote", "add", "origin", str(remote))
        marks = [self.hook(root, name) for name in ("pre-commit", "commit-msg", "post-commit", "prepare-commit-msg", "post-checkout")]
        git(root, "config", "core.hooksPath", str(Path(root) / ".git" / "hooks"))
        self.assertEqual(self.apply(plan_path).returncode, 0)
        self.assertFalse(marks[0].exists(), "a hook ran")
        refs = subprocess.run(["git", "-C", str(remote), "for-each-ref"], capture_output=True, text=True).stdout
        self.assertEqual(refs, "")

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_the_state_file_lists_exactly_the_commits_git_has_and_the_report_holds_the_test_output(self):
        root, plan_path, _ = self.three_modules()
        self.assertEqual(self.apply(plan_path).returncode, 0)
        state = self.state_of(root, plan_path)
        self.assertEqual([c["commit"] for c in state["commits"]], [sha for sha, _ in reversed(list(map(lambda l: l.split(" ", 1), log_lines(root)[:4])))])
        report = (git_dir_of(root) / STATE_FOLDER / f"{self.digest_of(plan_path)}.report.txt").read_text()
        self.assertIn("baseline tests", report)
        self.assertIn("batch 3 of 3 tests after", report)


class Undo(ApplyCase):
    def applied(self, **modules):
        files = self.standard_files(**(modules or {"mod_a": {"values": 1, "unused": 1}, "mod_b": {}}))
        root = self.committed_repo(files)
        plan_path, plan = self.plan(root, "--max-sites", "2")
        self.original = {"files": tree_files(root), "tree": tree_of(root), "log": log_lines(root)}
        self.assertEqual(self.apply(plan_path).returncode, 0)
        return root, plan_path

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_undo_reverts_every_commit_newest_first_and_restores_the_exact_tree_without_rewriting_history(self):
        root, plan_path = self.applied()
        done = self.undo(self.digest_of(plan_path), root)
        self.assertEqual((done.returncode, done.stderr), (0, ""), done.stdout)
        restored = tree_files(root)
        for name, value in self.original["files"].items():
            if name != LEDGER_FILE:
                self.assertEqual(restored[name], value, name)
        self.assertNotEqual(restored[LEDGER_FILE], self.original["files"][LEDGER_FILE])  # the ledger keeps the note: it is a record, not a fix
        log = log_lines(root)
        self.assertEqual(log[-len(self.original["log"]):], self.original["log"])  # the earlier history is still there, unchanged
        reverts = log[: len(log) - len(self.original["log"])]
        self.assertEqual(len(reverts), 3 + 2)  # two batches and the ledger note, and a revert of each batch
        self.assertIn("Revert", reverts[0])
        self.assertIn("batch 1 of 2", reverts[0])  # newest first: the last revert undoes the first batch
        self.assertIn("Revert", reverts[1])
        self.assertIn("batch 2 of 2", reverts[1])
        self.assertIn("ledger note", reverts[2])  # the note's own commit is still the newest of the plan's, not reverted
        self.assertNotIn("Revert", reverts[2])
        self.assertIn("Verified", done.stdout)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_undo_refuses_when_head_is_on_another_line_of_history_and_changes_nothing(self):
        root, plan_path = self.applied()
        git(root, "checkout", "-q", "-b", "elsewhere", self.original["log"][0].split(" ")[0])
        Path(root, "other.py").write_text("X = 1\n")
        git(root, "add", "other.py")
        git(root, "commit", "-q", "-m", "work on another branch")
        before = self.snapshot(root)
        done = self.undo(self.digest_of(plan_path), root)
        self.assertEqual(done.returncode, 2, done.stdout)
        self.assertIn("does not come after", done.stderr)
        self.assertEqual(self.snapshot(root), before)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_undo_works_with_a_hash_prefix_and_a_dry_run_changes_nothing(self):
        root, plan_path = self.applied()
        before = self.snapshot(root)
        done = self.undo(self.digest_of(plan_path)[:10], root, "--dry-run")
        self.assertEqual((done.returncode, done.stderr), (0, ""))
        self.assertIn("would revert 2 commits", done.stdout)
        self.assertEqual(self.snapshot(root), before)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_undo_refuses_when_head_moved_to_a_commit_that_touches_the_same_files_and_changes_nothing(self):
        root, plan_path = self.applied()
        Path(root, "mod_a.py").write_text(Path(root, "mod_a.py").read_text() + "# later work\n")
        git(root, "commit", "-q", "-am", "later work on the same file")
        before = self.snapshot(root)
        done = self.undo(self.digest_of(plan_path), root)
        self.assertEqual(done.returncode, 2)
        self.assertIn("mod_a.py", done.stderr)
        self.assertEqual(self.snapshot(root), before)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_undo_after_later_commits_that_touch_other_files_reverts_the_plans_files_exactly(self):
        root, plan_path = self.applied()
        Path(root, "unrelated.py").write_text("X = 1\n")
        git(root, "add", "unrelated.py")
        git(root, "commit", "-q", "-m", "unrelated work")
        done = self.undo(self.digest_of(plan_path), root)
        self.assertEqual((done.returncode, done.stderr), (0, ""), done.stdout)
        restored = tree_files(root)
        for name in ("mod_a.py", "mod_b.py"):
            self.assertEqual(restored[name], self.original["files"][name], name)
        self.assertEqual(restored["unrelated.py"][2], b"X = 1\n")

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_second_undo_has_nothing_to_undo(self):
        root, plan_path = self.applied()
        self.assertEqual(self.undo(self.digest_of(plan_path), root).returncode, 0)
        before = self.snapshot(root)
        done = self.undo(self.digest_of(plan_path), root)
        self.assertEqual(done.returncode, 2)
        self.assertIn("already undone", done.stderr)
        self.assertEqual(self.snapshot(root), before)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_undo_refuses_staged_changes_a_detached_head_an_unknown_hash_and_a_bad_hash(self):
        root, plan_path = self.applied()
        digest = self.digest_of(plan_path)
        self.assertEqual(self.undo("zz", root).returncode, 2)
        self.assertEqual(self.undo("0" * 16, root).returncode, 2)
        Path(root, "staged.py").write_text("Y = 1\n")
        git(root, "add", "staged.py")
        before = self.snapshot(root)
        done = self.undo(digest, root)
        self.assertEqual(done.returncode, 2)
        self.assertIn("staged", done.stderr)
        self.assertEqual(self.snapshot(root), before)
        git(root, "reset", "-q")
        Path(root, "staged.py").unlink()
        git(root, "checkout", "-q", "--detach")
        before = self.snapshot(root)
        done = self.undo(digest, root)
        self.assertEqual(done.returncode, 2)
        self.assertIn("detached", done.stderr)
        self.assertEqual(self.snapshot(root), before)


if __name__ == "__main__":
    unittest.main()
