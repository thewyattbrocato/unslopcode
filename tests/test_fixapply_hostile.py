"""Hostile plans, hostile file names and a hostile environment: nothing outside the plan's files changes and nothing runs.

A plan is untrusted input. These tests edit a real plan into a malicious one, or give the repository names built to be
read as options, pathspecs, shell words or paths, and check with plain git and the file system what happened: no file
outside the repository changed, no marker file a planted command would write exists, and what did change is exactly what the
oracle expects. Files that are not imported by any test are applied one site at a time (`--site=`), the same machinery.
"""
# Assisted-by: Claude Code (agent worker), approved by the project owner
import shutil
import json
import os
import subprocess
import time
import unittest
from pathlib import Path

from fixapply_support import LEDGER_DIR
from fixapply_support import (ApplyCase, fixed, git, log_lines, module_text, tree_files)
from fixplan_support import hostile_config

ODD_NAMES = ["-dash.py", "--select=X.py", "sp ace.py", "q'uote.py", 'd"q.py', "$(touch pwned).py", "`touch pwned`.py", "semi;colon.py",
             "new\nline.py", "ünï.py", ":(glob)x.py", "a&b.py", "x|y.py", "*.py", "[br].py", "back\\slash.py"]


class MaliciousPlans(ApplyCase):
    def setUp(self):
        super().setUp()
        self.root = self.committed_repo(self.standard_files(mod_a={}, mod_b={}))
        self.plan_path, self.plan_json = self.plan(self.root)
        self.outside = self.scratch / "outside.py"
        self.outside.write_text(module_text("outside"))

    def edited(self, change, name="evil.json"):
        data = json.loads(Path(self.plan_path).read_text())
        change(data)
        path = self.scratch / name
        path.write_text(json.dumps(data))
        return str(path)

    def refuse(self, change):
        before = self.snapshot(self.root)
        done = self.apply(self.edited(change))
        self.assertEqual(done.returncode, 2, done.stdout + done.stderr)
        self.assertEqual(self.fix_commands(), [])
        self.assertEqual(self.outside.read_text(), module_text("outside"))
        self.assert_untouched(self.root, before)
        self.assertFalse((self.scratch / "pwned").exists())
        return done

    @staticmethod
    def rename_file(data, new):
        """The plan's first file under another name; the rest of the plan is untouched, so only that name can be what is refused."""
        batch = data["batches"][0]
        old = batch["files"][0]
        batch["files"] = [new if name == old else name for name in batch["files"]]
        batch["blobs"] = {(new if name == old else name): blob for name, blob in batch["blobs"].items()}
        for site in batch["sites"]:
            if site["file"] == old:
                site["file"] = new

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_path_that_leaves_the_repository_or_is_not_a_plain_path_is_refused(self):
        for bad in ("../outside.py", "/etc/passwd", f"{self.outside}", "a/../../outside.py", "./mod_a.py", "mod_a.py/", "", "x//y.py"):
            with self.subTest(bad):
                done = self.refuse(lambda d, bad=bad: self.rename_file(d, bad))
                self.assertRegex(done.stderr, "plain path|sane length")

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_file_the_tool_does_not_fix_or_a_sensitive_file_is_refused(self):
        for bad, why in (("notes.txt", "is not a file ruff fixes"), ("pyproject.toml", "is not a file ruff fixes"), (".env", "sensitive file"),
                         ("secrets/key.pem", "sensitive file"), (f"{LEDGER_DIR}/rules.py", "folders or a sensitive file"),
                         (".git/hooks/x.py", "folders or a sensitive file")):
            with self.subTest(bad):
                done = self.refuse(lambda d, bad=bad: self.rename_file(d, bad))
                self.assertIn(why, done.stderr)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_tracked_symlink_or_a_file_that_is_not_in_the_index_is_refused(self):
        os.symlink("mod_b.py", Path(self.root, "linked.py"))
        git(self.root, "add", "linked.py")
        git(self.root, "commit", "-q", "-m", "add a link")
        plan_path, _ = self.plan(self.root, name="link.json")
        self.plan_path = plan_path
        for bad in ("linked.py", "missing.py"):
            with self.subTest(bad):
                self.refuse(lambda d, bad=bad: self.rename_file(d, bad))

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_plan_cannot_name_its_own_command_or_options_or_raise_a_cap(self):
        marker = self.scratch / "pwned"
        done = self.apply(self.edited(lambda d: d["batches"][0]["apply"].__setitem__("argv", ["touch", str(marker)])))
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)  # the plan's own copy of the command is never read
        self.assertFalse(marker.exists())
        for change in (lambda d: d["tool"].__setitem__("refs", ["ZZ100", "--unsafe-fixes"]), lambda d: d["tool"].__setitem__("refs", ["-ZZ100"]),
                       lambda d: d["tool"].__setitem__("refs", []), lambda d: d["caps"].__setitem__("max_lines", 10 ** 9),
                       lambda d: d["caps"].__setitem__("max_sites", 101), lambda d: d["batches"][0].__setitem__("number", 7),
                       lambda d: d.__setitem__("rule", "x; touch pwned"), lambda d: d.__setitem__("root", "relative/path"),
                       lambda d: d["tool"].__setitem__("name", "ruff; touch pwned")):
            with self.subTest(change):
                self.setUp()
                self.refuse(change)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_site_count_or_changed_line_count_past_the_plans_own_cap_is_refused(self):
        def pad(data):
            site = data["batches"][0]["sites"][0]
            data["batches"][0]["sites"] += [dict(site, line=site["line"] + 100 + i) for i in range(30)]
        self.refuse(pad)
        self.refuse(lambda d: d["batches"][0]["sites"][0].__setitem__("edits", [[1, 900, 5]]))

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_plan_that_claims_a_blob_the_file_does_not_have_is_refused_before_the_tool_runs(self):
        done = self.refuse(lambda d: d["batches"][0]["blobs"].__setitem__("mod_a.py", "0" * 40))
        self.assertIn("not the file the plan recorded", done.stderr)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_plan_that_adds_a_site_the_tool_does_not_report_is_refused_before_the_tool_fixes_anything(self):
        def extra(data):
            site = dict(data["batches"][0]["sites"][0], line=3)
            data["batches"][0]["sites"].append(site)
        done = self.refuse(extra)
        self.assertIn("safe sites", done.stderr)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_plan_whose_batches_are_not_riskiest_first_is_refused(self):
        root = self.committed_repo(self.standard_files(mod_a={"values": 1, "unused": 1}, mod_b={"unused": 2}, mod_c={"unused": 2}))
        plan_path, plan = self.plan(root, "--max-sites", "2", name="three.json")
        self.assertEqual(len(plan["batches"]), 3)
        self.plan_path = plan_path

        def reverse(data):
            data["batches"].reverse()
            for number, batch in enumerate(data["batches"], 1):
                batch["number"] = number
        done = self.refuse(reverse)
        self.assertIn("riskiest", done.stderr)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_plan_made_deeply_nested_or_huge_is_refused_without_a_crash(self):
        for text in ("[" * 100000, '{"a": ' * 5000, "9" * 100000):
            with self.subTest(text[:12]):
                path = self.scratch / "bomb.json"
                path.write_text(text)
                done = self.apply(str(path))
                self.assertEqual(done.returncode, 2)
                self.assertNotIn("Traceback", done.stderr)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_submodule_or_a_file_inside_one_is_refused(self):
        sub = self.scratch / "subrepo"
        sub.mkdir()
        (sub / "inner.py").write_text(module_text("inner"))
        subprocess.run(["git", "init", "-q", str(sub)], check=True)
        git(sub, "add", "-A")
        git(sub, "commit", "-q", "-m", "inner")
        git(self.root, "-c", "protocol.file.allow=always", "submodule", "add", "-q", str(sub), "vendor_sub")
        git(self.root, "commit", "-q", "-m", "add a submodule")
        plan_path, _ = self.plan(self.root, name="sub.json")
        self.plan_path = plan_path
        for bad in ("vendor_sub/inner.py", "vendor_sub.py"):
            with self.subTest(bad):
                done = self.refuse(lambda d, bad=bad: self.rename_file(d, bad))
                self.assertIn("submodule" if "/" in bad else "not a tracked ordinary file", done.stderr)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    @unittest.skipIf(shutil.which("git-lfs"), "git-lfs is installed, and its own filter then rewrites the files this test builds, so the tree reads as modified")
    def test_an_lfs_file_is_refused_by_its_attribute_and_by_its_pointer(self):
        Path(self.root, ".gitattributes").write_text("mod_b.py filter=lfs diff=lfs merge=lfs -text\n")
        Path(self.root, "pointer.py").write_text("version https://git-lfs.github.com/spec/v1\noid sha256:" + "a" * 64 + "\nsize 5\n# UNUSED p\n")
        git(self.root, "add", "-A")
        git(self.root, "commit", "-q", "-m", "lfs-looking files")
        plan_path, plan = self.plan(self.root, name="lfs.json")
        before = self.snapshot(self.root)
        done = self.apply(plan_path)
        self.assertEqual(done.returncode, 2, done.stdout)
        self.assertIn("filter attribute", done.stderr)
        line = next(s["line"] for s in plan["one_at_a_time"] if s["file"] == "pointer.py")
        done = self.apply(plan_path, f"--site=pointer.py:{line}")
        self.assertEqual(done.returncode, 2, done.stdout)
        self.assertIn("LFS pointer", done.stderr)
        self.assertEqual(self.fix_commands(), [])
        self.assert_untouched(self.root, before)


