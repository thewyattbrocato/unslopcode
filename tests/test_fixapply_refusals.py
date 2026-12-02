"""Everything the apply command refuses to do, and that a refusal changes nothing.

A refusal comes before any write: the working tree, HEAD, its tree, the log and git's own status are compared with plain git
before and after, the fix tool is not asked to fix anything, the tests are not run, and git's state folder holds nothing.
"""
# Assisted-by: Claude Code (agent worker), approved by the project owner
import json
import shutil
import subprocess
import unittest
from pathlib import Path

from fixapply_support import LEDGER_DIR, STATE_FOLDER
from fixapply_support import ApplyCase, git, git_dir_of, module_text, test_module
from fixplan_support import hostile_config


class Refusals(ApplyCase):
    def setUp(self):
        super().setUp()
        self.root = self.committed_repo(self.standard_files(mod_a={}, mod_b={}))
        self.plan_path, self.plan_json = self.plan(self.root)

    def refused(self, done, text, code=2):
        self.assertEqual(done.returncode, code, done.stdout + done.stderr)
        self.assertIn(text, done.stderr)
        self.assertEqual(self.fix_commands(), [], "the fix tool was asked to fix something")
        self.assertFalse((git_dir_of(self.root) / STATE_FOLDER).exists(), "a refusal left a state folder")

    def rewrite_plan(self, change, name="edited.json"):
        data = json.loads(Path(self.plan_path).read_text())
        change(data)
        path = self.scratch / name
        path.write_text(json.dumps(data))
        return str(path)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_without_both_confirmation_flags_it_prints_the_exact_test_command_and_changes_nothing(self):
        before = self.snapshot(self.root)
        for flags in ((), ("--yes-apply",), ("--run-tests",)):
            with self.subTest(flags=flags):
                done = self.apply(self.plan_path, flags=True, check_flags=flags)
                self.refused(done, "--yes-apply")
                self.assertIn(self.plan_json["tests"]["command"], done.stdout)
                self.assertEqual(self.runs_logged(), 0)
        self.assert_untouched(self.root, before)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_dirty_tracked_file_staged_or_not_and_an_untracked_file_are_refused_and_nothing_is_stashed_or_cleaned(self):
        for label, change in (("unstaged", lambda: Path(self.root, "mod_a.py").write_text("# edited\n")),
                              ("staged", lambda: (Path(self.root, "mod_b.py").write_text("# edited\n"), git(self.root, "add", "mod_b.py"))),
                              ("untracked", lambda: Path(self.root, "notes.txt").write_text("mine\n"))):
            with self.subTest(label):
                change()
                before = self.snapshot(self.root)
                done = self.apply(self.plan_path)
                self.refused(done, "not clean")
                self.assert_untouched(self.root, before)
                self.assertEqual(git(self.root, "stash", "list").stdout, b"")
                git(self.root, "reset", "-q", "--hard")
                git(self.root, "clean", "-qfd")
        self.assertEqual(self.runs_logged(), 0)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_detached_head_and_a_half_finished_merge_rebase_cherry_pick_or_revert_are_refused(self):
        git(self.root, "checkout", "-q", "--detach")
        before = self.snapshot(self.root)
        self.refused(self.apply(self.plan_path), "detached")
        self.assert_untouched(self.root, before)
        git(self.root, "checkout", "-q", "-")
        for name in ("MERGE_HEAD", "CHERRY_PICK_HEAD", "REVERT_HEAD"):
            with self.subTest(name):
                marker = git_dir_of(self.root) / name
                marker.write_text(subprocess.run(["git", "-C", self.root, "rev-parse", "HEAD"], capture_output=True, text=True).stdout)
                self.refused(self.apply(self.plan_path), name)
                marker.unlink()
        folder = git_dir_of(self.root) / "rebase-merge"
        folder.mkdir()
        self.refused(self.apply(self.plan_path), "rebase-merge")
        folder.rmdir()
        self.assertEqual(self.runs_logged(), 0)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_plan_whose_commit_or_tree_is_not_the_repositorys_now_is_stale(self):
        edited = self.rewrite_plan(lambda d: d["base"].__setitem__("tree", "0" * 40))
        self.refused(self.apply(edited), "stale")
        edited = self.rewrite_plan(lambda d: d["base"].__setitem__("head", "1" * 40), "edited2.json")
        self.refused(self.apply(edited), "stale")
        Path(self.root, "other.py").write_text("Z = 1\n")
        git(self.root, "add", "other.py")
        git(self.root, "commit", "-q", "-m", "a new commit after the plan")
        self.refused(self.apply(self.plan_path), "stale")
        self.assertEqual(self.runs_logged(), 0)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_test_command_that_is_not_the_one_the_plan_recorded_is_refused_and_never_run(self):
        marker = self.scratch / "ran"
        for command in (f"touch {marker}", "python -m pytest -q"):
            with self.subTest(command):
                edited = self.rewrite_plan(lambda d: d["tests"].__setitem__("command", command))
                self.refused(self.apply(edited), "test command")
                self.assertFalse(marker.exists())
        edited = self.rewrite_plan(lambda d: d["tests"].__setitem__("command", d["tests"]["command"] + " ; touch " + str(marker)), "edited3.json")
        self.refused(self.apply(edited), "shell syntax")
        self.assertFalse(marker.exists())

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_baseline_that_is_already_red_refuses_and_nothing_is_attributed_to_the_fix(self):
        Path(self.root, "tests", "test_mod_a.py").write_text(test_module("mod_a", str(self.test_log), "        self.fail('red already')\n"))
        git(self.root, "commit", "-q", "-am", "make the baseline red")
        plan_path, _ = self.plan(self.root, name="red.json")
        before = self.snapshot(self.root)
        done = self.apply(plan_path)
        self.assertEqual(done.returncode, 2, done.stdout + done.stderr)
        self.assertIn("baseline", done.stderr)
        self.assertEqual(self.fix_commands(), [])
        self.assert_untouched(self.root, before)
        self.assertEqual(self.runs_logged(), 1)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_plan_with_no_batchable_site_is_refused(self):
        files = self.standard_files(mod_a={"unused": 0})
        files["solo.py"] = module_text("solo")  # no test imports or names it, so its sites are one at a time
        root = self.committed_repo(files)
        plan_path, plan = self.plan(root, name="none.json")
        self.assertEqual(plan["batches"], [])
        done = self.apply(plan_path)
        self.assertEqual(done.returncode, 2)
        self.assertIn("no batchable site", done.stderr)
        self.assertEqual(self.fix_commands(), [])

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_missing_committer_identity_is_refused_before_anything_is_written(self):
        (self.home / ".gitconfig").unlink()
        done = self.apply(self.plan_path)
        self.refused(done, "user.name")
        self.assertEqual(self.runs_logged(), 0)
        git(self.root, "config", "user.name", "Local Name")
        done = self.apply(self.plan_path)
        self.refused(done, "user.email")

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_repository_config_that_names_a_filter_or_a_merge_driver_is_refused_and_the_program_never_runs(self):
        marker = self.scratch / "filter-ran"
        for key in ("filter.evil.clean", "merge.evil.driver"):
            with self.subTest(key):
                hostile_config(self.root, **{key: f"touch {marker}"})
                self.refused(self.apply(self.plan_path), key)
                self.assertFalse(marker.exists())
                text = (Path(self.root) / ".git" / "config").read_text()
                (Path(self.root) / ".git" / "config").write_text(text[: text.index("[" + key.split(".")[0])])

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_tool_that_is_not_the_one_the_plan_used_is_refused(self):
        (self.bin / "ruff.version").write_text("ruff 1.2.3")
        self.refused(self.apply(self.plan_path), "make a new plan")

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_plan_that_lists_blockers_or_names_a_tool_this_command_does_not_apply_is_refused(self):
        self.refused(self.apply(self.rewrite_plan(lambda d: d.__setitem__("f2_blockers", ["the rule is proposed, not accepted"]))), "blockers")
        self.refused(self.apply(self.rewrite_plan(lambda d: d["tool"].__setitem__("name", "ast-grep"), "e2.json")), "ast-grep")
        self.refused(self.apply(self.rewrite_plan(lambda d: d["tool"].__setitem__("name", "script"), "e3.json")), "no fix")

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_rule_the_ledger_no_longer_holds_as_accepted_is_refused(self):
        ledger = Path(self.root, LEDGER_DIR, "rules.yaml")
        ledger.write_text(ledger.read_text().replace("status: accepted", "status: proposed"))
        git(self.root, "commit", "-q", "-am", "the rule is no longer accepted")
        plan_path, plan = self.plan(self.root, "--allow-unrecorded", name="unrecorded.json")
        self.assertTrue(plan["f2_blockers"])
        self.refused(self.apply(plan_path), "blockers")

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_folder_that_is_not_a_git_repository_is_refused(self):
        shutil.rmtree(Path(self.root) / ".git")
        done = self.apply(self.plan_path)
        self.assertEqual(done.returncode, 2)
        self.assertIn("not a git repository", done.stderr)
        self.assertEqual(self.fix_commands(), [])

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_plan_that_is_not_a_plan_is_refused(self):
        for text in ("", "[]", "not json", '{"kind": "batch-plan"}', "NaN"):
            with self.subTest(text):
                path = self.scratch / "bad.json"
                path.write_text(text)
                done = self.apply(str(path))
                self.assertEqual(done.returncode, 2)
                self.assertIn("plan", done.stderr)
                self.assertNotIn("Traceback", done.stderr)
        done = self.apply(str(self.scratch / "missing.json"))
        self.assertEqual(done.returncode, 2)


if __name__ == "__main__":
    unittest.main()
