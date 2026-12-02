"""Shared setup for the guard tests: a scratch repository shaped like a pull request, and the scripts the guard runs.

A pull request here is plain git: a base commit on `main` and the contributor's commits on the branch `pr`. The base
commit is made by the project owner's stand-in identity, so it carries no sign-off and must never be judged. Nothing
depends on the machine's own git configuration; every commit and every script run uses the fixed environment of
tests/releasekit.py.
"""
# Assisted-by: Claude Code (agent worker), approved by the project owner
from __future__ import annotations

import subprocess
import sys
from pathlib import Path
from typing import Dict, List, Optional, Sequence, Tuple

from releasekit import ROOT, Repo, clean_env

SIGNOFF = ROOT / "scripts" / "check_signoff.py"
PR_SCAN = ROOT / "scripts" / "scan_pull_request.py"
GUARD_SCRIPTS = ("release_scan.py", "guard_git.py", "check_signoff.py", "scan_pull_request.py")

OWNER = ("Olive Owner", "owner@example.test")
CASEY = ("Casey Clean", "casey@example.test")
DANA = ("Dana Dev", "dana@example.test")

# What the built-in patterns find, written in pieces so this file holds none of it and the project's own scan stays clean.
HOME_PATH = "/" + "Users" + "/" + "jdoe" + "/notes"
PERSONAL_EMAIL = "someone" + "@" + "gmail" + ".com"
TEMP_PATH = "/" + "tm" + "p" + "/scratch"

# Made-up internal naming shapes. Nothing built in looks for them: they are found only through a patterns file, as an owner's
# own scan finds them, so a made-up list stands in for the private one.
TASK_ID = "proj-sample-12"
BRANCH = "team/topic"
PRIVATE_PATTERNS = "[task-id] re:proj-[a-z0-9-]+-[0-9]+\n[branch-name] re:team/[a-z0-9/_-]+\n"

# The private address GitHub gives an account that keeps its email private, for a made-up owner account.
OWNER_LOGIN = "olive-owner"
NOREPLY = "users.noreply" + ".github.com"


def owner_private_address(login: str = OWNER_LOGIN, number: str = "1234567") -> str:
    """`<number>+<login>@<host>`, written in pieces."""
    return number + "+" + login + "@" + NOREPLY


class PullRequest:
    """A base commit on `main` and, once `commit` is called, a branch `pr` on top of it."""

    def __init__(self, directory: Path, with_scripts: bool = False):
        self.repo = Repo(directory)
        self.dir = self.repo.dir
        if with_scripts:
            for name in GUARD_SCRIPTS:
                self.repo.write(f"scripts/{name}", (ROOT / "scripts" / name).read_bytes())
        self.repo.write("README.md", "the base\n")
        self.base = self.repo.commit("base commit", author=OWNER, committer=OWNER)
        self.repo.git("switch", "-q", "-c", "pr")
        self.count = 0

    def write(self, relative: str, content) -> None:
        self.repo.write(relative, content)

    def commit(self, message: str, files: Optional[Dict[str, str]] = None, author: Tuple[str, str] = CASEY,
               committer: Optional[Tuple[str, str]] = None, signoff: bool = False, extra: Sequence[str] = ()) -> str:
        """One commit on the branch. `signoff` is git's own `-s`, which signs with the committer's identity."""
        self.count += 1
        if files is None:  # a file of its own, whose text says nothing of the message
            files = {f"change-{self.count}.txt": f"change number {self.count}\n"}
        for name, text in files.items():
            self.repo.write(name, text)
        flags: List[str] = (["-s"] if signoff else []) + list(extra)
        return self.repo.commit(message, author=author, committer=committer or author, extra=flags)

    def advance_base_and_merge_it_in(self) -> str:
        """The base branch moves on without a sign-off, and the contributor merges it into the pull request, as the
        web page's update button does. Returns the new base tip."""
        self.repo.git("switch", "-q", "main")
        self.repo.write("later.txt", "later work on the base\n")
        tip = self.repo.commit("later work on the base", author=OWNER, committer=OWNER)
        self.repo.git("switch", "-q", "pr")
        self.repo.git("merge", "--no-ff", "-q", "-m", "Merge the base into the pull request", "main")
        return tip

    def head(self) -> str:
        return self.repo.head()

    def untouched(self) -> Dict[str, str]:
        """Everything under .git, hashed: a guard run that wrote to the repository changes it."""
        return self.repo.snapshot()


def run_script(script: Path, *args: str, env: Optional[Dict[str, str]] = None, cwd: Optional[Path] = None):
    """A guard script run as a command, the way the workflow runs it."""
    return subprocess.run([sys.executable, "-B", str(script), *args], capture_output=True, text=True,
                          env=env or clean_env(), cwd=cwd)


def run_signoff(pull: PullRequest, *args: str, base: Optional[str] = None, head: Optional[str] = None):
    return run_script(SIGNOFF, "--repo", str(pull.dir), "--base", base or pull.base, "--head", head or pull.head(), *args)


def run_pr_scan(pull: PullRequest, *args: str, base: Optional[str] = None, head: Optional[str] = None,
                title: Optional[str] = None, body: Optional[str] = None):
    extra = {}
    if title is not None:
        extra["PR_TITLE"] = title
    if body is not None:
        extra["PR_BODY"] = body
    return run_script(PR_SCAN, "--repo", str(pull.dir), "--base", base or pull.base, "--head", head or pull.head(), *args,
                      env=clean_env(**extra))