class HostileEnvironment(ApplyCase):
    def setUp(self):
        super().setUp()
        self.root = self.committed_repo(self.standard_files(mod_a={"unused": 2}, mod_b={}))
        self.plan_path, _ = self.plan(self.root)

    def done(self, env=None):
        done = self.apply(self.plan_path, env=env)
        self.assertEqual((done.returncode, done.stderr), (0, ""), done.stdout)
        return done

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_hooks_never_run_not_even_with_core_hooks_path_set_and_a_hook_that_rewrites_files(self):
        rewrite = "#!/bin/sh\necho ran >> \"$(git rev-parse --git-dir)/hook-ran\"\necho '# hook edit' >> mod_b.py\nexit 1\n"
        for name in ("pre-commit", "commit-msg", "prepare-commit-msg", "post-commit", "post-checkout", "pre-push", "post-merge"):
            self.hook(self.root, name, rewrite)
        other = self.scratch / "hooks"
        other.mkdir()
        for name in ("pre-commit", "post-commit", "post-checkout"):
            (other / name).write_text("#!/bin/sh\ntouch " + str(self.scratch / "other-hook-ran") + "\nexit 1\n")
            (other / name).chmod(0o755)
        git(self.root, "config", "core.hooksPath", str(other))
        before_b = tree_files(self.root)["mod_b.py"][2]
        self.done()
        self.assertFalse((Path(self.root) / ".git" / "hook-ran").exists())
        self.assertFalse((self.scratch / "other-hook-ran").exists())
        self.assertEqual(tree_files(self.root)["mod_b.py"][2], fixed(before_b))  # the fix, and not the hook's extra line

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_git_variables_in_the_callers_environment_cannot_point_it_at_another_repository(self):
        elsewhere = self.scratch / "elsewhere"
        elsewhere.mkdir()
        subprocess.run(["git", "init", "-q", str(elsewhere)], check=True)
        git(elsewhere, "commit", "-q", "--allow-empty", "-m", "elsewhere")
        env = self.apply_env(GIT_DIR=str(elsewhere / ".git"), GIT_WORK_TREE=str(elsewhere), GIT_INDEX_FILE=str(self.scratch / "idx"),
                             GIT_AUTHOR_NAME="Intruder", GIT_COMMITTER_NAME="Intruder", GIT_CONFIG_COUNT="1", GIT_CONFIG_KEY_0="core.hooksPath",
                             GIT_CONFIG_VALUE_0=str(self.scratch / "hooks"))
        before = log_lines(elsewhere)
        self.done(env)
        self.assertEqual(log_lines(elsewhere), before)
        author = git(self.root, "log", "-1", "--format=%an").stdout.decode().strip()
        self.assertEqual(author, "Fixer")  # the identity comes from the user's own config, never from the environment

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_repository_with_file_mode_checking_turned_off_still_sees_a_mode_change(self):
        git(self.root, "config", "core.fileMode", "false")
        self.behaviour(only_for="mod_a.py", noop=True, chmod=[["mod_a.py", 0o755]])  # only the mode changes: git must see it to put it back
        before = tree_files(self.root)
        done = self.apply(self.plan_path)
        self.assertEqual(done.returncode, 4, done.stdout + done.stderr)
        self.assertIn("the file's mode changed from 100644 to 100755", done.stdout)  # git's own view of it, not only the permission bits
        self.assertEqual(tree_files(self.root), before)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_global_ignore_file_of_the_user_keeps_a_file_like_ds_store_from_counting_as_untracked(self):
        (self.home / "ignore").write_text(".DS_Store\n")
        (self.home / ".gitconfig").write_text((self.home / ".gitconfig").read_text() + f"[core]\n\texcludesFile = {self.home / 'ignore'}\n")
        Path(self.root, ".DS_Store").write_bytes(b"\0\0")
        self.done()
        self.assertEqual(Path(self.root, ".DS_Store").read_bytes(), b"\0\0")

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_an_ignore_file_the_repository_names_is_never_read(self):
        (Path(self.root) / "ignore-all").write_text("*\n")
        git(self.root, "add", "ignore-all")
        git(self.root, "commit", "-q", "-m", "an ignore file")
        plan_path, _ = self.plan(self.root, name="again.json")
        hostile_config(self.root, **{"core.excludesFile": str(Path(self.root) / "ignore-all")})
        Path(self.root, "stray.txt").write_text("untracked\n")
        done = self.apply(plan_path)
        self.assertEqual(done.returncode, 2, done.stdout)
        self.assertIn("not clean", done.stderr)


