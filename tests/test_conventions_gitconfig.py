"""conventions.py against git configuration it does not control: diff and log settings, files a config names, protocols,
and the letter case of --scope.

Every expected number is planted by the test in a real repository; the oracle is never the script's own output.

# Assisted-by: Claude Code (agent worker), approved by the project owner
"""
import os
import subprocess
import sys
import time
import unittest
from pathlib import Path
from unittest import mock

from convrepo import CONVENTIONS, ConventionCase, module, run_conventions, tree_hashes

import miniyaml  # noqa: E402  (convrepo puts the skill's scripts on sys.path)

FN = "py-conv-function-case-001"
PLANTED = {"following": 2, "breaking": 0, "in_window": 2, "substantial": 2, "practice_commits": 10}


class Repository(ConventionCase):
    def ten_commits(self, extra=None):
        """Ten commits by ann and bo, each adding 3 snake_case defs: 30 sites in 10 files, every commit carries it."""
        repo = self.repo()
        for index in range(10):
            files = {f"a/m{index}.py": module(3, 0, f"m{index}")}
            if index == 0 and extra:
                files.update(extra)
            repo.commit("ann" if index % 2 else "bo", files)
        return repo

    def planted_result(self, repo, *args, env=None):
        data = self.conv(repo.dir, *args, env=env)
        result = self.practice(data, FN)
        self.assertEqual(data["history"]["commits_scanned"], 10)
        self.assertEqual(result["sites"]["total"], 30)
        self.assertEqual(result["authors"], PLANTED)
        self.assertEqual(result["trend"]["older"]["sites"] + result["trend"]["newer"]["sites"], 30)
        return result


class DiffAndLogSettings(Repository):
    def test_diff_and_log_settings_in_the_repository_do_not_change_what_is_counted(self):
        for key, value in (("diff.dstPrefix", "y/"), ("diff.srcPrefix", "x/"), ("diff.noprefix", "true"),
                           ("diff.mnemonicPrefix", "true"), ("log.showRoot", "false")):
            repo = self.ten_commits()
            repo.git("config", key, value)
            with self.subTest(setting=key):
                self.assertTrue(self.planted_result(repo)["proposed"])

    def test_a_gitattributes_that_marks_python_files_binary_or_undiffable_does_not_hide_their_text(self):
        for attributes in ("*.py -diff\n", "*.py binary\n"):
            repo = self.ten_commits(extra={".gitattributes": attributes})
            with self.subTest(attributes=attributes.strip()):
                self.assertTrue(self.planted_result(repo)["proposed"])


class FilesAConfigNames(Repository):
    """A config can name a file that blocks a read (a pipe) or never ends. None of it may stall the scan."""

    def release_when_done(self, pipe: Path) -> None:
        def release():
            try:
                os.close(os.open(pipe, os.O_RDWR | os.O_NONBLOCK))  # lets a reader stuck in open() go
            except OSError:
                pass
        self.addCleanup(release)

    def blocked_by(self, key: str):
        repo = self.ten_commits(extra={".gitattributes": "*.min.css linguist-generated\n"})
        pipe = self.tmp() / f"{key}.fifo"
        os.mkfifo(pipe)
        self.release_when_done(pipe)
        repo.git("config", key, str(pipe))  # set last: the fixture's own git calls would block on it
        started = time.monotonic()
        code, data, error = run_conventions(repo.dir, timeout=40)
        self.assertEqual(code, 0, error)
        self.assertLess(time.monotonic() - started, 30)
        self.assertEqual(self.practice(data, FN)["authors"], PLANTED)

    def test_an_attributes_file_that_is_a_pipe_does_not_stall_the_scan(self):
        self.blocked_by("core.attributesFile")

    def test_an_excludes_file_that_is_a_pipe_does_not_stall_the_scan(self):
        self.blocked_by("core.excludesFile")

    def test_the_inventory_git_call_gives_up_after_its_timeout(self):
        import inventory

        repo = self.ten_commits()
        shim = self.tmp() / "shim"
        shim.mkdir()
        real = subprocess.run(["which", "git"], capture_output=True, text=True).stdout.strip()
        (shim / "git").write_text(f"#!/bin/sh\nsleep 5\nexec '{real}' \"$@\"\n")
        (shim / "git").chmod(0o755)
        started = time.monotonic()
        with mock.patch.dict(os.environ, {"PATH": f"{shim}{os.pathsep}{os.environ['PATH']}"}):
            with self.assertRaises(SystemExit) as raised:
                inventory.git(str(repo.dir), "ls-files", "-z", timeout=0.5)
        self.assertLess(time.monotonic() - started, 4)
        self.assertIn("ls-files", str(raised.exception))


