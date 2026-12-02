"""Read a bounded slice of a repository's history for conventions.py. Read-only, no network.

One `git log` process streams the patches of the newest commits, without merges, for the files of the
languages the practices read. It starts through _safegit, so no program the repository's config names
runs and a partial clone is not read (its missing patches would be fetched). This module turns the
stream into events and stops at the caps it is given:

    ("commit", hash, author, timestamp)   a new commit starts; the newest comes first
    ("path", path)                        the commit added the file `path`, or renamed one to it
    ("line", path, text)                  the commit added or changed a line of `path`

`author` is the commit author's email as the repository's .mailmap maps it, lowercased;
conventions.py only ever counts distinct authors and prints no name or email. A
shallow clone's boundary commits look as if they added every file, so they are left out
altogether (they are not commits of the window). Nothing here writes to the repository.
"""
from __future__ import annotations

import os
import re
import subprocess
import threading
from typing import Iterable, Iterator, List, NamedTuple, Optional, Set, Tuple

import _safegit

CHUNK = 65536
COMMIT_MARK = "\x1e"
FIELD_MARK = "\x1f"
MAX_LINE = 1000
ESCAPES = {"a": 7, "b": 8, "t": 9, "n": 10, "v": 11, "f": 12, "r": 13, '"': 34, "\\": 92}
RAW_LINE = re.compile(r"^:\d+ \d+ [0-9a-f]+ [0-9a-f]+ ([A-Z])\d*\t(.*)$")


class Probe(NamedTuple):
    available: bool
    commits: bool
    shallow: bool
    boundary: Set[str]
    note: str
    partial: bool = False


class Stopped(NamedTuple):
    reason: str  # "", "commits", "bytes" or "time"
    bytes_read: int


def _git(root: str, *args: str) -> Optional[str]:
    result = _safegit.run(root, *args)
    return result.out.decode("utf-8", "replace") if result.code == 0 else None


def _partial_clone(root: str) -> bool:
    """Whether objects may be missing here and left to a remote to supply (a blobless or treeless clone)."""
    result = _safegit.run(root, "config", "--get-regexp", r"^(extensions\.partialclone|remote\..*\.promisor)$")
    for line in result.out.decode("utf-8", "replace").splitlines():
        key, _, value = line.partition(" ")
        if key.lower() == "extensions.partialclone" or value.strip().lower() in ("true", "yes", "on", "1"):
            return True
    return False


def probe(root: str) -> Probe:
    """Whether `root` is a git work tree with commits, whether the clone is shallow, and whether it is partial."""
    found = _safegit.run(root, "rev-parse", "--is-inside-work-tree", "--is-shallow-repository", "--git-path", "shallow")
    lines = found.out.decode("utf-8", "replace").split("\n") if found.code == 0 else []
    if len(lines) < 3 or lines[0] != "true":
        absent = found.code != 0 and "not a git repository" not in found.err
        return Probe(False, False, False, set(), "git could not read this repository" if absent else "no git repository here")
    if _git(root, "rev-parse", "--verify", "-q", "HEAD") is None:
        return Probe(True, False, False, set(), "the repository has no commits yet")
    shallow = lines[1] == "true"
    boundary: Set[str] = set()
    if shallow:
        try:
            with open(os.path.join(root, lines[2]), encoding="utf-8") as handle:
                boundary = {line.strip() for line in handle if line.strip()}
        except OSError:
            pass
    if _partial_clone(root):
        return Probe(True, True, shallow, boundary, "partial clone: older patches are not stored here and would have to be "
                     "fetched, so the history was not read", partial=True)
    return Probe(True, True, shallow, boundary, "")


def untracked_count(root: str, scope: Optional[str]) -> Optional[int]:
    """How many files git does not track and does not ignore, under `scope`; None when git cannot say."""
    result = _safegit.run(root, "ls-files", "--others", "--exclude-standard", "-z", "--", f":(literal){scope}" if scope else ".")
    return len([name for name in result.out.split(b"\0") if name]) if result.code == 0 else None


def unquote(text: str) -> str:
    """Undo git's C-style quoting of a path that holds a tab, quote, backslash or control byte."""
    if not (len(text) >= 2 and text[0] == '"' and text[-1] == '"'):
        return text
    raw, out, i = text[1:-1], bytearray(), 0
    while i < len(raw):
        char = raw[i]
        if char != "\\" or i + 1 >= len(raw):
            out += char.encode("utf-8", "surrogateescape")
            i += 1
            continue
        nxt = raw[i + 1]
        octal = re.match(r"[0-7]{1,3}", raw[i + 1:])
        if octal:
            out.append(int(octal.group(), 8) & 0xFF)
            i += 1 + len(octal.group())
        else:
            out.append(ESCAPES.get(nxt, ord(nxt) & 0xFF))
            i += 2
    return out.decode("utf-8", "surrogateescape")


