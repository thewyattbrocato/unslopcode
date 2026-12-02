"""The plan never changes the repository and never runs anything from it, even on a hostile one.

The repository below has odd file names (spaces, a dash, a newline, an escape sequence, a command substitution), a
symlink out of the repository, a read-only file, and files that would write a marker if anything ran them: a conftest,
a setup script, a test, an eslint config, a package script. A hash of every path under it (the .git folder too, with
modes and modification times) is taken before and after each run.
"""
# Assisted-by: Claude Code (agent worker), approved by the project owner
import os
import stat
import subprocess
import unittest
from pathlib import Path

from fixplan_support import FIXPLAN, FixCase, delete_lines, git, hash_tree, hostile_config, ruff_item

ODD_NAMES = ["my file (1).py", "-dash.py", "new\nline.py", "esc\x1b[31mred.py", "$(touch PWNED).py", "tab\there.py", "ünï.py"]


class Hostile(FixCase):
    def build(self, dirty=False):
        marker = self.scratch / "MARKER"
        self.marker = marker
        runs = f"import pathlib\npathlib.Path({str(marker)!r}).write_text('ran')\n"
        files = {
            "src/shop/cart.py": "import os\nimport sys\n", "tests/test_cart.py": runs + "from shop.cart import total\n",
            "conftest.py": runs, "setup.py": runs, "sitecustomize.py": runs, "src/shop/frozen.py": "import os\n",
            "eslint.config.js": f"require('fs').writeFileSync({str(marker)!r}, 'ran');\nmodule.exports = [];\n",
            "package.json": '{"name":"x","scripts":{"prepare":"touch ' + str(marker) + '","pretest":"touch ' + str(marker) + '"}}\n',
            "pyproject.toml": "[project]\nname = 'shop'\nversion = '1'\n",
            "tests/test_frozen.py": "from shop.frozen import X\n",
        }
        for name in ODD_NAMES:
            files[f"src/shop/{name}"] = "import os\n"
            files[f"tests/test_{name}"] = "x = 1\n"
        outside = self.scratch / "outside.py"
        outside.write_text("import os\n")
        root = self.repo(files, symlinks={"src/shop/link.py": str(outside)}, modes={"src/shop/frozen.py": 0o444})
        hostile_config(root, **{"core.fsmonitor": f"touch {marker}", "core.pager": f"touch {marker}",
                                "diff.external": f"touch {marker}", "core.sshCommand": f"touch {marker}"})
        if dirty:
            Path(root, "src/shop/cart.py").write_text("import os\nimport sys\n# edited\n")
        return root

    def diagnostics(self, root):
        paths = ["src/shop/cart.py", "src/shop/frozen.py", "src/shop/link.py"] + [f"src/shop/{n}" for n in ODD_NAMES]
        return [ruff_item(root, p, "F401", 1, fix=delete_lines(1)) for p in paths]

    def plan(self, root, *args, **kwargs):
        self.shim("ruff", self.diagnostics(root))
        checks = self.checks_file({"id": "rule-x-001", "method": "ruff", "ref": "F401"})
        return self.run_plan(root, *args, checks=checks, **kwargs)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_planning_a_hostile_repository_changes_nothing_in_it_and_runs_nothing_of_it(self):
        root = self.build()
        before = hash_tree(root)
        code, out, err, plan = self.plan(root)
        self.assertEqual(code, 0, err)
        self.assertEqual(hash_tree(root), before)
        self.assertFalse(self.marker.exists(), "something from the repository ran")
        self.assertTrue(plan["batches"])
        self.assertEqual(plan["working_tree"]["clean"], True)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_every_run_mode_leaves_the_hostile_tree_as_it_was(self):
        root = self.build()
        before = hash_tree(root)
        for args in (["--max-sites", "1"], ["--max-lines", "1"], ["--scope", "src"], ["--allow-dirty"], ["--allow-repo-code"]):
            with self.subTest(args):
                self.plan(root, *args, plan_name="p.json")
                self.assertEqual(hash_tree(root), before)
        self.assertFalse(self.marker.exists())

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_read_only_file_and_a_symlink_are_not_batched_and_stay_as_they_were(self):
        root = self.build()
        code, out, err, plan = self.plan(root)
        batched = {s["file"] for b in plan["batches"] for s in b["sites"]}
        self.assertNotIn("src/shop/frozen.py", batched)
        self.assertNotIn("src/shop/link.py", batched)
        why = {s["file"]: s["why"] for s in plan["manual"]}
        self.assertIn("read-only", why["src/shop/frozen.py"])
        self.assertEqual(stat.S_IMODE(os.stat(Path(root, "src/shop/frozen.py")).st_mode), 0o444)
        self.assertTrue(os.path.islink(Path(root, "src/shop/link.py")))

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_odd_file_names_are_planned_and_printed_without_raw_control_characters(self):
        root = self.build()
        code, out, err, plan = self.plan(root)
        names = {s["file"] for s in plan["one_at_a_time"]} | {s["file"] for b in plan["batches"] for s in b["sites"]}
        self.assertIn("new\nline.py", {n.rsplit("/", 1)[1] for n in names})
        self.assertNotIn("\x1b", out)
        self.assertNotIn("\x1b", err)
        self.assertIn("\\x1b", out)
        for line in out.splitlines():
            self.assertTrue(all(c.isprintable() or c in " \t" for c in line), repr(line))
        self.assertIn("'src/shop/$(touch PWNED).py'", "".join(b["apply"]["shell"] for b in plan["batches"]) + plan["batches"][0]["revert_uncommitted"]
                      + "".join(b["revert_uncommitted"] for b in plan["batches"]))

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_dirty_working_tree_is_reported_and_refused_unless_told(self):
        root = self.build(dirty=True)
        before = hash_tree(root)
        code, out, err, plan = self.plan(root)
        self.assertEqual(code, 2)
        self.assertIsNone(plan)
        self.assertIn("src/shop/cart.py", err)
        self.assertIn("not clean", err)
        self.assertEqual(out, "")
        self.assertEqual(hash_tree(root), before)
        code, out, err, plan = self.plan(root, "--allow-dirty")
        self.assertEqual(code, 0, err)
        self.assertEqual(hash_tree(root), before)
        self.assertEqual(plan["working_tree"]["dirty"], ["src/shop/cart.py"])
        self.assertIn("the working tree is not clean", plan["f2_blockers"])
        cart = [s for s in plan["manual"] if s["file"] == "src/shop/cart.py"]
        self.assertEqual([s["why"] for s in cart], ["the file has uncommitted changes"])
        self.assertIn("NOT CLEAN", out)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_staged_change_and_a_deleted_file_also_make_the_tree_dirty(self):
        for how in ("staged", "deleted"):
            with self.subTest(how):
                root = self.build()
                if how == "staged":
                    Path(root, "src/shop/cart.py").write_text("import os\n")
                    git(root, "add", "src/shop/cart.py")
                else:
                    os.remove(Path(root, "src/shop/cart.py"))
                code, out, err, plan = self.plan(root)
                self.assertEqual(code, 2, err)
                self.assertIn("cart.py", err)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_flag_that_hides_changes_from_git_status_is_treated_as_dirty(self):
        for flag in ("--assume-unchanged", "--skip-worktree"):
            with self.subTest(flag):
                root = self.build()
                git(root, "update-index", flag, "src/shop/cart.py")
                Path(root, "src/shop/cart.py").write_text("import os\nimport sys\n# hidden edit\n")
                # git itself reports no change
                self.assertEqual(git(root, "status", "--porcelain").stdout, b"")
                code, out, err, plan = self.plan(root)
                self.assertEqual(code, 2, err)
                self.assertIn("cart.py", err)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_untracked_files_are_counted_but_do_not_block_the_plan(self):
        root = self.build()
        Path(root, "scratch.txt").write_text("x\n")
        code, out, err, plan = self.plan(root)
        self.assertEqual(code, 0, err)
        self.assertEqual(plan["working_tree"]["untracked"], 1)
        self.assertTrue(plan["working_tree"]["clean"])

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_git_clean_filter_in_the_repository_config_is_refused_and_never_run(self):
        root = self.build()
        Path(root, ".gitattributes").write_text("*.py filter=evil\n")
        git(root, "add", ".gitattributes")
        git(root, "commit", "-q", "-m", "attrs")
        hostile_config(root, **{"filter.evil.clean": f"touch {self.marker}; cat"})
        os.utime(Path(root, "src/shop/cart.py"))  # make git compare the content, which is when a clean filter runs
        code, out, err, plan = self.plan(root)
        self.assertEqual(code, 2, err)
        self.assertIn("filter.evil.clean", err)
        self.assertFalse(self.marker.exists(), "git ran the repository's filter")

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_the_git_lfs_filter_is_not_a_hazard(self):
        root = self.build()
        hostile_config(root, **{"filter.lfs.clean": "git-lfs clean -- %f"})
        code, out, err, plan = self.plan(root)
        self.assertEqual(code, 0, err)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_the_plan_file_may_not_be_written_inside_the_repository(self):
        root = self.build()
        before = hash_tree(root)
        self.shim("ruff", self.diagnostics(root))
        checks = self.checks_file({"id": "rule-x-001", "method": "ruff", "ref": "F401"})
        os.symlink(Path(root, "src"), self.scratch / "linkdir")
        for target in (f"{root}/plan.json", f"{root}/src/shop/plan.json", str(self.scratch / "linkdir" / "plan.json"),
                       f"{root}/../{Path(root).name}/plan.json"):
            with self.subTest(target):
                env = dict(os.environ, PATH=f"{self.bin}{os.pathsep}{os.environ['PATH']}")
                done = subprocess.run(
                    [os.sys.executable, "-B", str(FIXPLAN), root,
                     "--rule", "rule-x-001", "--checks", checks, "--json", target, "--allow-unrecorded"],
                    capture_output=True, text=True, env=env)
                self.assertEqual(done.returncode, 2, done.stderr)
                self.assertIn("inside the repository", done.stderr)
                self.assertEqual(hash_tree(root), before)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_plan_file_that_is_a_symlink_into_the_repository_is_refused_and_the_target_kept(self):
        root = self.build()
        before = hash_tree(root)
        victim = Path(root, "src/shop/cart.py")
        link = self.scratch / "plan.json"
        os.symlink(victim, link)
        self.shim("ruff", self.diagnostics(root))
        checks = self.checks_file({"id": "rule-x-001", "method": "ruff", "ref": "F401"})
        env = dict(os.environ, PATH=f"{self.bin}{os.pathsep}{os.environ['PATH']}")
        done = subprocess.run(
            [os.sys.executable, "-B", str(FIXPLAN), root,
             "--rule", "rule-x-001", "--checks", checks, "--json", str(link), "--allow-unrecorded"],
            capture_output=True, text=True, env=env)
        self.assertEqual(done.returncode, 2, done.stderr)
        self.assertEqual(hash_tree(root), before)
        self.assertEqual(victim.read_text(), "import os\nimport sys\n")

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_directory_that_is_not_a_git_repository_is_refused(self):
        folder = self.scratch / "plain"
        folder.mkdir()
        (folder / "a.py").write_text("import os\n")
        self.shim("ruff", [])
        checks = self.checks_file({"id": "rule-x-001", "method": "ruff", "ref": "F401"})
        code, out, err, plan = self.run_plan(str(folder), checks=checks)
        self.assertEqual(code, 2)
        self.assertIsNone(plan)
        self.assertEqual(list(folder.iterdir()), [folder / "a.py"])

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_repository_with_no_commit_is_refused(self):
        root = self.repo({"a.py": "import os\n"}, commit=False)
        self.shim("ruff", [])
        checks = self.checks_file({"id": "rule-x-001", "method": "ruff", "ref": "F401"})
        code, out, err, plan = self.run_plan(root, checks=checks)
        self.assertEqual(code, 2)
        self.assertIn("no commit", err)


if __name__ == "__main__":
    unittest.main()
