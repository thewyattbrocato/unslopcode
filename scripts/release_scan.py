#!/usr/bin/env python3
"""Scan a git repository's tree and its whole history for what must not be published, and report it without repeating it.

    release_scan.py [--repo DIR] [--ref REF ...] [--patterns-file FILE] [--no-tree] [--no-history]
                    [--allow-email PATTERN ...] [--allowlist FILE | --no-allowlist]
                    [--max-blob-bytes N] [--json] [--limit N] [--list-patterns]

What it reads, all of it, with plain git plumbing and the standard library:
  tree       every file a commit would hold now (tracked files and untracked files that are not ignored), read from
             disk; a symlink is read as the text of the link and never followed
  history    every blob of every commit reachable from the given refs (default: every branch, tag, remote branch and
             note ref), every commit message, author and committer name and email and any other commit header, every
             tag annotation and tagger, every ref name, and every path a commit ever held, including renamed ones

What it looks for:
  built in   private path patterns (home folders of any user, `~user` homes, paths on a mounted volume under /Volumes or
             /mnt, temp folders) and email addresses that are not on a
             reserved domain (RFC 2606) or given to --allow-email. Nothing else is built in: the shapes of your own
             internal identifiers (task ids, branch names, tool folders) go in the patterns file, below
  patterns   the terms in --patterns-file, one per line: `#` starts a comment; a plain line is a literal term,
             matched case-insensitively with no, or any number of, spaces, dots, dashes or underscores between its
             words, all on one line (so `Some Name` also finds SomeName and github.com/somename/x, but not the two
             words on two lines: a line break does not join them); a line starting
             `re:` is a regular expression (case-insensitive). An optional `[category]` first names the category:
             `[employer] Some Name`, `[book] re:Some Title.*`. The same line shape holds the naming schemes of your own
             tooling, with any label you like: `[task-id] re:proj-[a-z0-9-]+-[0-9]+`, `[branch-name] re:team/[a-z0-9/_-]+`.
             A hit from such a line is reported under its label and is never let through by the allowlist. The file must
             be outside the repository, because the terms must never be committed; the repository itself holds none.
             With no patterns file the scan still runs, with the built-in patterns only.

  allowlist  the reviewed fixture paths in --allowlist FILE. Without it the default is release/scan-allowlist.txt as it is
             in the tree of the one ref given with --ref (none when that ref has none), never the checkout's copy; with no
             --ref the working tree's copy covers the working tree only and the history has none; with several refs there
             is none (--no-allowlist turns the default off). One entry per line, `category path-glob`; `#`
             starts a comment line. The category is one of the built-in ones (home-path, temp-path, email);
             in the glob `*` does not cross `/`, `**` does, and the whole path must match.
             An entry lets through only a built-in hit of its own category that sits in a file or a file name at a path it
             matches. It never lets through a private term, a commit message, an author or committer, a tag or a ref
             name. Each use is counted and shown in the notes.
             One other kind of entry exists, for a private term the owner has chosen to publish on one line: `approved-line
             path sha256`, the exact path (no glob) and the SHA-256, in lower-case hex, of the text of that one line with no
             line ending. It lets through the private-term hits on that line of that file, in the tree and in the history,
             and nothing else: the same term on any other line or in any other file, the same line at another path, a line
             that differs by one character, a file name, a message and a built-in hit are all still reported. The hash
             keeps the term out of the allowlist, which the scan itself reads.

What it prints: for every hit a category, a short id (the first 8 hex digits of a SHA-256 of the lower-case term, or of
the matched text for a built-in pattern), where it was (blob, worktree, path, message, author, committer,
commit-header, tag, tag-name, ref-name), the commit, the path and the line. It never prints the term, the matched text,
a line of a file or a name that holds a hit: a path or ref that holds a hit is printed as `(hidden)#<id>`. A hit in a
text file has a line number; in a file with a NUL byte it has a byte offset. `--list-patterns` prints each loaded
pattern's id, category and place in the patterns file, so an id in a report can be traced without printing a term.

Exit status: 0 nothing found, 1 at least one hit (a blob too large to scan counts), 2 a usage error or an unreadable input
(a malformed allowlist line is one: the message names the line number and never prints the line).
It never writes to the repository, never runs a program the repository configures, and reads every object as bytes.
"""
from __future__ import annotations

import argparse
import bisect
import fnmatch
import hashlib
import json
import os
import re
import subprocess
import sys
from typing import Dict, Iterable, List, NamedTuple, Optional, Sequence, Set, Tuple

DEFAULT_MAX_BLOB = 32 * 1024 * 1024
DEFAULT_LIMIT = 200
DEFAULT_NAMESPACES = ("refs/heads", "refs/tags", "refs/remotes", "refs/notes")
PRIVATE_CATEGORY = "private-term"
CHUNK = 1 << 16
BINARY_PROBE = 8000

