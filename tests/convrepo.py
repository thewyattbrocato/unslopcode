"""Real git repositories for the conventions tests, built with `git init` and `git commit`.

# Assisted-by: Claude Code (agent worker), approved by the project owner
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from typing import Dict, Optional, Tuple, Union

import helpers  # noqa: F401  (puts the skill's scripts on sys.path)
from helpers import SCRIPTS

CONVENTIONS = SCRIPTS / "conventions.py"
EPOCH = 1_700_000_000
# a user's own git hooks, background maintenance and fsmonitor must not run (or slow down) fixture commits
QUIET_GIT = ["-c", "core.hooksPath=/nonexistent", "-c", "maintenance.auto=false", "-c", "gc.auto=0", "-c", "core.fsmonitor=false"]
Content = Union[str, bytes, None]


def snake_defs(count: int, tag: str = "f") -> str:
    return "".join(f"def {tag}_item_{i}():\n    return {i}\n\n" for i in range(count))


def camel_defs(count: int, tag: str = "f") -> str:
    return "".join(f"def {tag}Item{i}():\n    return {i}\n\n" for i in range(count))


def module(snake: int = 0, camel: int = 0, tag: str = "f") -> str:
    """A Python module with exactly `snake` snake_case and `camel` camelCase function definitions."""
    return snake_defs(snake, tag) + camel_defs(camel, tag)


class GitRepo:
    """A repository whose commits carry a chosen author, email and time."""

    def __init__(self, directory: Path):
        self.dir = Path(directory)
        self.dir.mkdir(parents=True, exist_ok=True)
        self.clock = EPOCH
        self.git("init", "-q")
        self.git("config", "commit.gpgsign", "false")

    def git(self, *args: str, check: bool = True) -> str:
        result = subprocess.run(["git", *QUIET_GIT, "-C", str(self.dir), *args], capture_output=True, text=True, check=check)
        return result.stdout

    def write(self, files: Dict[str, Content]) -> None:
        for relative, content in files.items():
            path = self.dir / relative
            if content is None:
                path.unlink()
                continue
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(content if isinstance(content, bytes) else content.encode("utf-8"))

    def commit(self, author: str, files: Dict[str, Content], name: Optional[str] = None,
               symlinks: Optional[Dict[str, str]] = None, email: Optional[str] = None) -> None:
        self.write(files)
        for relative, target in (symlinks or {}).items():
            os.symlink(target, self.dir / relative)
        self.git("add", "-A")
        self.clock += 3600
        stamp = f"{self.clock} +0000"
        env = dict(os.environ, GIT_AUTHOR_NAME=name or author.title(), GIT_AUTHOR_EMAIL=email or f"{author}@example.test",
                   GIT_AUTHOR_DATE=stamp, GIT_COMMITTER_NAME="Committer", GIT_COMMITTER_EMAIL="committer@example.test",
                   GIT_COMMITTER_DATE=stamp)
        subprocess.run(["git", *QUIET_GIT, "-C", str(self.dir), "commit", "-q", "--allow-empty", "-m", "work"], env=env,
                       check=True, capture_output=True)


    def merge(self, author: str, branch: str) -> None:
        """Merge `branch` into the current branch with a merge commit authored by `author`."""
        self.clock += 3600
        stamp = f"{self.clock} +0000"
        env = dict(os.environ, GIT_AUTHOR_NAME=author.title(), GIT_AUTHOR_EMAIL=f"{author}@example.test", GIT_AUTHOR_DATE=stamp,
                   GIT_COMMITTER_NAME="Committer", GIT_COMMITTER_EMAIL="committer@example.test", GIT_COMMITTER_DATE=stamp)
        subprocess.run(["git", *QUIET_GIT, "-C", str(self.dir), "merge", "-q", "--no-ff", "-m", "merge", branch], env=env,
                       check=True, capture_output=True)


def run_conventions(root: Path, *args: str, timeout: int = 180, env: Optional[Dict[str, str]] = None) -> Tuple[int, dict, str]:
    """Run conventions.py; (exit status, parsed JSON or {}, stderr). `env` adds to the environment."""
    result = subprocess.run([sys.executable, "-B", str(CONVENTIONS), str(root), *args], capture_output=True, text=True,
                            timeout=timeout, env=dict(os.environ, **env) if env else None)
    try:
        data = json.loads(result.stdout) if result.stdout.strip().startswith("{") else {}
    except ValueError:
        data = {}
    return result.returncode, data, result.stderr


class ConventionCase(unittest.TestCase):
    def tmp(self) -> Path:
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        return Path(scratch.name)

    def repo(self, name: str = "repo") -> GitRepo:
        return GitRepo(self.tmp() / name)

    def conv(self, root: Path, *args: str, env: Optional[Dict[str, str]] = None) -> dict:
        code, data, error = run_conventions(root, *args, env=env)
        self.assertEqual(code, 0, error)
        self.assertNotIn("Traceback", error)
        return data

    def practice(self, data: dict, practice_id: str) -> dict:
        found = [p for p in data["practices"] if p["id"] == practice_id]
        self.assertEqual(len(found), 1, f"{practice_id} missing from {[p['id'] for p in data['practices']]}")
        return found[0]

    def two_author_repo(self, older: Tuple[int, int], newer: Tuple[int, int], commits: int = 5,
                        authors: Tuple[str, ...] = ("ann", "bo")) -> GitRepo:
        """`commits` older commits adding `older` (snake, camel) defs, then `commits` newer ones adding `newer`."""
        repo = self.repo()
        for index in range(2 * commits):
            snake, camel = older if index < commits else newer
            repo.commit(authors[index % len(authors)], {f"app/mod{index}.py": module(snake, camel, f"m{index}")})
        return repo


SHIM = """#!{python}
import json, os, subprocess, sys, time
args = sys.argv[1:]
with open({log!r}, "a") as handle:
    handle.write(json.dumps({{"args": args, "no_lazy_fetch": os.environ.get("GIT_NO_LAZY_FETCH")}}) + "\\n")