def _new_path(header: str) -> Optional[str]:
    """The file a `+++ ` header names, or None for /dev/null."""
    name = unquote(header[4:].rstrip("\n").split("\t")[0])
    if name == "/dev/null":
        return None
    return name[2:] if name.startswith("b/") else name


GLOB_MAGIC = re.compile(r"[*?\[\]\\]")


def pathspecs(scope: Optional[str], scope_is_dir: bool, extensions: Iterable[str], excluded_dirs: Iterable[str],
              excluded_names: Iterable[str]) -> List[str]:
    """What `git log` is asked to read: files with these extensions under `scope`, minus these directories and names.

    A scope that is a file, or a directory whose name holds glob characters, is passed literally with no
    extension filter; the caller drops the paths it does not read.
    """
    skip = [f":(exclude,icase,glob)**/{name}/**" for name in sorted(excluded_dirs)]
    skip += [f":(exclude,icase,glob)**/{name}" for name in sorted(excluded_names)]
    wanted = sorted(extensions)
    if scope and (GLOB_MAGIC.search(scope) or not scope_is_dir):
        return [f":(literal){scope}", *skip]
    base = f"{scope}/" if scope else ""
    return [f":(icase,glob){base}**/*{ext}" for ext in wanted] + skip


def events(root: str, specs: List[str], max_commits: int, max_bytes: int, timeout: float,
           boundary: Set[str], done: List[Stopped]) -> Iterator[Tuple]:
    """Stream the events of up to `max_commits` commits; the last item of `done` says why it stopped."""
    command = _safegit.command(
        root, "log", f"-n{max_commits + 1 + len(boundary)}", "--no-merges", "--no-color", "--no-ext-diff", "--no-textconv",
        "--no-show-signature", "--src-prefix=a/", "--dst-prefix=b/", "--root", "--text",
        "-p", "--raw", "-U0", "--find-renames", "--relative",
        f"--format={COMMIT_MARK}%H{FIELD_MARK}%aE{FIELD_MARK}%at", "HEAD", "--", *specs,
    )
    total, commits, reason = 0, 0, ""
    try:
        proc = subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, env=_safegit.env())
    except OSError:
        done.append(Stopped("git", 0))
        return
    timed_out = threading.Event()

    def expire() -> None:
        timed_out.set()
        proc.kill()

    timer = threading.Timer(timeout, expire)
    timer.start()
    try:
        in_hunk, path, skip, long_tail = False, None, False, False
        while True:
            raw = proc.stdout.readline(CHUNK)
            if not raw:
                break
            total += len(raw)
            if total > max_bytes:
                reason = "bytes"
                break
            whole = raw.endswith(b"\n")
            if long_tail:
                long_tail = not whole
                continue
            if not whole and len(raw) >= CHUNK:
                long_tail = True  # a line longer than a chunk is never a structural line, and never a short added line
                continue
            line = raw.decode("utf-8", "replace")
            if line.startswith(COMMIT_MARK):
                sha, author, stamp = (line[1:].rstrip("\n").split(FIELD_MARK) + ["", ""])[:3]
                in_hunk, path = False, None
                skip = sha in boundary
                if skip:
                    continue
                commits += 1
                if commits > max_commits:
                    reason = "commits"
                    break
                yield ("commit", sha, author.strip().lower(), int(stamp) if stamp.isdigit() else 0)
            elif skip:
                continue
            elif in_hunk and line[:1] == "+":
                added = line[1:].rstrip("\r\n")
                if path is not None and len(added) <= MAX_LINE:
                    yield ("line", path, added)
            elif line.startswith("diff --git "):
                in_hunk, path = False, None
            elif line.startswith("@@"):
                in_hunk = True
            elif line.startswith("+++ ") and not in_hunk:
                path = _new_path(line)
            elif line[:1] == ":" and not in_hunk:
                found = RAW_LINE.match(line.rstrip("\n"))
                if found and found.group(1) in ("A", "C", "R"):
                    yield ("path", unquote(found.group(2).split("\t")[-1]))
        if not reason:
            proc.wait()
            reason = "time" if timed_out.is_set() else ("git" if proc.returncode else "")
    finally:
        timer.cancel()
        proc.kill()
        proc.stdout.close()
        proc.wait()
        done.append(Stopped(reason, total))
