#!/usr/bin/env python3
"""Scan what a pull request brings in, with the built-in patterns of release_scan.py, and fail if it finds private material.

    scan_pull_request.py --base BASE --head HEAD [--repo DIR] [--allow-email ADDRESS ...] [--owner-login LOGIN ...]
                         [--patterns-file FILE]

What is read, and nothing else:
  files     the path of every file the pull request adds or changes, and the lines it adds there: a new file whole, a changed
            file only the lines that are new or changed at HEAD (since the commit where HEAD left BASE), at their own line
            numbers, and a file git reads as binary whole. A line the pull request leaves as it was is not read, so a fixture
            line that was already in the file is not reported again. A file the pull request deletes, or does not touch,
            is not read; a renamed file is a new path and is read whole.
  messages  the message of every commit in `BASE..HEAD`, merge commits included, with its `Signed-off-by:` and
            `Co-authored-by:` trailers taken out (a line that is only `Name <address>` after the keyword): those carry
            the contributor's own address on purpose, and the sign-off check (check_signoff.py) judges them. Any other
            text on such a line is scanned. Author and committer lines are not scanned.
  text      the pull request's title and body, from the environment variables PR_TITLE and PR_BODY when they are set.

They are laid out in a scratch repository (the changed files at their own paths, holding the lines that are
read, the texts under `.pull-request-text/`: `commit-<first 12 characters of the id>.txt`, `title.txt`, `body.txt`) and release_scan.py scans that tree, tree only,
with its built-in patterns: private home and temporary folders, and email addresses that are not on a reserved domain,
not given to --allow-email and not the private address of an --owner-login account. This is a first filter and nothing
more: it does NOT catch private terms, names or the naming shapes of internal tooling. The workflow gives it no patterns
file, because those terms cannot be on a public runner, so the project owner's own run with `--patterns-file` (a file that
is outside the repository, as release_scan.py requires) is mandatory before every merge, and a green result of this check
without it is not a clearance.

Of the reviewed fixture list `release/scan-allowlist.txt`, read from BASE and never from the pull request, only the
`approved-line path sha256` entries are honoured: each is bound to one path and to the hash of one line's text, so it lets
through only that line in that file. The entries by path (`category path-glob`) are not honoured at all, because they would hide
any new hit in the files they name; a pull request that adds a hit to such a file is reported. A malformed `approved-line`
entry is a usage error (exit 2).

The scanner's own report is printed as it is: it names a category, an id, the place and the line, and never prints what it
found. Exit status is the scanner's: 0 nothing found, 1 at least one hit (or a changed file in the folder reserved for the
texts), 2 a usage error or an unreadable repository, with the message on the error stream. The repository is only read.
"""
from __future__ import annotations

import argparse
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Dict, List, Optional, Sequence, Tuple

from guard_git import GuardError, clean_env, owner_noreply_globs, resolve_commit, run_git

SCANNER = Path(__file__).resolve().with_name("release_scan.py")
ALLOWLIST_PATH = "release/scan-allowlist.txt"
TEXT_DIR = ".pull-request-text"
# A whole line that names a person on purpose: a name and one address in angle brackets, and nothing after it. A sign-off is
# checked by check_signoff.py; a co-author is another person's own address. Any other text on such a line is still scanned.
TRAILER = re.compile(r"^(signed-off-by|co-authored-by):[^<>]*<[^<>\s]+>\s*$", re.IGNORECASE)
GITLINK = "160000"
NO_BLOB = "0" * 40
HUNK = re.compile(r"^@@ -[0-9]+(?:,[0-9]+)? \+([0-9]+)(?:,([0-9]+))? @@", re.MULTILINE)


def changed_files(directory: str, base_id: str, head_id: str) -> List[Tuple[str, str, str]]:
    """(path, blob id at the merge base, blob id at the head) of each file added, copied, modified, renamed (at its new path)
    or retyped between where the pull request left the base and its head; the first id is all zeros for a file that is new.
    Submodule links are left out: there is nothing to read."""
    merge_base = run_git(directory, "merge-base", "--end-of-options", base_id, head_id).decode().strip()
    out = run_git(directory, "diff", "-z", "--raw", "-r", "--no-abbrev", "--no-renames", "--no-ext-diff", "--no-textconv",
                  "--diff-filter=ACMRT", merge_base, head_id).split(b"\0")
    found: List[Tuple[str, str, str]] = []
    at = 0
    while at + 1 < len(out):
        meta = out[at].decode().lstrip(":").split()
        path = out[at + 1].decode("utf-8", "surrogateescape")
        at += 2
        if len(meta) >= 4 and meta[1] != GITLINK:
            found.append((path, meta[2], meta[3]))
    return found