reads_history = "log" in args and "-p" in args
if reads_history and {sleep!r}:
    time.sleep({sleep!r})
proc = subprocess.Popen([{real!r}] + args, stdout=subprocess.PIPE if reads_history else None)
if reads_history:
    with open({capture!r}, "ab") as capture:
        for chunk in iter(lambda: proc.stdout.read(65536), b""):
            capture.write(chunk)
            sys.stdout.buffer.write(chunk)
            sys.stdout.buffer.flush()
sys.exit(proc.wait())
"""


class GitShim:
    """A `git` ahead of the real one on PATH: logs every call, keeps the patch text `git log -p` hands over, can stall it."""

    def __init__(self, directory: Path, sleep: float = 0.0):
        directory.mkdir(parents=True, exist_ok=True)
        self.log, self.capture = directory / "calls.log", directory / "patch.bytes"
        self.capture.write_bytes(b"")
        script = directory / "git"
        script.write_text(SHIM.format(python=sys.executable, log=str(self.log), capture=str(self.capture), sleep=sleep,
                                      real=shutil.which("git")))
        script.chmod(0o755)
        self.env = {"PATH": f"{directory}{os.pathsep}{os.environ['PATH']}"}

    def calls(self) -> list:
        """One dict per git call: its `args` and the GIT_NO_LAZY_FETCH it ran with."""
        return [json.loads(line) for line in self.log.read_text().splitlines()] if self.log.exists() else []

    def patch_text(self) -> bytes:
        return self.capture.read_bytes()


def copy_without_git(source: Path, target: Path) -> Path:
    shutil.copytree(source, target, ignore=shutil.ignore_patterns(".git"), symlinks=True)
    return target


def tree_hashes(root: Path) -> Dict[str, str]:
    import hashlib

    result = {}
    for path in sorted(root.rglob("*")):
        if path.is_file() and not path.is_symlink():
            result[str(path.relative_to(root))] = hashlib.sha256(path.read_bytes()).hexdigest()
    return result
