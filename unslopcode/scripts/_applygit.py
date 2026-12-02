"""How fixapply.py starts git, and the questions it asks git about the repository it is about to change.

Every git process is an argument list (never a shell), runs inside the repository's top folder with a scrubbed
environment (the PATH, the home folder git reads the user's own config from, and settings of ours: no system config, no
prompt, no editor, no pager, literal pathspecs), and with the configuration that could make git run a program turned off on
the command line, which outranks the repository's own config: hooks (`core.hooksPath` points at /dev/null for every
command, so no hook runs even where --no-verify does not skip it), the file system monitor, signing programs, ssh and
askpass programs, the pager, the user's attribute file, and any network protocol. `core.fileMode` is forced on so that a
change of mode shows in `git status` and `git diff`. Paths always follow `--`.

The user's own global ignore file is the only configured file let in (`core.excludesFile`, or git's default place for it),
and only when it is an ordinary file of a sane size: it is what keeps a file such as `.DS_Store` from counting as an
untracked file. The repository's config can never name one.

Standard library only.
"""
from __future__ import annotations

import os
import stat
import subprocess
from typing import Dict, List, NamedTuple, Optional, Sequence, Tuple

import _safegit

TIMEOUT = 120
MAX_EXCLUDES_BYTES = 1024 * 1024
KEEP_ENV = ("PATH", "HOME", "USER", "LOGNAME", "TMPDIR", "XDG_CONFIG_HOME", "GIT_CONFIG_GLOBAL")
EXTRA_OVERRIDES = (
    "commit.gpgsign=false", "tag.gpgsign=false", "core.fileMode=true", "core.pager=cat", "color.ui=false",
    "diff.renames=false", "core.untrackedCache=false", "submodule.recurse=false", "status.showStash=false",
)
UNFINISHED = ("MERGE_HEAD", "CHERRY_PICK_HEAD", "REVERT_HEAD", "rebase-merge", "rebase-apply", "sequencer", "BISECT_LOG")
LFS_POINTER = b"version https://git-lfs.github.com/spec/"


class GitError(Exception):
    pass


class Result(NamedTuple):
    code: int
    out: bytes
    err: str


def environment(write: bool) -> Dict[str, str]:
    found = {name: os.environ[name] for name in KEEP_ENV if name in os.environ}
    found.update(GIT_CONFIG_NOSYSTEM="1", GIT_TERMINAL_PROMPT="0", GIT_NO_LAZY_FETCH="1", GIT_ALLOW_PROTOCOL="none", LC_ALL="C",
                 GIT_PAGER="cat", GIT_EDITOR=":", GIT_SEQUENCE_EDITOR=":", GIT_MERGE_AUTOEDIT="no",
                 GIT_OPTIONAL_LOCKS="1" if write else "0")
    return found


def user_excludes() -> str:
    """The user's own global ignore file when it is an ordinary file of a size an ignore file can have, else /dev/null."""
    try:
        done = subprocess.run(["git", "config", "--global", "--path", "--get", "core.excludesFile"], capture_output=True,
                              env=environment(False), cwd="/", timeout=30)
    except (OSError, subprocess.SubprocessError):
        return os.devnull
    path = done.stdout.decode("utf-8", "replace").strip() if done.returncode == 0 else ""
    if not path:
        home, base = os.environ.get("HOME", ""), os.environ.get("XDG_CONFIG_HOME", "")
        base = base or (os.path.join(home, ".config") if home else "")
        path = os.path.join(base, "git", "ignore") if base else ""
    try:
        info = os.stat(path) if path else None
    except OSError:
        info = None
    if info is not None and stat.S_ISREG(info.st_mode) and info.st_size <= MAX_EXCLUDES_BYTES:
        return path
    return os.devnull


