"""Behaviour the first test set did not pin down: the printed undo command, private state files, odd plans, odd histories, abbreviations.

Each test runs the real command against a real repository and compares with plain git, the way the other apply tests do.
"""
# Assisted-by: Claude Code (agent worker), approved by the project owner
import json
import os
import stat
import subprocess
import sys
import unittest
from pathlib import Path

from fixapply_support import FIXAPPLY, LEDGER_FILE, STATE_FOLDER
from fixapply_support import (ApplyCase, git, git_dir_of, log_lines, status_of, test_module, tree_files)
from fixplan_support import build_repo
from test_fixapply_places import GIT_SHIM
import _applyexec


class UndoCommand(ApplyCase):
    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_the_printed_undo_command_runs_verbatim_from_another_folder_in_a_repository_whose_path_has_a_space_and_a_quote(self):
        directory = self.scratch / "sp ace's" / "repo"
        directory.mkdir(parents=True)
        root = str(build_repo(directory, self.standard_files(mod_a={"unused": 2}, mod_b={})))
        plan_path, _ = self.plan(root, "--max-sites", "2")
        original = tree_files(root)
        done = self.apply(plan_path, "--no-ledger")
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        lines = done.stdout.splitlines()
        command = lines[next(i for i, line in enumerate(lines) if line.startswith("Undo everything")) + 1].strip()
        elsewhere = self.scratch / "elsewhere"
        elsewhere.mkdir()
        undone = subprocess.run(["sh", "-c", command], cwd=elsewhere, capture_output=True, text=True, env=self.apply_env())
        self.assertEqual((undone.returncode, undone.stderr), (0, ""), undone.stdout)
        self.assertIn("Verified", undone.stdout)
        after = tree_files(root)
        self.assertEqual({k: v for k, v in after.items() if k != LEDGER_FILE}, {k: v for k, v in original.items() if k != LEDGER_FILE})
        self.assertEqual(status_of(root), "")  # the undo wrote no ledger note, so nothing is left in the tree

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_refused_undo_says_how_to_revert_by_hand_with_the_commits_newest_first(self):
        root = self.committed_repo(self.standard_files(mod_a={"unused": 2}, mod_b={}))
        plan_path, _ = self.plan(root, "--max-sites", "2")
        self.assertEqual(self.apply(plan_path, "--no-ledger").returncode, 0)
        shas = [line.split(" ", 1)[0] for line in log_lines(root)[:2]]
        git(root, "checkout", "-q", "-b", "elsewhere", "HEAD~2")
        before = self.snapshot(root)
        done = self.undo(self.digest_of(plan_path), root)
        self.assertEqual(done.returncode, 2, done.stdout)
        self.assertIn("git revert", done.stderr)
        self.assertLess(done.stderr.index(shas[0][:12]), done.stderr.index(shas[1][:12]))
        self.assertEqual(self.snapshot(root), before)