# Folder names that are placeholders in documentation, not people.
PLACEHOLDER_NAMES = r"(?:user|username|you|yourname|name|example|me)(?![A-Za-z0-9._-])"
# Reserved domains: RFC 2606 names and the .test, .example, .invalid and .localhost top-level domains.
RESERVED_DOMAIN = re.compile(r"(?:(?:[^.]+\.)*(?:example\.(?:com|org|net)|test|example|invalid|localhost)|localhost)", re.IGNORECASE)
# Written with bracketed letters so this file does not match its own patterns when it is scanned.
BUILTIN = (
    ("home-path", "unix-home", r"(?<![A-Za-z0-9._~-])/(?:Users|home)/(?!" + PLACEHOLDER_NAMES + r")[A-Za-z0-9._-]+"),
    ("home-path", "windows-home", r"[A-Za-z]:[\\/]+Users[\\/]+(?!" + PLACEHOLDER_NAMES + r")[A-Za-z0-9._-]+"),
    ("home-path", "mounted-volume", r"(?<![A-Za-z0-9._~-])/(?:Volumes|mnt)/(?!" + PLACEHOLDER_NAMES + r")[A-Za-z0-9._-]+"),
    ("home-path", "tilde-home", r"(?<![A-Za-z0-9._~/-])~(?!" + PLACEHOLDER_NAMES + r")[A-Za-z][A-Za-z0-9._-]*/"),
    ("temp-path", "temp-folder", r"(?<![A-Za-z0-9_.-])/(?:private/)?(?:[t]mp(?![A-Za-z0-9_])|var/(?:[t]mp|folders)\b)"),
    ("temp-path", "windows-temp", r"%TE[M]P%|%T[M]P%|AppData[\\/]+Local[\\/]+Te[m]p"),
    ("email", "email", r"[A-Za-z0-9._%+-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)*\.[A-Za-z]{2,}"),
)
LINE_WHERES = ("blob", "worktree", "message")
LFS_POINTER = b"version https://git-lfs.github.com/spec/v1\n"
HEX = re.compile(r"^[0-9a-f]{40,64}$")


class ScanError(Exception):
    """A usage error or an unreadable input; the message never holds repository content."""


class Pattern(NamedTuple):
    category: str
    name: str            # a built-in pattern's name, or "<file>:<line>" for a patterns-file entry
    text: str            # the regular expression source
    private: bool        # from the patterns file: never suppressed by an allow flag
    ident: str           # the id printed for a hit; "" means the hash of the matched text (built-in patterns)
    str_rx: "re.Pattern"
    bytes_rx: Optional["re.Pattern"]
    wide_rx: Optional["re.Pattern"]  # a literal term as UTF-16, for binary files


class Hit(NamedTuple):
    category: str
    ident: str
    where: str
    commit: Optional[str]
    path: Optional[str]
    path_id: Optional[str]
    ref: Optional[str]
    ref_id: Optional[str]
    line: Optional[int]
    offset: Optional[int]


def digest(text: str) -> str:
    return hashlib.sha256(text.lower().encode("utf-8")).hexdigest()[:8]


def short_path_id(name: str) -> str:
    return hashlib.sha1(name.encode("utf-8", "surrogateescape")).hexdigest()[:8]


def words_regex(term: str) -> str:
    """The words of a literal term with no, or any number of, spaces, dots, dashes or underscores between them.

    The words must sit on one line: a line break (LF or CR) is not a separator, so the last word of one line and the first
    word of the next never read as a title. The cost is that a title a text wraps over two lines is not found."""
    return r"(?:[^\S\r\n]|[_.\-])*".join(re.escape(word) for word in term.split())


def compile_pattern(category: str, name: str, text: str, private: bool, ident: str, literal: Optional[str] = None) -> Pattern:
    str_rx = re.compile(text, re.IGNORECASE | re.MULTILINE)
    bytes_rx: Optional["re.Pattern"]
    try:
        bytes_rx = re.compile(text.encode("utf-8"), re.IGNORECASE | re.MULTILINE)
    except re.error:
        bytes_rx = None
    wide_rx = None
    if literal is not None:
        separator = b"(?:[ \\t_.\\-]\\x00)*"
        wide_rx = re.compile(separator.join(b"".join(re.escape(ch.encode("utf-16-le")) for ch in word)
                                            for word in literal.split()), re.IGNORECASE)
    return Pattern(category, name, text, private, ident, str_rx, bytes_rx, wide_rx)


def builtin_patterns() -> List[Pattern]:
    return [compile_pattern(category, name, text, False, "") for category, name, text in BUILTIN]


TAG = re.compile(r"^\[([A-Za-z0-9-]{1,24})\]\s*(.*)$")


