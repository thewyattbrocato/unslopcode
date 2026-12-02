#!/usr/bin/env python3
"""Check that every commit of a pull request is signed off by its author, and name each commit that is not.

    check_signoff.py --base BASE --head HEAD [--repo DIR] [--owner-email ADDRESS ...] [--owner-login LOGIN ...]

The commits judged are the ones on HEAD that are not on BASE (`BASE..HEAD`), merge commits left out: a merge of the base
branch into the pull request carries no change of the contributor's own. A commit passes when its message holds a line
that starts `Signed-off-by:` and gives the author's name and the author's email address, which is what `git commit -s`
writes for the person who made the commit. Case, and spaces inside the name, do not matter. A commit passes without one
when the address on its author line is one of the `--owner-email` addresses, or is the private address GitHub gives the
account `--owner-login` (the one an account that keeps its email private gets, with or without a number in front): the
project owner's own commits are exempt, other people's never are. The exemption is by address on the author line and
proves nothing about who wrote the commit; the owner who reads the pull request does that.

Plain git and the standard library, read-only: it runs `git rev-parse` and `git log` and nothing else, never a hook, never a program the
repository configures, and writes nothing. It prints one line per failing commit (the first 12 characters of its id, its
author and why), then a summary. A commit message is never printed.

Exit status: 0 every commit passes (or there is none), 1 at least one commit fails, 2 a usage error or an unreadable
repository, with the message on the error stream only.
"""
from __future__ import annotations

import argparse
import fnmatch
import re
import sys
from typing import List, NamedTuple, Optional, Sequence

from guard_git import GuardError, owner_noreply_globs, resolve_commit, run_git

SIGNED_OFF = re.compile(r"^signed-off-by:[ \t]*(.*?)[ \t]*<([^<>\s]+)>[ \t]*$", re.IGNORECASE)
# With -z git ends each commit with a NUL, and the format puts one between a commit's four fields: id, author name,
# author email, message. None of the four can hold a NUL, so the output is a flat run of fields, four to a commit.
FORMAT = "%H%x00%an%x00%ae%x00%B"
FIELDS = 4


class Commit(NamedTuple):
    sha: str
    name: str
    email: str
    message: str


def commits_of(directory: str, base: str, head: str) -> List[Commit]:
    base_id, head_id = resolve_commit(directory, base, "base"), resolve_commit(directory, head, "head")
    out = run_git(directory, "log", "-z", "--no-merges", "--reverse", "--format=" + FORMAT, "--end-of-options",
                  f"{base_id}..{head_id}").decode("utf-8", "replace")
    fields = out.split("\0")
    if fields and fields[-1] == "":
        fields.pop()
    if len(fields) % FIELDS:
        raise GuardError("git log gave output that is not made of whole commits")
    return [Commit(*fields[at:at + FIELDS]) for at in range(0, len(fields), FIELDS)]


def words(name: str) -> str:
    return " ".join(name.split()).casefold()


def signed_by_author(commit: Commit) -> bool:
    for line in commit.message.splitlines():
        match = SIGNED_OFF.match(line)
        if match and words(match.group(1)) == words(commit.name) and match.group(2).casefold() == commit.email.casefold():
            return True
    return False


def judge(commits: Sequence[Commit], owner_emails: Sequence[str], owner_logins: Sequence[str] = ()) -> "tuple[List[Commit], int]":
    """(the commits that fail, how many were let through as the owner's)."""
    owners = {address.casefold() for address in owner_emails}
    globs = [glob for login in owner_logins for glob in owner_noreply_globs(login)]
    failed: List[Commit] = []
    exempt = 0
    for commit in commits:
        if commit.email.casefold() in owners or any(fnmatch.fnmatchcase(commit.email.casefold(), glob) for glob in globs):
            exempt += 1
        elif not signed_by_author(commit):
            failed.append(commit)
    return failed, exempt


def parse_args(argv: Sequence[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(prog="check_signoff.py", description=__doc__.split("\n\n")[0])
    parser.add_argument("--repo", default=".", help="the repository folder (default: the current folder)")
    parser.add_argument("--base", required=True, help="the commit the pull request is based on (not judged)")
    parser.add_argument("--head", required=True, help="the last commit of the pull request")
    parser.add_argument("--owner-email", action="append", default=[], help="an author address whose commits need no sign-off; repeatable")
    parser.add_argument("--owner-login", action="append", default=[], help="a GitHub account whose private GitHub address, with or without a number in front, is let through like --owner-email; repeatable")
    return parser.parse_args(list(argv))


def main(argv: Optional[Sequence[str]] = None) -> int:
    try:
        args = parse_args(sys.argv[1:] if argv is None else argv)
    except SystemExit as stop:
        return 2 if stop.code not in (0, None) else 0
    try:
        commits = commits_of(args.repo, args.base, args.head)
        failed, exempt = judge(commits, args.owner_email, args.owner_login)
    except GuardError as problem:
        print(f"check_signoff: {problem}", file=sys.stderr)
        return 2
    for commit in failed:
        print(f"unsigned {commit.sha[:12]} author={commit.name} <{commit.email}>: no Signed-off-by line for the author")
    noun = "commit" if len(commits) == 1 else "commits"
    print(f"check_signoff: {len(commits)} {noun} checked, {len(failed)} without a sign-off by the author, "
          f"{exempt} by the owner identity let through")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