class Protocols(Repository):
    def test_a_fetch_through_the_helper_is_refused_even_when_the_repository_allows_the_protocol(self):
        import _safegit

        source = self.repo("source")
        source.commit("ann", {"a/m1.py": module(3, 0, "a")})
        mine = self.repo("mine")
        mine.commit("bo", {"a/m2.py": module(3, 0, "b")})
        for key in ("protocol.file.allow", "protocol.allow"):
            mine.git("config", key, "always")
        before = (tree_hashes(mine.dir / ".git" / "objects"), tree_hashes(mine.dir / ".git" / "refs"))
        done = _safegit.run(str(mine.dir), "fetch", f"file://{source.dir}", "HEAD")
        self.assertNotEqual(done.code, 0)
        self.assertEqual((tree_hashes(mine.dir / ".git" / "objects"), tree_hashes(mine.dir / ".git" / "refs")), before)


class ScopeLetterCase(Repository):
    def test_a_scope_in_another_letter_case_measures_the_same_files_as_the_one_git_lists(self):
        repo = self.repo()
        for index in range(10):
            repo.commit("ann" if index % 2 else "bo", {f"App/m{index}.py": module(3, 0, f"m{index}")})
        insensitive = (repo.dir / "app").exists()
        for spelling in ("App", "app", "APP"):
            code, data, error = run_conventions(repo.dir, "--scope", spelling)
            with self.subTest(scope=spelling):
                if spelling != "App" and not insensitive:
                    self.assertEqual(code, 2, error)  # a case-sensitive filesystem: the path does not exist
                    continue
                self.assertEqual(code, 0, error)
                result = self.practice(data, FN)
                self.assertEqual(data["scan"]["paths"], 10)
                self.assertEqual(result["sites"]["total"], 30)
                self.assertEqual(data["history"]["commits_scanned"], 10)
                self.assertEqual(result["authors"], PLANTED)
                self.assertTrue(result["proposed"])

    def test_the_rule_file_names_the_scope_as_git_lists_it(self):
        repo = self.repo()
        for index in range(10):
            repo.commit("ann" if index % 2 else "bo", {f"App/m{index}.py": module(3, 0, f"m{index}")})
        if not (repo.dir / "app").exists():
            self.skipTest("a case-sensitive filesystem refuses the other spelling")
        done = subprocess.run([sys.executable, "-B", str(CONVENTIONS), str(repo.dir), "--scope", "app", "--emit-rule", FN],
                              capture_output=True, text=True)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(miniyaml.loads(done.stdout)["scope"]["paths"], ["App/**"])


class RationaleLength(Repository):
    def test_a_long_scope_does_not_cut_the_sentence_that_says_the_practice_is_not_called_good(self):
        deep = "/".join(["d" * 60] * 7)  # 419 characters
        repo = self.repo()
        for index in range(10):
            repo.commit("ann" if index % 2 else "bo", {f"{deep}/m{index}.py": module(3, 0, f"m{index}")})
        (repo.dir / deep / "untracked.py").write_text("x = 1\n")  # a limit the rationale must also keep
        done = subprocess.run([sys.executable, "-B", str(CONVENTIONS), str(repo.dir), "--scope", deep, "--emit-rule", FN],
                              capture_output=True, text=True)
        self.assertEqual(done.returncode, 0, done.stderr)
        rule = miniyaml.loads(done.stdout)
        self.assertLessEqual(len(rule["rationale"]), 600)
        self.assertIn("not that it is good", rule["rationale"])
        self.assertIn("Limits:", rule["rationale"])
        self.assertIn("1 untracked file(s) were not counted", rule["rationale"])


if __name__ == "__main__":
    unittest.main()