def load_patterns(path: str, repo_top: Optional[str]) -> List[Pattern]:
    """The patterns file: literal terms and `re:` lines, each with an optional `[category]`."""
    real = os.path.realpath(path)
    if repo_top and (real == repo_top or real.startswith(repo_top + os.sep)):
        raise ScanError("the patterns file is inside the repository; keep it outside so it can never be committed")
    try:
        with open(real, "rb") as handle:
            raw = handle.read()
    except OSError:
        raise ScanError("cannot read the patterns file")
    found: List[Pattern] = []
    for number, line in enumerate(raw.decode("utf-8", "replace").splitlines(), 1):
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        category = PRIVATE_CATEGORY
        match = TAG.match(stripped)
        if match:
            category, stripped = match.group(1).lower(), match.group(2).strip()
            if not stripped:
                raise ScanError(f"patterns file line {number}: a category with no term")
        name = f"patterns:{number}"
        if stripped.startswith("re:"):
            source = stripped[3:]
            try:
                rx = re.compile(source, re.IGNORECASE | re.MULTILINE)
            except re.error:
                raise ScanError(f"patterns file line {number}: not a valid regular expression")
            if rx.search(""):
                raise ScanError(f"patterns file line {number}: the expression matches empty text, so it would match everywhere")
            found.append(compile_pattern(category, name, source, True, digest("re:" + source)))
        else:
            term = " ".join(stripped.split())
            found.append(compile_pattern(category, name, words_regex(term), True, digest(term), literal=term))
    if not found:
        raise ScanError("the patterns file has no terms (only comments or blank lines)")
    return found


class Allow:
    """What a run lets through, and a count of what each flag let through, so nothing is silent."""

    def __init__(self, emails: Sequence[str]):
        self.emails = [("*" + e if e.startswith("@") else e).lower() for e in emails]
        self.counts: Dict[str, int] = {}

    def suppressed(self, pattern: Pattern, matched: str) -> bool:
        return pattern.name == "email" and self._email(matched)

    def _email(self, address: str) -> bool:
        domain = address.rsplit("@", 1)[1]
        if RESERVED_DOMAIN.fullmatch(domain):
            return True
        for pattern in self.emails:
            if fnmatch.fnmatchcase(address.lower(), pattern):
                self.counts["--allow-email " + pattern] = self.counts.get("--allow-email " + pattern, 0) + 1
                return True
        return False


ALLOWLIST_PATH = "release/scan-allowlist.txt"
BUILTIN_CATEGORIES = frozenset(category for category, _, _ in BUILTIN)


def glob_regex(glob: str) -> "re.Pattern":
    """`*` is any run of characters but `/`, `**` is any run at all, everything else is itself."""
    parts = re.split(r"(\*\*|\*)", glob)
    return re.compile("".join(".*" if part == "**" else "[^/]*" if part == "*" else re.escape(part) for part in parts),
                      re.DOTALL)


def line_digest(line: str) -> str:
    """The SHA-256, in lower-case hex, of one line's text without its line ending."""
    return hashlib.sha256(line.rstrip("\r").encode("utf-8", "surrogateescape")).hexdigest()


class PathAllowlist:
    """Reviewed fixture paths: a built-in hit in a file or a file name is let through when an entry of its own category
    matches the whole path. Counted, so nothing is silent."""

    def __init__(self, entries: Sequence[Tuple[str, "re.Pattern"]] = (), lines: Sequence[Tuple[str, str]] = ()):
        self.entries = list(entries)
        self.lines = set(lines)  # (path, sha256 of one line's text) the owner has approved for a private term
        self.count = 0

    def approves(self, path: Optional[str], line: str) -> bool:
        """A private-term hit on exactly an approved line of exactly its path."""
        if path is None:
            return False
        if (path, line_digest(line)) in self.lines:
            self.count += 1
            return True
        return False

    def covers(self, pattern: Pattern, path: Optional[str]) -> bool:
        if pattern.private or path is None:
            return False
        for category, rx in self.entries:
            if category == pattern.category and rx.fullmatch(path):
                self.count += 1
                return True
        return False


def parse_allowlist(raw: bytes) -> PathAllowlist:
    """The allowlist text: `category path-glob` per line; blank lines and `#` comment lines are skipped."""
    entries, lines = [], []
    for number, line in enumerate(raw.decode("utf-8", "replace").splitlines(), 1):
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        words = stripped.split()
        if words[0] == "approved-line":
            if len(words) != 3 or "*" in words[1] or not re.fullmatch(r"[0-9a-f]{64}", words[2]):
                raise ScanError(f"allowlist line {number}: not `approved-line path sha256` (a path with no wildcard, a lower-case hex hash)")
            lines.append((words[1], words[2]))
            continue
        if len(words) != 2:
            raise ScanError(f"allowlist line {number}: not `category path-glob`")
        if words[0] not in BUILTIN_CATEGORIES:
            raise ScanError(f"allowlist line {number}: not a built-in category")
        entries.append((words[0], glob_regex(words[1])))
    return PathAllowlist(entries, lines)


def read_file(path: str) -> bytes:
    try:
        with open(path, "rb") as handle:
            return handle.read()
    except OSError:
        raise ScanError("cannot read the allowlist file")


