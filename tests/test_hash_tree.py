"""The tree hash the batch-plan tests use to say "the repository was not touched".

It must not move when only git's own bookkeeping moves (the index refresh a plain `git status` writes, file times),
and it must move when anything a read-only tool could wrongly change moves.
"""
# Assisted-by: Claude Code (agent worker), approved by the project owner
import json
import os
import time
import unittest
from pathlib import Path
from unittest import mock

from fixplan_support import FixCase, GIT_ENV, git, hash_tree


class Steady(FixCase):
    def repo_with_files(self):
        return Path(self.repo({"a.py": "x = 1\n", "src/b.py": "y = 2\n", "notes.txt": "hello\n"}))

    def test_a_touch_and_an_index_refresh_do_not_change_the_hash(self):
        root = self.repo_with_files()
        before = hash_tree(root)
        index_before = (root / ".git" / "index").read_bytes()
        later = time.time() + 3600
        for name in ("a.py", "src/b.py", "notes.txt"):
            os.utime(root / name, (later, later))
        git(root, "status")  # git rewrites .git/index here to refresh its cached file times
        self.assertNotEqual((root / ".git" / "index").read_bytes(), index_before, "the setup must really refresh the index")
        self.assertEqual(hash_tree(root), before)

    def test_the_hash_is_the_same_when_taken_twice(self):
        root = self.repo_with_files()
        self.assertEqual(hash_tree(root), hash_tree(root))

    def test_a_folder_that_is_not_a_repository_is_hashed_too(self):
        folder = self.scratch / "plain"
        folder.mkdir()
        (folder / "f.txt").write_text("1")
        before = hash_tree(folder)
        (folder / "f.txt").write_text("2")
        self.assertNotEqual(hash_tree(folder), before)


class Sensitive(FixCase):
    """Each change a read-only tool must never make moves the hash."""

    def changes(self, root):
        def write(name, text):
            (root / name).write_text(text)

        return {
            "a tracked file's content": lambda: write("a.py", "x = 9\n"),
            "an untracked file appears": lambda: write("new.txt", "n"),
            "a file is deleted": lambda: (root / "notes.txt").unlink(),
            "a mode bit": lambda: os.chmod(root / "a.py", 0o755),
            "a symlink appears": lambda: os.symlink("a.py", root / "link"),
            "an empty folder appears": lambda: (root / "empty").mkdir(),
            "a file is renamed": lambda: os.rename(root / "notes.txt", root / "other.txt"),
            "a new commit": lambda: (write("a.py", "x = 3\n"), git(root, "commit", "-qam", "more")),
            "a new branch": lambda: git(root, "branch", "side"),
            "a stash-free index change": lambda: git(root, "rm", "-q", "--cached", "notes.txt"),
            "a hook is added": lambda: (root / ".git" / "hooks" / "pre-commit").write_text("#!/bin/sh\n"),
            "the config changes": lambda: git(root, "config", "user.name", "z"),
        }

    def test_every_change_moves_the_hash(self):
        names = list(self.changes(Path(self.repo({"a.py": "x = 1\n", "notes.txt": "hello\n"}))))
        for name in names:
            with self.subTest(name):
                root = Path(self.repo({"a.py": "x = 1\n", "notes.txt": "hello\n"}))
                before = hash_tree(root)
                self.changes(root)[name]()
                self.assertNotEqual(hash_tree(root), before)


class Quiet(FixCase):
    """A fixture repository must leave no git process running behind it.

    After a commit git starts `git maintenance run --auto --detach`, which holds .git/objects/maintenance.lock and may pack
    objects while a test is hashing the tree. A hash taken at the wrong moment then differs from the next one without any tool
    having touched the repository (the flaky "tree hash changed" failure under load). Oracle: git's own trace of every command
    it starts, read back as JSON lines.
    """

    def started(self, trace):
        found = []
        for line in Path(trace).read_text().splitlines():
            event = json.loads(line)
            if event.get("event") == "start" and event.get("argv"):
                found.append(event["argv"])
        return found

    def traced(self, action):
        trace = self.scratch / "trace2.jsonl"
        with mock.patch.dict(GIT_ENV, {"GIT_TRACE2_EVENT": str(trace)}):  # the environment every fixture git command runs with
            action()
        return self.started(trace)

    def test_building_a_repository_starts_no_background_maintenance(self):
        commands = self.traced(lambda: self.repo({"a.py": "x = 1\n"}))
        self.assertTrue(any("commit" in argv for argv in commands), "the trace must show the commit the fixture made")
        self.assertEqual([argv for argv in commands if "maintenance" in argv or "gc" in argv], [])

    def test_a_later_commit_made_by_the_helper_starts_none_either(self):
        root = self.repo({"a.py": "x = 1\n"})
        (Path(root) / "a.py").write_text("x = 2\n")
        commands = self.traced(lambda: git(root, "commit", "-qam", "more"))
        self.assertTrue(any("commit" in argv for argv in commands))
        self.assertEqual([argv for argv in commands if "maintenance" in argv or "gc" in argv], [])


class ALink(FixCase):
    def test_pointing_a_symlink_somewhere_else_moves_the_hash(self):
        root = Path(self.repo({"a.py": "x = 1\n", "b.py": "y = 2\n"}, symlinks={"link": "a.py"}))
        before = hash_tree(root)
        (root / "link").unlink()
        os.symlink("b.py", root / "link")
        self.assertNotEqual(hash_tree(root), before)


if __name__ == "__main__":
    unittest.main()
