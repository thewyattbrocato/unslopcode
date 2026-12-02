"""The install, update and remove commands of the README, run exactly as written, in a throw-away HOME.

The commands are cut out of the README by the marker on their fence (`sh install`, `sh remove`) and handed to a real
shell unchanged. The one address in the install command is pointed at a local bare clone of this working tree with git's
own `url.<base>.insteadOf` setting, passed in the environment: the README is never edited. The oracle for what lands is
git's tree of the clone (a path list, each file's mode and the SHA-1 of its content, computed here), not a copy of what the
command did.
"""
# Assisted-by: Claude Code (agent worker), approved by the project owner
from __future__ import annotations

import hashlib
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from helpers import ROOT, SKILL
from readmedoc import README, block

SHELLS = [shutil.which(name) for name in ("sh", "bash", "zsh")]
SHELLS = [path for path in SHELLS if path]
GIT = ["git", "-c", "core.hooksPath=/dev/null", "-c", "commit.gpgsign=false", "-c", "user.name=t", "-c", "user.email=t@example.com"]


def git(*args, cwd=None, env=None):
    done = subprocess.run([*GIT, *args], cwd=cwd, capture_output=True, text=True, env=env)
    if done.returncode:
        raise AssertionError(f"git {' '.join(args)}: {done.stderr}")
    return done.stdout


def git_blob_sha1(data: bytes) -> str:
    return hashlib.sha1(b"blob %d\0" % len(data) + data).hexdigest()


def tree_of(origin: Path, folder: str) -> dict:
    """path (relative to the folder) -> (mode, blob sha) for every file git holds under the folder at HEAD."""
    listing = git("ls-tree", "-r", "-z", "HEAD", folder + "/", cwd=origin)
    found = {}
    for entry in filter(None, listing.split("\0")):
        meta, path = entry.split("\t", 1)
        mode, kind, sha = meta.split()
        assert kind == "blob" and mode in ("100644", "100755"), f"{path}: {mode} {kind}"
        found[path[len(folder) + 1:]] = (mode, sha)
    return found


def files_of(folder: Path) -> dict:
    return {str(p.relative_to(folder)): p for p in sorted(folder.rglob("*")) if p.is_file() or p.is_symlink()}


class Fixture(unittest.TestCase):
    """A local bare clone of the working tree, and a fresh HOME for each test."""

    @classmethod
    def setUpClass(cls):
        cls.scratch = tempfile.TemporaryDirectory()
        base = Path(cls.scratch.name)
        source = base / "source"
        shutil.copytree(ROOT, source, ignore=shutil.ignore_patterns(".git", "__pycache__", "*.pyc"))
        git("init", "-q", "-b", "main", cwd=source)
        git("add", "-A", cwd=source)
        git("commit", "-q", "-m", "working tree", cwd=source)
        cls.base_origin = base / "origin-base.git"
        git("clone", "-q", "--bare", "--no-local", str(source), str(cls.base_origin))  # --no-local: a copy, never hard links
        cls.install = block(README.read_text(encoding="utf-8"), "sh install")
        cls.remove = block(README.read_text(encoding="utf-8"), "sh remove")
        cls.address = re.search(r"https://[^\s\"']+", cls.install).group(0)

    @classmethod
    def tearDownClass(cls):
        cls.scratch.cleanup()

    def setUp(self):
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.base = Path(scratch.name)
        self.home, self.tmp, self.cwd = (self.base / name for name in ("home", "tmp", "cwd"))
        for folder in (self.home, self.tmp, self.cwd):
            folder.mkdir()
        self.origin = self.base / "origin.git"
        git("clone", "-q", "--bare", "--no-local", str(self.base_origin), str(self.origin))
        self.skills = self.home / ".claude" / "skills"

    def env(self, origin=None, **extra):
        env = {"PATH": os.environ["PATH"], "HOME": str(self.home), "TMPDIR": str(self.tmp), "LC_ALL": "C",
               "GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": os.devnull, "GIT_TERMINAL_PROMPT": "0",
               "GIT_CONFIG_COUNT": "1", "GIT_CONFIG_KEY_0": f"url.file://{origin or self.origin}.insteadOf",
               "GIT_CONFIG_VALUE_0": self.address}
        env.update(extra)
        return env

    def run_block(self, text, shell=None, origin=None, **extra):
        return subprocess.run([shell or SHELLS[0], "-c", text], cwd=self.cwd, env=self.env(origin, **extra),
                              capture_output=True, text=True)

    def assert_matches_git(self, installed: Path):
        """The folder holds exactly the files git holds under the skill's directory: names, modes and bytes."""
        expected = tree_of(self.origin, SKILL.name)
        actual = files_of(installed)
        self.assertEqual(sorted(actual), sorted(expected))
        for name, (mode, sha) in expected.items():
            path = actual[name]
            self.assertFalse(path.is_symlink(), name)
            self.assertEqual(git_blob_sha1(path.read_bytes()), sha, f"{name} differs from the clone")
            self.assertEqual(bool(path.stat().st_mode & 0o111), mode == "100755", f"{name}: executable bit")

    def home_listing(self):
        return sorted(str(p.relative_to(self.home)) for p in self.home.rglob("*"))