def resolve_allowlist(git: "Git", top: str, refs: Optional[Sequence[str]], explicit: Optional[str],
                      disabled: bool) -> Tuple[PathAllowlist, PathAllowlist, Optional[str]]:
    """(the list for the working tree, the list for the history, a note when a default was left out).

    The one given wins, for both. Otherwise the default is the list inside the tree that is scanned: the one ref's own
    copy when one is given (none when that ref has none), none for several refs, and with no ref the working tree's own
    file for the working tree only, because the history of every ref is scanned then and the checkout's list is not in it."""
    if disabled:
        return PathAllowlist(), PathAllowlist(), None
    if explicit is not None:
        both = parse_allowlist(read_file(explicit))
        return both, both, None
    if not refs:
        default = os.path.join(top, *ALLOWLIST_PATH.split("/"))
        if not os.path.isfile(default):
            return PathAllowlist(), PathAllowlist(), None
        return (parse_allowlist(read_file(default)), PathAllowlist(),
                "no --ref was given, so the working tree's allowlist covers only the working tree and the history was scanned with none")
    if len(refs) > 1:
        return (PathAllowlist(), PathAllowlist(),
                "several refs were given, so no default allowlist was read; pass --allowlist FILE to use one")
    if refs[0].startswith("-"):
        raise ScanError("a ref may not start with a dash")
    try:
        raw = git.run("cat-file", "blob", f"{refs[0]}:{ALLOWLIST_PATH}")
    except ScanError:
        return PathAllowlist(), PathAllowlist(), None
    both = parse_allowlist(raw)
    return both, both, None


class Report:
    def __init__(self) -> None:
        self.hits: List[Hit] = []
        self.notes: List[str] = []
        self.stats: Dict[str, int] = {"tree_files": 0, "commits": 0, "blobs": 0, "refs": 0, "tags": 0}
        self._seen: Set[Hit] = set()

    def add(self, hit: Hit) -> None:
        if hit not in self._seen:
            self._seen.add(hit)
            self.hits.append(hit)

    def note(self, text: str) -> None:
        if text not in self.notes:
            self.notes.append(text)


class Matcher:
    """Runs every pattern over text or bytes and yields (pattern, ident, line, offset)."""

    def __init__(self, patterns: Sequence[Pattern], allow: Allow):
        self.patterns = list(patterns)
        self.allow = allow

    def ident(self, pattern: Pattern, matched: str) -> str:
        return pattern.ident or digest(matched)

    def in_text(self, text: str) -> List[Tuple[Pattern, str, int]]:
        starts: Optional[List[int]] = None
        found: List[Tuple[Pattern, str, int]] = []
        seen: Set[Tuple[str, str, int]] = set()
        for pattern in self.patterns:
            for match in pattern.str_rx.finditer(text):
                matched = match.group(0)
                if self.allow.suppressed(pattern, matched):
                    continue
                if starts is None:
                    starts = [m.start() + 1 for m in re.finditer("\n", text)]
                line = bisect.bisect_right(starts, match.start()) + 1
                ident = self.ident(pattern, matched)
                key = (pattern.category, ident, line)
                if key not in seen:
                    seen.add(key)
                    found.append((pattern, ident, line))
        return found

    def in_bytes(self, data: bytes) -> List[Tuple[Pattern, str, int]]:
        found: List[Tuple[Pattern, str, int]] = []
        seen: Set[Tuple[str, str, int]] = set()
        for pattern in self.patterns:
            for rx, wide in ((pattern.bytes_rx, False), (pattern.wide_rx, True)):
                if rx is None:
                    continue
                for match in rx.finditer(data):
                    raw = match.group(0)
                    matched = raw.decode("utf-16-le", "replace") if wide else raw.decode("utf-8", "replace")
                    if self.allow.suppressed(pattern, matched):
                        continue
                    ident = self.ident(pattern, matched)
                    key = (pattern.category, ident, match.start())
                    if key not in seen:
                        seen.add(key)
                        found.append((pattern, ident, match.start()))
        return found

    def clean(self, text: str) -> bool:
        """True when the text holds no hit, so it is safe to print."""
        return not self.in_text(text)


class Git:
    """Read-only git: plumbing only, nothing the repository configures is run, nothing is written."""

    def __init__(self, directory: str):
        env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
        env.update(GIT_OPTIONAL_LOCKS="0", GIT_TERMINAL_PROMPT="0", GIT_NO_REPLACE_OBJECTS="1", GIT_CONFIG_NOSYSTEM="1",
                   LC_ALL="C")
        self.env = env
        self.base = ["git", "--no-replace-objects", "--no-optional-locks", "-c", "core.fsmonitor=false",
                     "-c", "core.untrackedCache=false", "-c", "core.quotePath=false", "-c", "core.hooksPath=" + os.devnull,
                     "-C", directory]

    def run(self, *args: str, data: Optional[bytes] = None) -> bytes:
        try:
            done = subprocess.run(self.base + list(args), input=data, capture_output=True, env=self.env)
        except OSError:
            raise ScanError("git is not available")
        if done.returncode != 0:
            raise ScanError(f"git {args[0]} failed")
        return done.stdout

    def popen(self, *args: str) -> "subprocess.Popen[bytes]":
        return subprocess.Popen(self.base + list(args), stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                stderr=subprocess.DEVNULL, env=self.env)