class UndoRefusals(ApplyCase):
    def applied(self):
        self.root = self.committed_repo(self.standard_files(mod_a={"unused": 2}, mod_b={}))
        self.plan_path, _ = self.plan(self.root, "--max-sites", "2")
        self.assertEqual(self.apply(self.plan_path, "--no-ledger").returncode, 0)
        return self.digest_of(self.plan_path)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_an_uncommitted_edit_in_a_file_the_plan_changed_stops_the_undo_and_says_so(self):
        digest = self.applied()
        Path(self.root, "mod_a.py").write_text(Path(self.root, "mod_a.py").read_text() + "# mine\n")
        before = self.snapshot(self.root)
        done = self.undo(digest, self.root)
        self.assertEqual(done.returncode, 2, done.stdout)
        self.assertIn("uncommitted changes", done.stderr)
        self.assertIn("mod_a.py", done.stderr)
        self.assertEqual(self.snapshot(self.root), before)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_merge_after_the_last_commit_stops_the_undo(self):
        digest = self.applied()
        base = log_lines(self.root)[-1].split(" ", 1)[0]
        git(self.root, "checkout", "-q", "-b", "side", base)
        Path(self.root, "side.txt").write_text("unrelated\n")
        git(self.root, "add", "side.txt")
        git(self.root, "commit", "-q", "-m", "an unrelated commit")
        git(self.root, "checkout", "-q", "-")
        git(self.root, "merge", "-q", "--no-ff", "-m", "merge side", "side")
        before = self.snapshot(self.root)
        done = self.undo(digest, self.root)
        self.assertEqual(done.returncode, 2, done.stdout)
        self.assertIn("merge", done.stderr)
        self.assertEqual(self.snapshot(self.root), before)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_git_revert_that_says_it_worked_and_made_no_commit_is_not_believed(self):
        digest = self.applied()
        folder = self.scratch / "gitshim"
        folder.mkdir()
        import shutil
        real = shutil.which("git", path="/usr/bin:/opt/homebrew/bin:/usr/local/bin") or "/usr/bin/git"
        (folder / "git").write_text(GIT_SHIM.format(real=real, on_commit=":", on_revert="exit 0"))
        (folder / "git").chmod(0o755)
        env = self.apply_env()
        env["PATH"] = f"{folder}{os.pathsep}{env['PATH']}"
        before = self.snapshot(self.root)
        done = self.undo(digest, self.root, env=env)
        self.assertEqual(done.returncode, 5, done.stdout + done.stderr)
        self.assertIn("STOPPED after 0 of 2 reverts", done.stdout)
        self.assertEqual(self.snapshot(self.root), before)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_short_or_ambiguous_plan_hash_is_refused_and_nothing_changes(self):
        digest = self.applied()
        state_folder = git_dir_of(self.root) / STATE_FOLDER
        for name in ("abcdef01" + "0" * 56, "abcdef01" + "1" * 56):
            (state_folder / f"{name}.json").write_text("{}")
        before = self.snapshot(self.root)
        for text in (digest[:7], digest[:1], "abcdef01", "xyz", ""):
            with self.subTest(text):
                done = self.undo(text, self.root)
                self.assertEqual(done.returncode, 2, done.stdout)
                self.assertEqual(self.snapshot(self.root), before)
        self.assertIn("2 plans begin with", self.undo("abcdef01", self.root).stderr)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_state_whose_recorded_tree_is_not_the_commits_tree_is_not_used(self):
        self.applied()
        state_path = git_dir_of(self.root) / STATE_FOLDER / f"{self.digest_of(self.plan_path)}.json"
        state = json.loads(state_path.read_text())
        state["commits"][0]["tree"] = "2" * 40
        state_path.write_text(json.dumps(state))
        before = self.snapshot(self.root)
        done = self.apply(self.plan_path, "--no-ledger")
        self.assertEqual(done.returncode, 2, done.stdout)
        self.assertIn("does not match the commits", done.stderr)
        self.assertEqual(self.snapshot(self.root), before)


class OddPlansAndTrees(ApplyCase):
    def edited_plan(self, root, change, name="edited.json", **plan_args):
        path, plan = self.plan(root, *plan_args.get("args", ()))
        change(plan)
        edited = self.scratch / name
        edited.write_text(json.dumps(plan, indent=1))
        return str(edited)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_file_hidden_from_git_status_with_skip_worktree_counts_as_a_change(self):
        root = self.committed_repo(self.standard_files(mod_a={"unused": 2}, mod_b={}))
        plan_path, _ = self.plan(root)
        git(root, "update-index", "--skip-worktree", "mod_b.py")
        before = self.snapshot(root)
        done = self.apply(plan_path, "--no-ledger")
        self.assertEqual(done.returncode, 2, done.stdout)
        self.assertIn("not clean", done.stderr)
        self.assertIn("mod_b.py", done.stderr)
        self.assertEqual(self.fix_commands(), [])
        self.assertEqual(self.snapshot(root), before)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_batch_with_more_sites_than_the_plans_own_cap_is_refused_before_anything_runs(self):
        root = self.committed_repo(self.standard_files(mod_a={"unused": 2}, mod_b={}))
        plan_path = self.edited_plan(root, lambda plan: plan["caps"].update(max_sites=1), args=("--max-sites", "2"))
        before = self.snapshot(root)
        done = self.apply(plan_path, "--no-ledger")
        self.assertEqual(done.returncode, 2, done.stdout)
        self.assertIn("cannot be used", done.stderr)
        self.assertIn("cap", done.stderr)
        self.assertEqual(self.fix_commands(), [])
        self.assertEqual(self.snapshot(root), before)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_batch_that_lists_a_file_none_of_its_sites_are_in_is_refused_before_anything_runs(self):
        files = self.standard_files(mod_a={"unused": 2})
        files["extra.py"] = "VALUE = 1\n"
        root = self.committed_repo(files)
        plan_path = self.edited_plan(root, lambda plan: plan["batches"][0]["files"].append("extra.py"))
        before = self.snapshot(root)
        done = self.apply(plan_path, "--no-ledger")
        self.assertEqual(done.returncode, 2, done.stdout)
        self.assertIn("cannot be used", done.stderr)
        self.assertIn("not exactly the files of its sites", done.stderr)
        self.assertEqual(self.fix_commands(), [])
        self.assertEqual(self.snapshot(root), before)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_an_abbreviated_confirmation_flag_is_not_a_confirmation(self):
        root = self.committed_repo(self.standard_files(mod_a={"unused": 2}))
        plan_path, _ = self.plan(root)
        before = self.snapshot(root)
        done = self.apply(plan_path, check_flags=("--yes", "--run"))
        self.assertEqual(done.returncode, 2, done.stdout)
        self.assertIn("unrecognized arguments", done.stderr)
        self.assertEqual(self.fix_commands(), [])
        self.assertEqual(self.snapshot(root), before)