def commit_messages(directory: str, base_id: str, head_id: str) -> List[Tuple[str, str]]:
    out = run_git(directory, "log", "-z", "--reverse", "--format=%H%x00%B", "--end-of-options",
                  f"{base_id}..{head_id}").decode("utf-8", "replace").split("\0")
    if out and out[-1] == "":
        out.pop()
    if len(out) % 2:
        raise GuardError("git log gave output that is not made of whole commits")
    return [(out[at], out[at + 1]) for at in range(0, len(out), 2)]


def without_named_people(message: str) -> str:
    return "\n".join(line for line in message.split("\n") if not TRAILER.match(line))


def added_lines_only(directory: str, old_blob: str, new_blob: str, data: bytes) -> bytes:
    """The new text with every line the pull request did not add or change emptied, so that the scanner reports the lines
    the pull request brings, at their own line numbers. A file git reads as binary is returned whole."""
    diff = run_git(directory, "diff", "--no-ext-diff", "--no-textconv", "--no-color", "-U0", old_blob, new_blob)
    if re.search(rb"^Binary files ", diff, re.MULTILINE):
        return data
    added = set()
    for hunk in HUNK.finditer(diff.decode("utf-8", "replace")):
        first = int(hunk.group(1))
        added.update(range(first, first + (1 if hunk.group(2) is None else int(hunk.group(2)))))
    return b"\n".join(line if number in added else b"" for number, line in enumerate(data.split(b"\n"), 1))


def safe_relative(path: str) -> bool:
    parts = path.split("/")
    return bool(path) and not path.startswith("/") and all(part not in ("", ".", "..") and part.lower() != ".git" for part in parts)


def reviewed_list(directory: str, base_id: str) -> bytes:
    """The fixture list as the base branch has it, or nothing when the base has none."""
    listing = run_git(directory, "ls-tree", "-z", base_id, "--", ALLOWLIST_PATH).split(b"\0")[0].decode()
    if not listing:
        return b""
    meta = listing.split("\t")[0].split()
    return run_git(directory, "cat-file", "blob", meta[2])


def approved_lines(raw: bytes) -> bytes:
    """Only the `approved-line path sha256` entries of the list, as they are: each is bound to one path and the hash of one
    line, so it cannot hide anything else. The entries by path are left out, since they would hide any hit in the file."""
    kept = [line for line in raw.splitlines() if line.split()[:1] == [b"approved-line"]]
    return b"".join(line + b"\n" for line in kept)


def lay_out(directory: str, scratch: Path, base_id: str, head_id: str, title: str, body: str) -> Tuple[int, int, bool]:
    """Write what is to be scanned into the scratch folder. Returns (files, messages, a changed file sits in the text folder)."""
    files = changed_files(directory, base_id, head_id)
    for path, old_blob, blob in files:
        if path == TEXT_DIR or path.startswith(TEXT_DIR + "/"):
            return len(files), 0, True
        if not safe_relative(path):
            raise GuardError("a changed file has a path that cannot be laid out safely; the pull request is refused")
        target = scratch.joinpath(*path.split("/"))
        target.parent.mkdir(parents=True, exist_ok=True)
        data = run_git(directory, "cat-file", "blob", blob)
        if old_blob != NO_BLOB:
            data = added_lines_only(directory, old_blob, blob, data)
        target.write_bytes(data)
    texts: Dict[str, str] = {}
    for sha, message in commit_messages(directory, base_id, head_id):
        texts[f"commit-{sha[:12]}.txt"] = without_named_people(message)
    if title:
        texts["title.txt"] = title
    if body:
        texts["body.txt"] = body
    (scratch / TEXT_DIR).mkdir()
    for name, text in texts.items():
        (scratch / TEXT_DIR / name).write_text(text.rstrip("\n") + "\n", encoding="utf-8", errors="surrogateescape")
    return len(files), len(texts), False