class CatFile:
    """One long-lived `git cat-file --batch`: objects come back as bytes, large ones cut at the bound."""

    def __init__(self, git: Git, limit: int):
        self.limit = limit
        self.proc = git.popen("cat-file", "--batch")

    def read(self, sha: str) -> Tuple[Optional[str], bytes, int]:
        """(type, the first `limit` bytes, the full size); type is None for an object that is missing."""
        assert self.proc.stdin is not None and self.proc.stdout is not None
        self.proc.stdin.write(sha.encode() + b"\n")
        self.proc.stdin.flush()
        header = self.proc.stdout.readline().split()
        if len(header) != 3:
            return None, b"", 0
        kind, size = header[1].decode(), int(header[2])
        keep, rest = min(size, self.limit), size
        parts, got = [], 0
        while rest > 0:
            piece = self.proc.stdout.read(min(CHUNK, rest))
            if not piece:
                raise ScanError("git cat-file ended early")
            rest -= len(piece)
            if got < keep:
                parts.append(piece[: keep - got])
                got += len(parts[-1])
        self.proc.stdout.read(1)
        return kind, b"".join(parts), size

    def close(self) -> None:
        if self.proc.stdin:
            self.proc.stdin.close()
        self.proc.wait()


def top_level(directory: str) -> str:
    if not os.path.isdir(directory):
        raise ScanError("the repository folder does not exist")
    try:
        top = Git(directory).run("rev-parse", "--show-toplevel").decode("utf-8", "surrogateescape").strip()
    except ScanError:
        raise ScanError("not a git repository")
    return os.path.realpath(top)


def quiet_top(directory: str) -> Optional[str]:
    try:
        return top_level(directory)
    except ScanError:
        return None


def looks_binary(data: bytes) -> bool:
    return b"\x00" in data[:BINARY_PROBE]