class PrivateAndBounded(ApplyCase):
    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_the_state_folder_and_every_file_in_it_are_private_to_the_user(self):
        root = self.committed_repo(self.standard_files(mod_a={"unused": 2}))
        plan_path, _ = self.plan(root)
        old = os.umask(0o022)
        try:
            self.assertEqual(self.apply(plan_path, "--no-ledger").returncode, 0)
        finally:
            os.umask(old)
        folder = git_dir_of(root) / STATE_FOLDER
        self.assertEqual(stat.S_IMODE(folder.stat().st_mode), 0o700)
        names = sorted(p.name for p in folder.iterdir())
        self.assertGreaterEqual(len(names), 3, names)
        for path in folder.iterdir():
            self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o600, path.name)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_neither_the_test_command_nor_the_tool_can_read_the_callers_input(self):
        seen = self.scratch / "stdin-length"
        body = f"        import sys\n        open({str(seen)!r}, 'w').write(str(len(sys.stdin.read())))\n"
        files = self.standard_files(mod_a={"unused": 2})
        files["tests/test_mod_a.py"] = test_module("mod_a", None, body)
        root = self.committed_repo(files)
        plan_path, _ = self.plan(root)
        reader, writer = os.pipe()  # an input that never ends: a program that reads it would wait for ever
        try:
            argv = [sys.executable, "-B", str(FIXAPPLY), "apply", plan_path, "--yes-apply", "--run-tests", "--no-ledger", "--test-timeout", "20"]
            done = subprocess.run(argv, stdin=reader, capture_output=True, text=True, env=self.apply_env(), timeout=200)
        finally:
            os.close(reader)
            os.close(writer)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertEqual(seen.read_text(), "0")


class Permissions(ApplyCase):
    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_batch_that_is_put_back_keeps_the_permission_bits_git_does_not_track(self):
        files = self.standard_files(mod_a={"unused": 2})
        files["tests/test_mod_a.py"] = test_module("mod_a", None, "        self.assertIn('# UNUSED mod_a 0', open('mod_a.py').read())\n")
        root = self.committed_repo(files, modes={"mod_a.py": 0o600})
        plan_path, _ = self.plan(root)
        before = tree_files(root)
        self.assertEqual(before["mod_a.py"][1], 0o600)
        done = self.apply(plan_path, "--no-ledger")
        self.assertEqual(done.returncode, 4, done.stdout + done.stderr)
        self.assertEqual(tree_files(root), before)
        self.assertIn("restoration was verified", done.stdout)


class SplitTestCommand(unittest.TestCase):
    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_recorded_command_is_split_at_and_and_anything_a_shell_would_read_differently_is_refused(self):
        self.assertEqual(_applyexec.split_test_command("python -m unittest && ruff check ."), [["python", "-m", "unittest"], ["ruff", "check", "."]])
        self.assertEqual(_applyexec.split_test_command("npm test -- --run 'a b'"), [["npm", "test", "--", "--run", "a b"]])
        for text in ("FOO=1 python -m unittest", "python -m unittest && FOO=1 pytest", "a; b", "a | b", "a > out", "a & b", "(a)", "a &&", "", "a 'b"):
            with self.subTest(text):
                with self.assertRaises(ValueError):
                    _applyexec.split_test_command(text)


if __name__ == "__main__":
    unittest.main()