class Git:
    def __init__(self, top: str, excludes: str = os.devnull):
        self.top = top
        settings = [s for s in _safegit.OVERRIDES if not s.startswith("core.excludesFile=")]
        self.config: List[str] = []
        for setting in (*settings, *EXTRA_OVERRIDES, f"core.excludesFile={excludes}"):
            self.config += ["-c", setting]

    def argv(self, *args: str) -> List[str]:
        return ["git", "--no-pager", "--literal-pathspecs", *self.config, "-C", self.top, *args]

    def run(self, *args: str, stdin: Optional[bytes] = None, write: bool = False, timeout: float = TIMEOUT) -> Result:
        """One git call to completion. The code is -1 when git could not be run or ran out of time."""
        try:
            done = subprocess.run(self.argv(*args), input=stdin, capture_output=True, env=environment(write), timeout=timeout)
        except subprocess.TimeoutExpired:
            return Result(-1, b"", f"git did not finish within {timeout:g} seconds")
        except (OSError, subprocess.SubprocessError):
            return Result(-1, b"", "git could not be run")
        return Result(done.returncode, done.stdout, done.stderr.decode("utf-8", "replace").strip())

    def must(self, *args: str, write: bool = False, stdin: Optional[bytes] = None) -> bytes:
        done = self.run(*args, write=write, stdin=stdin)
        if done.code:
            raise GitError(f"git {args[0]} failed: {done.err or 'no message'}")
        return done.out

    def text(self, *args: str) -> str:
        return self.must(*args).decode("utf-8", "replace").strip()

    def parts(self, *args: str) -> List[str]:
        return [os.fsdecode(part) for part in self.must(*args).split(b"\0") if part]

    # ---- where the repository is and in what state -------------------------------------------------------------------

    def head(self) -> Tuple[str, str]:
        """(commit, tree) of HEAD; GitError when there is no commit."""
        return self.text("rev-parse", "--verify", "-q", "HEAD^{commit}"), self.text("rev-parse", "--verify", "-q", "HEAD^{tree}")

    def branch(self) -> Optional[str]:
        """The checked-out branch, or None on a detached HEAD."""
        done = self.run("symbolic-ref", "-q", "--short", "HEAD")
        return done.out.decode("utf-8", "replace").strip() if done.code == 0 and done.out.strip() else None

    def git_path(self, name: str) -> str:
        return os.path.join(self.top, self.text("rev-parse", "--git-path", name))

    def unfinished(self) -> List[str]:
        """Operations git has half done in this repository: a merge, a rebase, a cherry-pick, a revert, a bisect."""
        found = [name for name in UNFINISHED if os.path.lexists(self.git_path(name))]
        if os.path.lexists(self.git_path("index.lock")):
            found.append("index.lock")
        return found

    def status(self) -> List[Tuple[str, str]]:
        """(two-letter state, path) of everything `git status` shows, untracked files included, ignored ones not."""
        out = self.must("status", "--porcelain=v1", "-z", "--untracked-files=all", "--ignore-submodules=none", "--no-renames")
        return [(part[:2].decode("ascii", "replace"), os.fsdecode(part[3:])) for part in out.split(b"\0") if part]

    def entries(self, paths: Optional[Sequence[str]] = None) -> Dict[str, Tuple[str, str, str]]:
        """path -> (mode, blob id, stage) of index entries; all of them, or those of `paths`."""
        args = ["ls-files", "-s", "-z"] + (["--", *paths] if paths is not None else [])
        found: Dict[str, Tuple[str, str, str]] = {}
        for entry in self.parts(*args):
            meta, _, path = entry.partition("\t")
            mode, blob, stage = meta.split(" ")
            found.setdefault(path, (mode, blob, stage))
        return found

    def filter_attributes(self, paths: Sequence[str]) -> Dict[str, str]:
        """path -> value of the `filter` attribute (`unspecified` when none)."""
        parts = self.must("check-attr", "-z", "filter", "--", *paths).split(b"\0")
        found: Dict[str, str] = {}
        for index in range(0, len(parts) - 2, 3):
            found[os.fsdecode(parts[index])] = parts[index + 2].decode("utf-8", "replace")
        return found

    def blob_at(self, revision: str, path: str) -> str:
        return self.text("rev-parse", "--verify", "-q", f"{revision}:{path}")

    def worktree_blob(self, path: str) -> str:
        """The blob id git would store for the file as it is on disk now (line endings and attributes applied)."""
        return self.text("hash-object", "--", path)

    def config_value(self, key: str) -> str:
        done = self.run("config", "--get", key)
        return done.out.decode("utf-8", "replace").strip() if done.code == 0 else ""

    def commit_exists(self, sha: str) -> bool:
        return self.run("cat-file", "-e", f"{sha}^{{commit}}").code == 0

    def staged_changes(self) -> List[Tuple[str, str, str, str]]:
        """(kind, old mode, new mode, path) of everything staged against HEAD."""
        return raw_entries(self.must("diff", "--cached", "--raw", "-z", "--no-renames", "--no-ext-diff", "--ignore-submodules=none", "--"))

    def tree_changes(self, old: str, new: str) -> List[Tuple[str, str, str, str]]:
        """(kind, old mode, new mode, path) of everything that differs between two commits."""
        return raw_entries(self.must("diff-tree", "-r", "--raw", "-z", "--no-renames", "--no-ext-diff", old, new, "--"))