class Files(ApplyCase):
    def one_at_a_time(self, files, *names):
        """A repository with a tested module (so there is a test command) and `files` that no test names; the plan lists their sites one at a time."""
        base = self.standard_files(mod_a={"unused": 0})
        base.update(files)
        root = self.committed_repo(base)
        plan_path, plan = self.plan(root)
        return root, plan_path, plan

    def site_args(self, plan, name):
        sites = sorted(s["line"] for s in plan["one_at_a_time"] if s["file"] == name)
        self.assertTrue(sites, f"the plan lists no site in {name!r}")
        return [f"--site={name}:{line}" for line in sites]

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_file_names_built_to_look_like_options_pathspecs_or_shell_words_are_taken_literally(self):
        files = {name: module_text("odd") for name in ODD_NAMES}
        root, plan_path, plan = self.one_at_a_time(files)
        listed = {s["file"] for s in plan["one_at_a_time"]}
        for name in ODD_NAMES:
            with self.subTest(name):
                self.assertIn(name, listed)
                before = tree_files(root)
                done = self.apply(plan_path, *self.site_args(plan, name), "--no-ledger")
                self.assertEqual((done.returncode, done.stderr), (0, ""), done.stdout)
                after = tree_files(root)
                changed = sorted(n for n in after if after[n] != before.get(n))
                self.assertEqual(changed, [name])
                self.assertEqual(after[name][2], fixed(before[name][2]))
                shown = git(root, "show", "--name-only", "-z", "--format=", "HEAD").stdout.split(b"\0")
                self.assertEqual([os.fsdecode(n) for n in shown if n], [name])
                self.assertEqual(self.fix_commands()[-1][-1], name)
        self.assertFalse(any(p.name.startswith("pwned") for p in Path(root).iterdir()))
        self.assertFalse((Path(root) / "pwned").exists())

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_crlf_and_non_utf8_files_are_fixed_without_touching_any_other_byte(self):
        crlf = module_text("windows", crlf=True).encode()
        binary = module_text("latin").encode().replace(b"# module latin", b"# module caf\xe9 \xff\xfe")
        root, plan_path, plan = self.one_at_a_time({"windows.py": crlf, "latin.py": binary})
        for name, original in (("windows.py", crlf), ("latin.py", binary)):
            done = self.apply(plan_path, *self.site_args(plan, name), "--no-ledger")
            self.assertEqual((done.returncode, done.stderr), (0, ""), done.stdout)
            self.assertEqual(Path(root, name).read_bytes(), fixed(original))
        self.assertIn(b"\r\n", Path(root, "windows.py").read_bytes())
        self.assertNotIn(b"\n", Path(root, "windows.py").read_bytes().replace(b"\r\n", b""))

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_an_executable_file_keeps_its_mode_in_the_file_and_in_the_commit(self):
        root, plan_path, plan = self.one_at_a_time({"tool.py": module_text("tool")})
        os.chmod(Path(root, "tool.py"), 0o755)
        git(root, "commit", "-q", "-am", "make it executable")
        plan_path, plan = self.plan(root, name="exec.json")
        done = self.apply(plan_path, *self.site_args(plan, "tool.py"), "--no-ledger")
        self.assertEqual((done.returncode, done.stderr), (0, ""), done.stdout)
        self.assertEqual(os.stat(Path(root, "tool.py")).st_mode & 0o777, 0o755)
        self.assertTrue(git(root, "ls-tree", "HEAD", "tool.py").stdout.startswith(b"100755"))

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_repository_with_thousands_of_files_applies_in_a_bounded_time(self):
        files = {f"data/{i // 100}/file_{i}.txt": f"{i}\n" for i in range(3000)}
        files.update(self.standard_files(mod_a={"unused": 2}, mod_b={}))
        root = self.committed_repo(files)
        plan_path, plan = self.plan(root)
        started = time.monotonic()
        done = self.apply(plan_path)
        self.assertEqual((done.returncode, done.stderr), (0, ""), done.stdout)
        self.assertLess(time.monotonic() - started, 120)
        self.assertEqual(len(log_lines(root)), 1 + 2)  # the batch and the ledger note


if __name__ == "__main__":
    unittest.main()