class Scanner:
    def __init__(self, repo: str, patterns: Sequence[Pattern], allow: Allow, max_blob: int,
                 allowlist: Optional[PathAllowlist] = None, history_allowlist: Optional[PathAllowlist] = None):
        self.top = top_level(repo)
        self.git = Git(self.top)
        self.matcher = Matcher(patterns, allow)
        self.allowlist = allowlist or PathAllowlist()
        self.history_allowlist = history_allowlist or PathAllowlist()
        self.max_blob = max_blob
        self.report = Report()

    # ---------------------------------------------------------------- locations
    def shown(self, name: str) -> Tuple[Optional[str], str]:
        """(the name when it holds no hit, its id)."""
        return (name if self.matcher.clean(name) else None), short_path_id(name)

    def record(self, found, where: str, *, commit: Optional[str] = None, path: Optional[str] = None,
               ref: Optional[str] = None, binary: bool = False, text: Optional[str] = None) -> None:
        listed = self.allowlist if commit == "worktree" else self.history_allowlist
        text_lines = None
        for pattern, ident, position in found:
            if listed.covers(pattern, path):
                continue
            if text is not None and pattern.private and listed.lines:
                if text_lines is None:
                    text_lines = text.split("\n")
                if listed.approves(path, text_lines[position - 1]):
                    continue
            if where not in LINE_WHERES and not binary:
                position = None
            shown_path = path_id = shown_ref = ref_id = None
            if path is not None:
                shown_path, path_id = self.shown(path)
            if ref is not None:
                shown_ref, ref_id = self.shown(ref)
            self.report.add(Hit(pattern.category, ident, where, commit, shown_path, path_id, shown_ref, ref_id,
                                None if binary else position, position if binary else None))

    def scan_text(self, text: str, where: str, **where_args) -> None:
        self.record(self.matcher.in_text(text), where, **where_args)

    def scan_data(self, data: bytes, where: str, **where_args) -> None:
        if looks_binary(data):
            self.record(self.matcher.in_bytes(data), where, binary=True, **where_args)
        else:
            text = data.decode("utf-8", "replace")
            self.record(self.matcher.in_text(text), where, text=text, **where_args)

    def unscanned(self, where: str, **where_args) -> None:
        self.report.add(Hit("unscanned", digest("unscanned"), where, where_args.get("commit"),
                            *self._path_fields(where_args.get("path")), None, None, None, None))

    def _path_fields(self, path: Optional[str]):
        if path is None:
            return None, None
        return self.shown(path)

    # ---------------------------------------------------------------- the working tree
    def scan_tree(self) -> None:
        listing = self.git.run("ls-files", "-z", "--cached", "--others", "--exclude-standard")
        names = sorted({n.decode("utf-8", "surrogateescape") for n in listing.split(b"\0") if n})
        for name in names:
            self.scan_text(name, "path", commit="worktree", path=name)
            full = os.path.join(self.top, name)
            try:
                if os.path.islink(full):
                    data = os.readlink(full).encode("utf-8", "surrogateescape")
                elif os.path.isfile(full):
                    with open(full, "rb") as handle:
                        data = handle.read(self.max_blob + 1)
                    if len(data) > self.max_blob:
                        self.unscanned("worktree", commit="worktree", path=name)
                        data = data[: self.max_blob]
                else:
                    continue
            except OSError:
                self.unscanned("worktree", commit="worktree", path=name)
                continue
            self.report.stats["tree_files"] += 1
            self.scan_data(data, "worktree", commit="worktree", path=name)

    # ---------------------------------------------------------------- the history
    def ref_entries(self, refs: Optional[Sequence[str]]) -> List[Tuple[Optional[str], str]]:
        """(full ref name or None for a bare id, object id) for each ref to scan."""
        entries: List[Tuple[Optional[str], str]] = []
        if refs is None:
            out = self.git.run("for-each-ref", "--format=%(refname)%00%(objectname)", *DEFAULT_NAMESPACES)
            for line in out.decode("utf-8", "surrogateescape").splitlines():
                name, _, sha = line.partition("\0")
                entries.append((name, sha))
            return entries
        for ref in refs:
            if ref.startswith("-") or not ref:
                raise ScanError("a ref may not start with a dash")
            try:
                sha = self.git.run("rev-parse", "--verify", "--quiet", "--end-of-options", ref).decode().strip()
            except ScanError:
                raise ScanError("a given ref does not exist")
            if not HEX.match(sha):
                raise ScanError("a given ref does not exist")
            name = self.git.run("rev-parse", "--symbolic-full-name", "--end-of-options", ref).decode(
                "utf-8", "surrogateescape").strip()
            entries.append((name or None, sha))
        return entries

    def scan_history(self, refs: Optional[Sequence[str]]) -> None:
        entries = self.ref_entries(refs)
        self.report.stats["refs"] = len([e for e in entries if e[0]])
        cat = CatFile(self.git, self.max_blob)
        try:
            tips: List[str] = []
            loose_blobs: List[str] = []
            for name, sha in entries:
                if name:
                    self.scan_text(name, "ref-name", ref=name)
                self.follow(cat, name, sha, tips, loose_blobs)
            if not tips and not loose_blobs:
                self.report.note("no commits to scan: the refs are empty")
            commits = self.commit_list(tips)
            self.report.stats["commits"] = len(commits)
            for sha in commits:
                self.scan_commit(cat, sha)
            introduced = self.introductions(commits)
            self.scan_blobs(cat, introduced, loose_blobs)
        finally:
            cat.close()

    def follow(self, cat: CatFile, name: Optional[str], sha: str, tips: List[str], loose: List[str]) -> None:
        """Peel a ref: scan each tag object on the way, and collect the commit or blob at the end."""
        seen: Set[str] = set()
        while sha not in seen and len(seen) < 32:
            seen.add(sha)
            kind, data, _ = cat.read(sha)
            if kind == "commit":
                if sha not in tips:
                    tips.append(sha)
                return
            if kind == "blob":
                loose.append(sha)
                return
            if kind != "tag":
                self.report.note("a ref points at an object that is not a commit, tag or blob; it was not scanned")
                return
            self.report.stats["tags"] += 1
            sha = self.scan_tag(data, name)

    def scan_tag(self, raw: bytes, name: Optional[str]) -> str:
        head, _, message = raw.partition(b"\n\n")
        target = ""
        for line in head.decode("utf-8", "surrogateescape").split("\n"):
            key, _, value = line.partition(" ")
            if key == "object":
                target = value.strip()
            elif key == "tag":
                self.scan_text(value, "tag-name", ref=name)
            elif key == "tagger":
                self.scan_text(value, "tag", ref=name)
        self.scan_text(message.decode("utf-8", "replace"), "tag", ref=name)
        return target

    def commit_list(self, tips: Sequence[str]) -> List[str]:
        if not tips:
            return []
        out = self.git.run("rev-list", "--topo-order", "--reverse", "--stdin", data=("\n".join(tips) + "\n").encode())
        return out.decode().split()

    def scan_commit(self, cat: CatFile, sha: str) -> None:
        kind, raw, _ = cat.read(sha)
        if kind != "commit":
            self.unscanned("commit-header", commit=sha[:12])
            return
        head, _, message = raw.partition(b"\n\n")
        in_signature = False
        for line in head.decode("utf-8", "surrogateescape").split("\n"):
            if line.startswith(" "):
                if not in_signature:
                    self.scan_text(line, "commit-header", commit=sha[:12])
                continue
            key, _, value = line.partition(" ")
            in_signature = key in ("gpgsig", "gpgsig-sha256")
            if in_signature or key in ("tree", "parent"):
                continue
            where = key if key in ("author", "committer") else "commit-header"
            self.scan_text(value, where, commit=sha[:12])
        self.scan_text(message.decode("utf-8", "replace"), "message", commit=sha[:12])

    def introductions(self, commits: Sequence[str]) -> Dict[str, List[Tuple[str, str]]]:
        """{blob id: [(commit, path)]}: each (blob, path) at the first commit that holds it, in topological order.

        A path is scanned at the same place, so a name that was renamed away is still checked."""
        if not commits:
            return {}
        out = self.git.run("diff-tree", "--stdin", "-r", "-z", "--root", "--no-renames", "-m", "--no-ext-diff",
                           "--no-textconv", data=("\n".join(commits) + "\n").encode())
        tokens = out.split(b"\0")
        found: Dict[str, List[Tuple[str, str]]] = {}
        seen: Set[Tuple[str, str]] = set()
        commit = ""
        index = 0
        while index < len(tokens):
            token = tokens[index]
            index += 1
            if token.startswith(b":"):
                meta = token[1:].decode().split()
                path = tokens[index].decode("utf-8", "surrogateescape") if index < len(tokens) else ""
                index += 1
                if len(meta) < 5 or meta[4][:1] == "D":
                    continue
                new_mode, new_sha = meta[1], meta[3]
                if (new_sha, path) in seen:
                    continue
                seen.add((new_sha, path))
                self.scan_text(path, "path", commit=commit[:12], path=path)
                if new_mode == "160000":
                    continue
                found.setdefault(new_sha, []).append((commit, path))
            elif token:
                text = token.decode().split(" ")[0]
                if HEX.match(text):
                    commit = text
        return found

    def scan_blobs(self, cat: CatFile, introduced: Dict[str, List[Tuple[str, str]]], loose: Sequence[str]) -> None:
        for sha in list(introduced) + [s for s in loose if s not in introduced]:
            kind, data, size = cat.read(sha)
            places = introduced.get(sha) or [("", "")]
            self.report.stats["blobs"] += 1
            if kind is None:
                for commit, path in places:
                    self.unscanned("blob", commit=commit[:12] or None, path=path or None)
                self.report.note("an object is missing from this repository (a shallow or partial clone), so it was not scanned")
                continue
            if data.startswith(LFS_POINTER) and size < 1024:
                self.report.note("a Git LFS pointer is in the history; the large file it names is not in git and was not scanned")
            if size > len(data):
                for commit, path in places:
                    self.unscanned("blob", commit=commit[:12] or None, path=path or None)
            for commit, path in places:
                kwargs = {"commit": commit[:12] or None, "path": path or None}
                self.scan_data(data, "blob", **kwargs)


