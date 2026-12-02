"""What fixapply.py keeps between runs, and the lock that lets only one run at a time change a repository.

Both live in the `fixapply` folder of the git directory (`<git dir>/<name>-fixapply/`), a place git itself ignores and a commit never holds, so nothing here is ever
part of the working tree:

- `lock`: held with a non-blocking `lockf` for the whole run of `apply` or `undo`, so a second run on the same repository
  refuses instead of racing the first; the operating system drops it when the process ends, so a crash leaves no stale lock;
- `<plan hash>.json`: the state of one plan: the commits made (with their parents, trees and the blobs of each file before
  and after), failures, and an `intent` written just before a commit is made so an interrupted run is recognised;
- `<plan hash>.report.txt`: the detail a summary must not echo: what each step ran and the last part of what each tool and
  test command printed, with every control character spelled out.

Files are written whole into a new file of their own and renamed into place. A path in this folder that is a link, or a
folder that is not a folder, is refused.

POSIX only. Standard library only.
"""
from __future__ import annotations

import fcntl
import json
import os
import re
import stat
import time
from typing import Dict, List, Optional

import _config
import fixplan

FOLDER = f"{_config.NAME}-fixapply"
MAX_STATE_BYTES = 16 * 1024 * 1024
STATE_NAME = re.compile(r"^([0-9a-f]{64})\.json$")
OUTPUT_LIMIT = 32 * 1024


class StateError(Exception):
    pass


class Locked(StateError):
    pass


def atomic_write(path: str, data: bytes) -> None:
    temporary = f"{path}.tmp{os.getpid()}"
    descriptor = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0), 0o600)
    try:
        with os.fdopen(descriptor, "wb") as handle:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, path)
    except BaseException:
        try:
            os.unlink(temporary)
        except OSError:
            pass
        raise
    folder = os.open(os.path.dirname(path), os.O_RDONLY)
    try:
        os.fsync(folder)
    finally:
        os.close(folder)


class Store:
    def __init__(self, git_dir: str):
        self.folder = os.path.join(git_dir, FOLDER)
        self.lock_handle: Optional[int] = None

    def exists(self) -> bool:
        """Whether the folder is there; a link or a file in its place is an error, so nothing is ever read or written through one."""
        try:
            info = os.lstat(self.folder)
        except FileNotFoundError:
            return False
        except OSError as error:
            raise StateError(f"cannot look at {fixplan.show(self.folder)}: {error.strerror or error}") from None
        if not stat.S_ISDIR(info.st_mode):
            raise StateError(f"{fixplan.show(self.folder)} is not a folder (a link or a file is in its place); remove it first")
        return True

    def ensure(self) -> None:
        """Create the folder (private to the user) or confirm it is one."""
        if not self.exists():
            try:
                os.mkdir(self.folder, 0o700)
            except OSError as error:
                raise StateError(f"cannot create {fixplan.show(self.folder)}: {error.strerror or error}") from None

    def acquire(self) -> None:
        self.ensure()
        path = os.path.join(self.folder, "lock")
        try:
            handle = os.open(path, os.O_RDWR | os.O_CREAT | getattr(os, "O_NOFOLLOW", 0), 0o600)
        except OSError as error:
            raise StateError(f"cannot open the lock {fixplan.show(path)}: {error.strerror or error}") from None
        try:
            fcntl.lockf(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            os.close(handle)
            raise Locked("another fixapply.py is running on this repository (its lock is held); wait for it to finish") from None
        self.lock_handle = handle

    def live(self) -> bool:
        """Whether another process holds the lock now. Looks only: it creates nothing and keeps nothing."""
        if not self.exists():
            return False
        try:
            handle = os.open(os.path.join(self.folder, "lock"), os.O_RDWR | getattr(os, "O_NOFOLLOW", 0))
        except OSError:
            return False
        try:
            try:
                fcntl.lockf(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except OSError:
                return True
            fcntl.lockf(handle, fcntl.LOCK_UN)
            return False
        finally:
            os.close(handle)

    def release(self) -> None:
        if self.lock_handle is not None:
            try:
                fcntl.lockf(self.lock_handle, fcntl.LOCK_UN)
            finally:
                os.close(self.lock_handle)
                self.lock_handle = None

    def path(self, digest: str, suffix: str = ".json") -> str:
        return os.path.join(self.folder, digest + suffix)

    def find(self, prefix: str) -> List[str]:
        """The plan hashes with a state file here that begin with `prefix`."""
        if not self.exists():
            return []
        try:
            names = os.listdir(self.folder)
        except OSError:
            return []
        return sorted(m.group(1) for m in map(STATE_NAME.match, names) if m and m.group(1).startswith(prefix))

    def load(self, digest: str) -> Optional[dict]:
        if not self.exists():
            return None
        path = self.path(digest)
        try:
            info = os.lstat(path)
        except FileNotFoundError:
            return None
        except OSError as error:
            raise StateError(f"cannot read {fixplan.show(path)}: {error.strerror or error}") from None
        if not stat.S_ISREG(info.st_mode) or info.st_size > MAX_STATE_BYTES:
            raise StateError(f"{fixplan.show(path)} is not an ordinary file of a sane size")
        try:
            with open(path, "rb") as handle:
                data = json.loads(handle.read().decode("utf-8"))
        except (OSError, ValueError, RecursionError):
            raise StateError(f"{fixplan.show(path)} is not valid state; it is not read, and nothing is changed") from None
        if not isinstance(data, dict) or data.get("version") != 1 or data.get("plan") != digest:
            raise StateError(f"{fixplan.show(path)} is not the state of this plan; it is not read, and nothing is changed")
        return data

    def save(self, digest: str, state: dict) -> None:
        self.ensure()
        atomic_write(self.path(digest), (json.dumps(state, indent=2, sort_keys=True) + "\n").encode("utf-8"))


def clean_output(data: bytes) -> str:
    """Text for the report from bytes a program printed: every control character is spelled out, line breaks kept."""
    lines = data.decode("utf-8", "replace").split("\n")
    return "\n".join(fixplan.show(line) for line in lines)


class Report:
    """The detail of a run: what each step ran, and the tail of what each program printed. Written to the report file."""

    def __init__(self, digest: str):
        self.digest = digest
        self.parts: List[str] = [f"fixapply report for plan {digest}"]

    def add(self, title: str, body: str = "") -> None:
        self.parts.append(f"\n== {time.strftime('%Y-%m-%d %H:%M:%S')} {fixplan.show(title)}" + (f"\n{body}" if body else ""))

    def output(self, title: str, data: bytes, truncated: bool, extra: str = "") -> None:
        tail = clean_output(data[-OUTPUT_LIMIT:])
        note = " (only the last part is kept)" if truncated or len(data) > OUTPUT_LIMIT else ""
        self.add(f"{title}{note}", (extra + "\n" if extra else "") + tail)

    def write(self, store: Store) -> str:
        store.ensure()
        path = store.path(self.digest, ".report.txt")
        atomic_write(path, ("\n".join(self.parts) + "\n").encode("utf-8"))
        return path


def new_state(digest: str, plan_fields: Dict[str, object]) -> dict:
    return {"version": 1, "plan": digest, "commits": [], "failures": [], "intent": None, "undone": [], **plan_fields}