def raw_entries(data: bytes) -> List[Tuple[str, str, str, str]]:
    """Parse the output of `git diff --raw -z`: (kind, old mode, new mode, path) for each entry."""
    tokens, found, index = data.split(b"\0"), [], 0
    while index < len(tokens) - 1:
        if not tokens[index].startswith(b":"):
            index += 1
            continue
        fields = tokens[index][1:].decode("ascii", "replace").split(" ")
        found.append((fields[4][:1] if len(fields) > 4 else "?", fields[0], fields[1], os.fsdecode(tokens[index + 1])))
        index += 2
    return found


class FileSnapshot(NamedTuple):
    data: bytes
    mode: int  # the permission bits only


def snapshot(top: str, path: str, limit: int) -> FileSnapshot:
    """The bytes and permission bits of a regular file below `top`, read without following a link.

    No part of the path may be a link, and the file may not be larger than `limit`: either raises OSError with a reason.
    """
    full = os.path.join(top, path)
    if os.path.realpath(full) != full:
        raise OSError("the path goes through a symbolic link")
    descriptor = os.open(full, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0))
    try:
        info = os.fstat(descriptor)
        if not stat.S_ISREG(info.st_mode):
            raise OSError("it is not an ordinary file")
        if info.st_size > limit:
            raise OSError(f"it is larger than {limit} bytes")
        with os.fdopen(descriptor, "rb", closefd=False) as handle:
            data = handle.read(limit + 1)
    finally:
        os.close(descriptor)
    if len(data) > limit:
        raise OSError(f"it is larger than {limit} bytes")
    return FileSnapshot(data, stat.S_IMODE(info.st_mode))


def fingerprint(top: str, path: str, limit: int) -> Tuple[str, ...]:
    """What is at `path` below `top`, as a value two looks can be compared by: its sha256 when it is a file, else its kind.

    It never follows a link, never raises, and never reads more than `limit` bytes of a file.
    """
    import hashlib
    full = os.path.join(top, path)
    try:
        info = os.lstat(full)
    except FileNotFoundError:
        return ("gone",)
    except OSError as error:
        return ("unreadable", error.strerror or str(error))
    if stat.S_ISLNK(info.st_mode):
        try:
            return ("link", os.readlink(full))
        except OSError:
            return ("link", "?")
    if not stat.S_ISREG(info.st_mode):
        return ("other", str(stat.S_IFMT(info.st_mode)))
    try:
        held = snapshot(top, path, limit)
    except OSError as error:
        return ("unreadable", error.strerror or str(error))
    return ("file", hashlib.sha256(held.data).hexdigest())


def set_mode(top: str, path: str, mode: int) -> bool:
    """Give an ordinary file below `top` the permission bits `mode`, through its open descriptor, without following a link."""
    full = os.path.join(top, path)
    try:
        if os.path.realpath(full) != full:
            return False
        descriptor = os.open(full, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0))
    except OSError:
        return False
    try:
        if not stat.S_ISREG(os.fstat(descriptor).st_mode):
            return False
        os.fchmod(descriptor, mode)
        return True
    except OSError:
        return False
    finally:
        os.close(descriptor)