def build_patterns(patterns_file: Optional[str], top: Optional[str]) -> List[Pattern]:
    found = builtin_patterns()
    if patterns_file:
        found += load_patterns(patterns_file, top)
    return found


def run_scan(repo: str, refs: Optional[Sequence[str]], patterns_file: Optional[str], *, tree: bool = True,
             history: bool = True, allow_emails: Sequence[str] = (),
             allowlist_file: Optional[str] = None, no_allowlist: bool = False, max_blob: int = DEFAULT_MAX_BLOB) -> Report:
    """Scan; returns the report. Raises ScanError for a usage problem."""
    top = top_level(repo)
    patterns = build_patterns(patterns_file, top)
    allow = Allow(allow_emails)
    tree_list, history_list, unresolved = resolve_allowlist(Git(top), top, refs, allowlist_file, no_allowlist)
    scanner = Scanner(top, patterns, allow, max_blob, tree_list, history_list)
    if unresolved:
        scanner.report.note(unresolved)
    if not patterns_file:
        scanner.report.note("no patterns file was given, so private terms were not checked; only the built-in patterns ran")
    if tree:
        scanner.scan_tree()
    if history:
        scanner.scan_history(refs)
    for source, count in sorted(allow.counts.items()):
        scanner.report.note(f"suppressed {count} built-in match{'es' if count != 1 else ''} by {source}")
    used = sum(each.count for each in {id(each): each for each in (tree_list, history_list)}.values())
    if used:
        scanner.report.note(f"suppressed {used} hit{'s' if used != 1 else ''} by the allowlist")
    scanner.report.hits.sort(key=lambda h: (h.where != "worktree", h.commit or "", h.where, h.path_id or "", h.ref_id or "",
                                            h.line or 0, h.offset or 0, h.category, h.ident))
    return scanner.report


def hit_dict(hit: Hit) -> Dict[str, object]:
    return {"category": hit.category, "id": hit.ident, "where": hit.where, "commit": hit.commit, "path": hit.path,
            "path_id": hit.path_id, "ref": hit.ref, "ref_id": hit.ref_id, "line": hit.line, "offset": hit.offset}


