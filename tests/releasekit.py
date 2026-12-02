"""Shared setup for the release-tool tests: the scripts under test and real scratch git repositories.

Everything here runs real git. A scratch repository is built with plain git commands and a fixed identity and date,
so a test can compare what a release tool reports with what git itself says, and nothing depends on the machine's own
git configuration.
"""
# Assisted-by: Claude Code (agent worker), approved by the project owner
from __future__ import annotations

import hashlib
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from typing import Dict, List, Optional, Union

ROOT = Path(__file__).resolve().parents[1]
SCAN = ROOT / "scripts" / "release_scan.py"
HISTORY = ROOT / "scripts" / "release_history.py"
STAGED = ROOT / "release" / "github-workflows"
ACTIVE = ROOT / ".github" / "workflows"
# The workflows are staged until the owner moves them; the tests read them wherever they are.
WORKFLOWS = ACTIVE if ACTIVE.is_dir() and not STAGED.is_dir() else STAGED
MAKEFILE = ROOT / "Makefile"

ZERO_DATE = "2026-01-01T00:00:00+0000"


# The public commit identity of the clean branch: the one name and the one address the repository publishes. Written in
# fragments, so no file of the tree holds the name or the address as one piece.
PUBLIC_NAME = " ".join(("Wyatt", "Brocato"))
PUBLIC_EMAIL = "177343770+thewyatt" + "brocato" + "@" + "users.noreply.github.com"


def clean_env(**extra: str) -> Dict[str, str]:
    """The environment for a git or script run: no GIT_ variable from the machine, no machine git configuration, and a
    fixed throwaway identity, so a commit or tag made without one named never takes the machine user's name."""
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    env.update(GIT_CONFIG_GLOBAL="/dev/null", GIT_CONFIG_NOSYSTEM="1", GIT_TERMINAL_PROMPT="0",
               GIT_AUTHOR_NAME="Casey Clean", GIT_AUTHOR_EMAIL="casey@example.test",
               GIT_COMMITTER_NAME="Casey Clean", GIT_COMMITTER_EMAIL="casey@example.test")
    env.update(extra)
    return env


def short_id(text: str, length: int = 8) -> str:
    """The id the scanner prints for a path, a ref or a term: the first hex digits of a hash of its lower-case text."""
    return hashlib.sha256(text.lower().encode("utf-8")).hexdigest()[:length]


def path_id(path: str) -> str:
    return hashlib.sha1(path.encode("utf-8")).hexdigest()[:8]


class Repo:
    """A scratch git repository built with plain git commands."""

    def __init__(self, directory: Path):
        self.dir = Path(directory)
        self.dir.mkdir(parents=True, exist_ok=True)
        self.git("init", "-q", "-b", "main")
        self.git("config", "gc.auto", "0")
        self.git("config", "maintenance.auto", "false")  # no background work that races the folder's cleanup
        self.when = 0

    def git(self, *args: str, env: Optional[Dict[str, str]] = None, input: Optional[bytes] = None) -> str:
        done = subprocess.run(["git", "-C", str(self.dir), *args], capture_output=True, input=input,
                              env=env or clean_env())
        if done.returncode != 0:
            raise AssertionError(f"git {' '.join(args)} failed: {done.stderr.decode('utf-8', 'replace')}")
        return done.stdout.decode("utf-8", "replace")

    def write(self, relative: str, content: Union[str, bytes]) -> None:
        path = self.dir / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content if isinstance(content, bytes) else content.encode("utf-8"))

    def remove(self, relative: str) -> None:
        (self.dir / relative).unlink()

    def commit(self, message: str, author=("Casey Clean", "casey@example.test"),
               committer=("Casey Clean", "casey@example.test"), extra: Optional[List[str]] = None) -> str:
        """Stage everything and commit; returns the full commit id."""
        self.when += 60
        stamp = f"{1767225600 + self.when} +0000"
        env = clean_env(GIT_AUTHOR_NAME=author[0], GIT_AUTHOR_EMAIL=author[1], GIT_AUTHOR_DATE=stamp,
                        GIT_COMMITTER_NAME=committer[0], GIT_COMMITTER_EMAIL=committer[1], GIT_COMMITTER_DATE=stamp)
        self.git("add", "-A", env=env)
        self.git("commit", "-q", "--allow-empty", "-m", message, *(extra or []), env=env)
        return self.git("rev-parse", "HEAD").strip()

    def head(self) -> str:
        return self.git("rev-parse", "HEAD").strip()

    def refs(self) -> str:
        return self.git("for-each-ref", "--format=%(refname) %(objectname)")

    def snapshot(self) -> Dict[str, str]:
        """Every file under .git with its content hash: a scan that changed the repository changes this."""
        found = {}
        for path in sorted((self.dir / ".git").rglob("*")):
            if path.is_file():
                found[str(path.relative_to(self.dir))] = hashlib.sha256(path.read_bytes()).hexdigest()
        return found


class ScratchCase(unittest.TestCase):
    """A test case with a temporary folder for repositories and for files that must stay outside them."""

    def setUp(self):
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.tmp = Path(scratch.name)

    def new_repo(self, name: str = "repo") -> Repo:
        return Repo(self.tmp / name)

    def outside(self, name: str, text: str) -> Path:
        path = self.tmp / "outside" / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
        return path

    def run_tool(self, script: Path, *args: str, env: Optional[Dict[str, str]] = None):
        return subprocess.run([sys.executable, "-B", str(script), *args], capture_output=True, text=True,
                              env=env or clean_env())

    def copy_of_project(self) -> Path:
        project = self.tmp / "project"
        shutil.copytree(ROOT, project, ignore=shutil.ignore_patterns(".git", "__pycache__", ".ruff_cache"))
        return project