class Install(Fixture):
    def test_it_puts_the_skill_folder_in_the_claude_code_skills_folder_byte_for_byte(self):
        for shell in SHELLS:
            with self.subTest(shell=Path(shell).name):
                shutil.rmtree(self.home / ".claude", ignore_errors=True)
                done = self.run_block(self.install, shell)
                self.assertEqual(done.returncode, 0, done.stderr)
                self.assert_matches_git(self.skills / SKILL.name)

    def test_nothing_is_left_in_the_temporary_folder_and_nothing_else_is_created_in_home(self):
        done = self.run_block(self.install)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(list(self.tmp.iterdir()), [])
        self.assertEqual(list(self.cwd.iterdir()), [])
        under_home = [name for name in self.home_listing() if not name.startswith(f".claude/skills/{SKILL.name}")]
        self.assertEqual(under_home, [".claude", ".claude/skills"])

    def test_the_installed_copy_passes_the_skills_own_budget_check_and_validator_and_runs(self):
        self.assertEqual(self.run_block(self.install).returncode, 0)
        installed = self.skills / SKILL.name
        probe = (f"import sys; sys.path.insert(0, {str(installed / 'scripts')!r}); import selfcheck; from pathlib import Path; "
                 f"print(selfcheck.check_skill_budget(Path({str(self.skills)!r})))")
        budget = subprocess.run([sys.executable, "-I", "-B", "-c", probe], capture_output=True, text=True, env={"PATH": os.environ["PATH"]})
        self.assertEqual((budget.returncode, budget.stdout.strip(), budget.stderr), (0, "[]", ""))
        validator = subprocess.run([sys.executable, "-B", str(installed / "scripts" / "validate_skill.py"), str(installed)],
                                   capture_output=True, text=True)
        self.assertEqual((validator.returncode, validator.stderr), (0, ""))
        helped = subprocess.run([sys.executable, "-B", str(installed / "scripts" / "ledger.py"), "--help"], capture_output=True, text=True)
        self.assertEqual(helped.returncode, 0)

    def test_a_different_skills_folder_can_be_chosen_with_skills_dir(self):
        other = self.home / "elsewhere"
        done = self.run_block(self.install, SKILLS_DIR=str(other))
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assert_matches_git(other / SKILL.name)
        self.assertFalse((self.home / ".claude").exists())

    def test_a_clone_that_fails_leaves_an_existing_install_untouched_and_fails(self):
        self.assertEqual(self.run_block(self.install).returncode, 0)
        installed = self.skills / SKILL.name
        (installed / "SKILL.md").write_text("kept as it was\n", encoding="utf-8")
        done = self.run_block(self.install, origin=self.base / "no-such-repository.git")
        self.assertNotEqual(done.returncode, 0)
        self.assertEqual((installed / "SKILL.md").read_text(encoding="utf-8"), "kept as it was\n")
        self.assertEqual(list(self.tmp.iterdir()), [], "the temporary folder is removed on failure too")

    def test_a_copy_that_fails_leaves_an_existing_install_untouched_and_fails(self):
        self.assertEqual(self.run_block(self.install).returncode, 0)
        installed = self.skills / SKILL.name
        (installed / "SKILL.md").write_text("kept as it was\n", encoding="utf-8")
        before = files_of(installed)
        hollow = self.base / "hollow"
        hollow.mkdir()
        (hollow / "README.md").write_text("a repository without the skill folder\n", encoding="utf-8")
        git("init", "-q", "-b", "main", cwd=hollow)
        git("add", "-A", cwd=hollow)
        git("commit", "-q", "-m", "no skill folder", cwd=hollow)
        origin = self.base / "origin-hollow.git"
        git("clone", "-q", "--bare", "--no-local", str(hollow), str(origin))
        done = self.run_block(self.install, origin=origin)
        self.assertNotEqual(done.returncode, 0)
        self.assertEqual(sorted(files_of(installed)), sorted(before))
        self.assertEqual((installed / "SKILL.md").read_text(encoding="utf-8"), "kept as it was\n")
        self.assertEqual(sorted(p.name for p in self.skills.iterdir()), [SKILL.name], "no half-copied folder is left beside the install")
        self.assertEqual(list(self.tmp.iterdir()), [], "the temporary folder is removed on failure too")