def hit_line(hit: Hit) -> str:
    parts = [f"hit category={hit.category} id={hit.ident} where={hit.where}"]
    if hit.commit:
        parts.append(f"commit={hit.commit}")
    if hit.path_id:
        parts.append(f"path={hit.path if hit.path is not None else '(hidden)#' + hit.path_id}")
    if hit.ref_id:
        parts.append(f"ref={hit.ref if hit.ref is not None else '(hidden)#' + hit.ref_id}")
    if hit.line is not None:
        parts.append(f"line={hit.line}")
    if hit.offset is not None:
        parts.append(f"offset={hit.offset}")
    return " ".join(parts)


def summary(report: Report) -> str:
    count = len(report.hits)
    by_category: Dict[str, int] = {}
    for hit in report.hits:
        by_category[hit.category] = by_category.get(hit.category, 0) + 1
    detail = ", ".join(f"{k} {v}" for k, v in sorted(by_category.items()))
    stats = report.stats
    return (f"release_scan: {count} hit{'' if count == 1 else 's'}" + (f" ({detail})" if detail else "") +
            f"; scanned {stats['tree_files']} tree files, {stats['commits']} commits, {stats['blobs']} blobs, "
            f"{stats['refs']} refs, {stats['tags']} tag objects")


def list_patterns(patterns: Iterable[Pattern]) -> str:
    lines = []
    for pattern in patterns:
        if pattern.private:
            lines.append(f"{pattern.name} category={pattern.category} id={pattern.ident}")
        else:
            lines.append(f"builtin:{pattern.name} category={pattern.category} id=(hash of the matched text)")
    return "\n".join(lines)


def parse_args(argv: Sequence[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(prog="release_scan.py", description=__doc__.split("\n\n")[0], add_help=True)
    parser.add_argument("--repo", default=".", help="the repository folder (default: the current folder)")
    parser.add_argument("--ref", action="append", default=None, help="a ref to scan the history of; repeatable (default: all branches, tags, remotes and notes)")
    parser.add_argument("--patterns-file", help="the private terms, outside the repository")
    parser.add_argument("--no-tree", action="store_true", help="skip the working tree")
    parser.add_argument("--no-history", action="store_true", help="skip the history")
    parser.add_argument("--allow-email", action="append", default=[], help="an email address or glob such as @project.example to let through")
    listing = parser.add_mutually_exclusive_group()
    listing.add_argument("--allowlist", help="the reviewed fixture paths: `category path-glob` per line (default: release/scan-allowlist.txt in the tree of the one --ref given; with no --ref, the working tree's copy for the working tree only)")
    listing.add_argument("--no-allowlist", action="store_true", help="do not read the default allowlist")
    parser.add_argument("--max-blob-bytes", type=int, default=DEFAULT_MAX_BLOB, help="read at most this many bytes of a blob; a bigger one is a hit of category unscanned")
    parser.add_argument("--json", action="store_true", help="print the report as JSON")
    parser.add_argument("--limit", type=int, default=DEFAULT_LIMIT, help="print at most this many hits as text; JSON always has all")
    parser.add_argument("--list-patterns", action="store_true", help="print each loaded pattern's id and category and exit")
    return parser.parse_args(list(argv))


def main(argv: Optional[Sequence[str]] = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(errors="backslashreplace")  # type: ignore[attr-defined]
        except (AttributeError, ValueError):
            pass
    try:
        args = parse_args(sys.argv[1:] if argv is None else argv)
    except SystemExit as stop:
        return 2 if stop.code not in (0, None) else 0
    try:
        if args.max_blob_bytes < 1 or args.limit < 0:
            raise ScanError("--max-blob-bytes must be positive and --limit may not be negative")
        if args.list_patterns:
            print(list_patterns(build_patterns(args.patterns_file, quiet_top(args.repo))))
            return 0
        report = run_scan(args.repo, args.ref, args.patterns_file, tree=not args.no_tree, history=not args.no_history,
                          allow_emails=args.allow_email, allowlist_file=args.allowlist,
                          no_allowlist=args.no_allowlist, max_blob=args.max_blob_bytes)
    except ScanError as problem:
        print(f"release_scan: {problem}", file=sys.stderr)
        return 2
    if args.json:
        print(json.dumps({"clean": not report.hits, "hits": [hit_dict(h) for h in report.hits], "notes": report.notes,
                          "stats": report.stats}, indent=2, sort_keys=True))
    else:
        for hit in report.hits[: args.limit]:
            print(hit_line(hit))
        if len(report.hits) > args.limit:
            print(f"... {len(report.hits) - args.limit} more not shown (use --json for all)")
        for note in report.notes:
            print(f"note: {note}")
        print(summary(report))
    return 1 if report.hits else 0


if __name__ == "__main__":
    sys.exit(main())