def scratch_repository(scratch: Path) -> None:
    """Make the scratch folder a repository holding every file it has, ignore rules or not, so the scan reads them all."""
    env = dict(clean_env(), GIT_CONFIG_GLOBAL=os.devnull)  # no line-ending or filter setting of the machine's own
    for command in (["git", "init", "-q"], ["git", "-c", "core.hooksPath=" + os.devnull, "add", "--force", "--all", "."]):
        subprocess.run(command, cwd=scratch, env=env, check=True, capture_output=True)


def refuse_patterns_inside(repo: str, patterns_file: Optional[str]) -> None:
    """The private terms must never be committed, so a patterns file inside the repository is refused, as release_scan.py does."""
    if not patterns_file:
        return
    top = os.path.realpath(run_git(repo, "rev-parse", "--show-toplevel").decode("utf-8", "surrogateescape").strip())
    real = os.path.realpath(patterns_file)
    if real == top or real.startswith(top + os.sep):
        raise GuardError("the patterns file is inside the repository; keep the private terms outside it")


def scan(args: argparse.Namespace) -> int:
    refuse_patterns_inside(args.repo, args.patterns_file)
    base_id = resolve_commit(args.repo, args.base, "base")
    head_id = resolve_commit(args.repo, args.head, "head")
    fixture_list = approved_lines(reviewed_list(args.repo, base_id))
    with tempfile.TemporaryDirectory() as holder:
        scratch = Path(holder) / "scan"
        scratch.mkdir()
        files, texts, reserved = lay_out(args.repo, scratch, base_id, head_id, os.environ.get("PR_TITLE", ""), os.environ.get("PR_BODY", ""))
        if reserved:
            print(f"scan_pull_request: a changed file sits in {TEXT_DIR}/, the folder the scan keeps commit messages in; "
                  "move it, or the scan cannot tell it from them", file=sys.stderr)
            return 1
        scratch_repository(scratch)
        command: List[str] = [sys.executable, "-B", str(SCANNER), "--repo", str(scratch), "--no-history"]
        if not fixture_list:
            command.append("--no-allowlist")
        else:
            listed = Path(holder) / "scan-allowlist.txt"
            listed.write_bytes(fixture_list)
            command += ["--allowlist", str(listed)]
        for address in args.allow_email + [glob for login in args.owner_login for glob in owner_noreply_globs(login)]:
            command += ["--allow-email", address]
        if args.patterns_file:
            command += ["--patterns-file", args.patterns_file]
        print(f"scan_pull_request: scanning {files} changed files and {texts} texts (commit messages, title, body); "
              f"paths under {TEXT_DIR}/ are those texts", flush=True)
        return subprocess.run(command, env=clean_env()).returncode


def parse_args(argv: Sequence[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(prog="scan_pull_request.py", description=__doc__.split("\n\n")[0])
    parser.add_argument("--repo", default=".", help="the repository folder (default: the current folder)")
    parser.add_argument("--base", required=True, help="the commit the pull request is based on")
    parser.add_argument("--head", required=True, help="the last commit of the pull request")
    parser.add_argument("--allow-email", action="append", default=[], help="an email address or glob to let through, as release_scan.py has it; repeatable")
    parser.add_argument("--owner-login", action="append", default=[], help="a GitHub account whose private GitHub address, with or without a number in front, is let through; repeatable")
    parser.add_argument("--patterns-file", help="the private terms, as release_scan.py has them; a file outside the repository, for the owner's own run, never for the workflow")
    return parser.parse_args(list(argv))


def main(argv: Optional[Sequence[str]] = None) -> int:
    try:
        args = parse_args(sys.argv[1:] if argv is None else argv)
    except SystemExit as stop:
        return 2 if stop.code not in (0, None) else 0
    try:
        return scan(args)
    except GuardError as problem:
        print(f"scan_pull_request: {problem}", file=sys.stderr)
        return 2
    except (OSError, subprocess.CalledProcessError):
        print("scan_pull_request: the scratch copy of the pull request could not be made", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