class Update(Fixture):
    def test_running_the_command_again_changes_a_planted_older_file_back(self):
        self.assertEqual(self.run_block(self.install).returncode, 0)
        installed = self.skills / SKILL.name
        original = (installed / "SKILL.md").read_bytes()
        (installed / "SKILL.md").write_bytes(b"an older version\n")
        (installed / "scripts" / "stale_leftover.py").write_text("old\n", encoding="utf-8")
        (installed / "references" / "self-check.md").unlink()
        done = self.run_block(self.install)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual((installed / "SKILL.md").read_bytes(), original)
        self.assert_matches_git(installed)

    def test_a_newer_commit_in_the_repository_is_what_an_update_installs(self):
        self.assertEqual(self.run_block(self.install).returncode, 0)
        work = self.base / "work"
        git("clone", "-q", "--no-local", str(self.origin), str(work))
        target = work / SKILL.name / "SKILL.md"
        target.write_text(target.read_text(encoding="utf-8") + "\nA line added by a newer release.\n", encoding="utf-8")
        git("commit", "-q", "-am", "newer release", cwd=work)
        git("push", "-q", "origin", "HEAD:main", cwd=work)
        self.assertEqual(self.run_block(self.install).returncode, 0)
        installed = self.skills / SKILL.name
        self.assertTrue((installed / "SKILL.md").read_text(encoding="utf-8").endswith("A line added by a newer release.\n"))
        self.assert_matches_git(installed)


class Remove(Fixture):
    def test_the_remove_command_leaves_nothing_of_the_skill(self):
        self.assertEqual(self.run_block(self.install).returncode, 0)
        self.assertTrue((self.skills / SKILL.name).is_dir())
        done = self.run_block(self.remove)
        self.assertEqual((done.returncode, done.stdout, done.stderr), (0, "", ""))
        self.assertEqual([name for name in self.home_listing() if SKILL.name in name], [])
        self.assertEqual(self.home_listing(), [".claude", ".claude/skills"])  # the folders it made are not its to remove

    def test_it_removes_only_the_skills_folder_and_what_is_beside_it_stays(self):
        (self.skills / "other-skill").mkdir(parents=True)
        (self.skills / "other-skill" / "SKILL.md").write_text("mine\n", encoding="utf-8")
        self.assertEqual(self.run_block(self.install).returncode, 0)
        self.assertEqual(self.run_block(self.remove).returncode, 0)
        self.assertEqual((self.skills / "other-skill" / "SKILL.md").read_text(encoding="utf-8"), "mine\n")

    def test_removing_when_nothing_is_installed_is_not_an_error(self):
        self.assertEqual(self.run_block(self.remove).returncode, 0)

    def test_the_remove_command_follows_skills_dir_like_the_install_command(self):
        other = self.home / "elsewhere"
        self.assertEqual(self.run_block(self.install, SKILLS_DIR=str(other)).returncode, 0)
        self.assertEqual(self.run_block(self.remove, SKILLS_DIR=str(other)).returncode, 0)
        self.assertFalse((other / SKILL.name).exists())


if __name__ == "__main__":
    unittest.main()
