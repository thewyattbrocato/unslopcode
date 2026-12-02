#!/usr/bin/env python3
"""Build a clean public history on a NEW local branch, scan it, and keep it only if the scan finds nothing.

    release_history.py --source REF --target BRANCH --name NAME --email EMAIL --patterns-file FILE
                       (--message TEXT | --message-file FILE | --commits N --plan FILE)
                       [--repo DIR] [--date ISO8601] [--allow-email PATTERN ...]
                       [--allowlist FILE | --no-allowlist]

The new branch holds ONE commit whose tree is the source ref's tree, object for object, with the given author and
committer, the given message and the given date: nothing from the source's history comes with it. With `--commits N`
and `--plan FILE` it holds a small series instead, one commit per milestone: each plan line is
`subject :: path path ...` (a path is a file or a folder of the source tree; `#` starts a comment), a commit holds
everything the milestones up to it name, and the last commit always holds the whole source tree.

Then release_scan.py scans the new branch's whole history (every blob, message, identity, the branch name) with the
patterns file, and with the same reviewed allowlist of fixture paths the scanner reads (--allowlist FILE, else the
release/scan-allowlist.txt inside the source tree, never the checkout's copy; --no-allowlist turns the default off). A hit means the build is refused: the branch this run just made is deleted, only that branch and only
if it still points where this run put it. The objects stay in the object database until git itself prunes them.

It never pushes; never touches another branch, tag, remote or the working tree, the index or HEAD; never rewrites or
deletes a ref but the one it made; never reads a git configuration for the identity; never runs filter-branch or any
hook. The target branch must not exist and the working tree must be clean. On success it prints, as text only, the
commands the owner would run by hand to publish later.

Exit status: 0 built and clean, 1 refused because of a hit, 2 refused for any other reason (the repository is untouched).
"""
from __future__ import annotations

import argparse
import datetime
import os
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
from typing import Dict, List, NamedTuple, Optional, Sequence, Tuple

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import release_scan  # noqa: E402  (the scanner is the sibling script)

REFUSED_HIT = 1
REFUSED = 2
ZERO = ""  # an empty old value: update-ref creates the ref only if it does not exist


class Refused(Exception):
    """A precondition failed; nothing was changed."""


class Milestone(NamedTuple):
    subject: str
    paths: List[str]


def parse_date(text: Optional[str]) -> str:
    """A git date, `<epoch> <offset>`, from an ISO 8601 time with an offset; the default is now, in UTC."""
    if text is None:
        return f"{int(datetime.datetime.now(datetime.timezone.utc).timestamp())} +0000"
    try:
        moment = datetime.datetime.fromisoformat(text.strip().replace("Z", "+00:00"))
    except ValueError:
        raise Refused("--date is not an ISO 8601 time such as 2026-03-01T12:00:00+00:00")
    if moment.tzinfo is None or moment.utcoffset() is None:
        raise Refused("--date needs a UTC offset, such as +00:00, so the commit time is the same on every machine")
    offset = int(moment.utcoffset().total_seconds() // 60)
    sign = "+" if offset >= 0 else "-"
    return f"{int(moment.timestamp())} {sign}{abs(offset) // 60:02d}{abs(offset) % 60:02d}"


def check_identity(name: str, email: str) -> None:
    if not name.strip() or re.search(r"[<>\n\r\0]", name):
        raise Refused("the name must be non-empty and hold no angle bracket or line break")
    if not re.fullmatch(r"[^\s<>@]+@[^\s<>@]+\.[^\s<>@]+", email):
        raise Refused("the email must be a name, an at sign and a domain with a dot, with no space or angle bracket")


def read_plan(path: str, count: int) -> List[Milestone]:
    try:
        with open(path, "rb") as handle:
            raw = handle.read().decode("utf-8")
    except (OSError, UnicodeDecodeError):
        raise Refused("cannot read the plan file as UTF-8 text")
    found: List[Milestone] = []
    for number, line in enumerate(raw.splitlines(), 1):
        text = line.strip()
        if not text or text.startswith("#"):
            continue
        subject, separator, rest = text.partition("::")
        if not separator or not subject.strip():
            raise Refused(f"plan line {number} is not `subject :: path path ...`")
        found.append(Milestone(subject.strip(), [p.strip("/") for p in rest.split() if p.strip("/")]))
    if len(found) != count:
        raise Refused(f"the plan has {len(found)} milestones but --commits is {count}; they must be the same number")
    return found


class Writer:
    """The few git commands that write: object creation and one ref. Nothing here reads a git configuration."""

    def __init__(self, top: str):
        env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
        env.update(GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM="1", GIT_TERMINAL_PROMPT="0", LC_ALL="C")
        self.env = env
        self.base = ["git", "--no-replace-objects", "-c", "core.fsmonitor=false", "-c", "commit.gpgSign=false",
                     "-c", "i18n.commitEncoding=UTF-8", "-c", "core.hooksPath=" + os.devnull, "-C", top]

    def run(self, *args: str, data: Optional[bytes] = None, extra_env: Optional[Dict[str, str]] = None) -> str:
        env = dict(self.env, **(extra_env or {}))
        done = subprocess.run(self.base + list(args), input=data, capture_output=True, env=env)
        if done.returncode != 0:
            raise Refused(f"git {args[0]} failed")
        return done.stdout.decode("utf-8", "surrogateescape").strip()


def source_entries(read: "release_scan.Git", source_tree: str) -> List[Tuple[str, str, str]]:
    """(mode, object id, path) of every file in the source tree."""
    out = read.run("ls-tree", "-r", "-z", "--full-tree", source_tree)
    entries = []
    for record in out.split(b"\0"):
        if not record:
            continue
        meta, _, path = record.partition(b"\t")
        mode, _, sha = meta.decode().split()
        entries.append((mode, sha, path.decode("utf-8", "surrogateescape")))
    return entries


def tree_of(writer: Writer, entries: Sequence[Tuple[str, str, str]]) -> str:
    """Write a tree object holding exactly these entries, through a throwaway index file outside the repository."""
    folder = tempfile.mkdtemp(prefix="release-index-")
    try:
        index = os.path.join(folder, "index")
        info = b"".join(f"{mode} {sha}\t".encode() + path.encode("utf-8", "surrogateescape") + b"\0"
                        for mode, sha, path in entries)
        writer.run("update-index", "--add", "-z", "--index-info", data=info, extra_env={"GIT_INDEX_FILE": index})
        return writer.run("write-tree", extra_env={"GIT_INDEX_FILE": index})
    finally:
        shutil.rmtree(folder, ignore_errors=True)


def under(path: str, prefixes: Sequence[str]) -> bool:
    return any(path == p or path.startswith(p + "/") for p in prefixes)


def series_trees(writer: Writer, read: "release_scan.Git", source_tree: str, milestones: Sequence[Milestone]) -> List[str]:
    """The tree of each commit in the series: cumulative, and the last one the source tree itself."""
    entries = source_entries(read, source_tree)
    paths = [path for _, _, path in entries]
    trees: List[str] = []
    named: List[str] = []
    for index, milestone in enumerate(milestones):
        last = index == len(milestones) - 1
        for prefix in milestone.paths:
            if not any(path == prefix or path.startswith(prefix + "/") for path in paths):
                raise Refused(f"plan path `{prefix}` of milestone {index + 1} matches no file of the source tree")
        named += milestone.paths
        trees.append(source_tree if last else tree_of(writer, [e for e in entries if under(e[2], named)]))
    return trees


def commit(writer: Writer, tree: str, parent: Optional[str], message: str, name: str, email: str, date: str) -> str:
    identity = {"GIT_AUTHOR_NAME": name, "GIT_AUTHOR_EMAIL": email, "GIT_AUTHOR_DATE": date,
                "GIT_COMMITTER_NAME": name, "GIT_COMMITTER_EMAIL": email, "GIT_COMMITTER_DATE": date}
    args = ["commit-tree", tree, "-F", "-"] + (["-p", parent] if parent else [])
    text = message if message.endswith("\n") else message + "\n"
    return writer.run(*args, data=text.encode("utf-8"), extra_env=identity)


def publish_commands(args: argparse.Namespace) -> List[str]:
    """The commands the owner would run by hand; the scan carries the flags the build's own scan used."""
    scan = os.path.join(os.path.dirname(os.path.abspath(__file__)), "release_scan.py")
    repo, source, target = args.repo, args.source, args.target
    rescan = ["python3", scan, "--repo", repo, "--ref", target, "--patterns-file", args.patterns_file]
    for address in [args.email] + list(args.allow_email):
        rescan.append("--allow-email=" + address)
    if args.allowlist is not None:
        rescan += ["--allowlist", args.allowlist]
    elif args.no_allowlist:
        rescan.append("--no-allowlist")
    return [
        shlex.join(["git", "-C", repo, "log", "--stat", target]),
        shlex.join(["git", "-C", repo, "diff", "--stat", source, target]) + "        # empty: the trees are the same",
        shlex.join(rescan),
        shlex.join(["git", "-C", repo, "remote", "add", "public"]) + " <URL-OF-THE-NEW-PUBLIC-REPOSITORY>",
        shlex.join(["git", "-C", repo, "push", "public", f"{target}:refs/heads/main"]),
    ]


def build(args: argparse.Namespace) -> int:
    check_identity(args.name, args.email)
    date = parse_date(args.date)
    if args.plan or args.commits != 1:
        if not args.plan:
            raise Refused("--commits other than 1 needs --plan FILE")
        if args.message is not None or args.message_file is not None:
            raise Refused("--message and --message-file are for one commit; with --plan each milestone is its own message")
        milestones: Optional[List[Milestone]] = read_plan(args.plan, args.commits)
        message = ""
    else:
        milestones = None
        if (args.message is None) == (args.message_file is None):
            raise Refused("give exactly one of --message and --message-file")
        if args.message_file is not None:
            try:
                with open(args.message_file, "rb") as handle:
                    message = handle.read().decode("utf-8")
            except (OSError, UnicodeDecodeError):
                raise Refused("cannot read the message file as UTF-8 text")
        else:
            message = args.message
        if not message.strip():
            raise Refused("the message is empty")
    if not args.patterns_file:
        raise Refused("--patterns-file is required: the scan of the new history needs the private terms")
    try:
        top = release_scan.top_level(args.repo)
    except release_scan.ScanError as problem:
        raise Refused(str(problem))
    try:
        release_scan.load_patterns(args.patterns_file, top)
    except release_scan.ScanError as problem:
        raise Refused(str(problem))
    read = release_scan.Git(top)
    writer = Writer(top)
    ref = f"refs/heads/{args.target}"
    if args.target.startswith("-") or subprocess.run(
            ["git", "check-ref-format", ref], capture_output=True, env=writer.env).returncode != 0:
        raise Refused("the target is not a valid branch name")
    if args.source.startswith("-"):
        raise Refused("the source may not start with a dash")
    try:
        source_commit = read.run("rev-parse", "--verify", "--quiet", "--end-of-options",
                                 args.source + "^{commit}").decode().strip()
        source_tree = read.run("rev-parse", "--verify", "--quiet", "--end-of-options",
                               args.source + "^{tree}").decode().strip()
    except release_scan.ScanError:
        raise Refused("the source is not a commit in this repository")
    try:
        release_scan.resolve_allowlist(read, top, [source_commit], args.allowlist, args.no_allowlist)
    except release_scan.ScanError as problem:
        raise Refused(str(problem))
    exists = subprocess.run(read.base + ["show-ref", "--verify", "--quiet", ref], env=read.env).returncode == 0
    if exists:
        raise Refused("the target branch already exists; this script only ever creates a new branch")
    dirty = read.run("status", "--porcelain", "-z", "--untracked-files=all")
    if dirty.strip(b"\0"):
        raise Refused("the working tree is not clean (changed, staged or untracked files); commit or remove them first")

    if milestones is None:
        subjects = [message]
        trees = [source_tree]
    else:
        subjects = [m.subject for m in milestones]
        trees = series_trees(writer, read, source_tree, milestones)
    parent: Optional[str] = None
    for subject, tree in zip(subjects, trees):
        parent = commit(writer, tree, parent, subject, args.name, args.email, date)
    assert parent is not None
    writer.run("update-ref", "-m", "release_history: build a clean history", ref, parent, ZERO)

    try:
        status, text, notes = scan_new_branch(args, top, ref)
    except BaseException:
        delete_branch(writer, ref, parent, args.target)
        raise
    if status:
        delete_branch(writer, ref, parent, args.target)
        print(text, file=sys.stderr)
        print("release_history: refused: the new history was not kept. Only the branch this run made was deleted; its "
              "objects stay in the object database until git prunes them (this script never runs gc or prune).",
              file=sys.stderr)
        return status

    series = "1 commit" if len(subjects) == 1 else f"{len(subjects)} commits"
    print(f"release_history: built {ref} at {parent[:12]}: {series}, last tree {source_tree[:12]} "
          f"(the tree of {args.source}, object for object)")
    print("release_history: scan of the new branch: clean")
    for note in notes:
        print(f"note: {note}")
    print("Nothing was pushed, deleted or rewritten. The owner would publish later with these commands; "
          "this script ran none of them:")
    for line in publish_commands(args):
        print(f"  {line}")
    return 0


def delete_branch(writer: Writer, ref: str, expected: str, target: str) -> None:
    """Delete the branch this run made, and only if it still points at the commit this run put there."""
    try:
        writer.run("update-ref", "-d", ref, expected)
    except Refused:
        print(f"release_history: could not delete {ref}; delete it by hand: git branch -D {target}", file=sys.stderr)


def scan_new_branch(args: argparse.Namespace, top: str, ref: str) -> Tuple[int, str, List[str]]:
    """(0, "", notes) when the new branch's history is clean; otherwise the exit status and the text to print."""
    try:
        report = release_scan.run_scan(top, [ref], args.patterns_file, tree=False, history=True,
                                       allow_emails=[args.email] + list(args.allow_email),
                                       allowlist_file=args.allowlist,
                                       no_allowlist=args.no_allowlist)
    except release_scan.ScanError as problem:
        return REFUSED, f"release_history: the scan of the new branch could not run: {problem}", []
    if not report.hits:
        return 0, "", report.notes
    lines = [release_scan.hit_line(h) for h in report.hits[:50]]
    if len(report.hits) > 50:
        lines.append(f"... {len(report.hits) - 50} more")
    lines += [f"note: {n}" for n in report.notes]
    lines.append(release_scan.summary(report))
    return REFUSED_HIT, "\n".join(lines), report.notes


def parse_args(argv: Sequence[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(prog="release_history.py", description=__doc__.split("\n\n")[0])
    parser.add_argument("--repo", default=".", help="the repository folder (default: the current folder)")
    parser.add_argument("--source", required=True, help="the ref whose tree the new history holds")
    parser.add_argument("--target", required=True, help="the new local branch; it must not exist")
    parser.add_argument("--name", required=True, help="author and committer name of every new commit")
    parser.add_argument("--email", required=True, help="author and committer email of every new commit")
    parser.add_argument("--patterns-file", help="the private terms, outside the repository (required)")
    parser.add_argument("--message", help="the commit message")
    parser.add_argument("--message-file", help="a file holding the commit message")
    parser.add_argument("--date", help="a fixed commit time, ISO 8601 with an offset (default: now, in UTC)")
    parser.add_argument("--commits", type=int, default=1, help="a series of N commits, one per plan milestone (default 1)")
    parser.add_argument("--plan", help="the milestones of a series: `subject :: path path ...` per line")
    parser.add_argument("--allow-email", action="append", default=[], help="an extra email address or glob the scan lets through")
    listing = parser.add_mutually_exclusive_group()
    listing.add_argument("--allowlist", help="the reviewed fixture paths the scan lets through (default: release/scan-allowlist.txt inside the source tree)")
    listing.add_argument("--no-allowlist", action="store_true", help="do not read the default allowlist")
    return parser.parse_args(list(argv))


def main(argv: Optional[Sequence[str]] = None) -> int:
    try:
        args = parse_args(sys.argv[1:] if argv is None else argv)
    except SystemExit as stop:
        return REFUSED if stop.code not in (0, None) else 0
    if args.commits < 1:
        print("release_history: --commits must be at least 1", file=sys.stderr)
        return REFUSED
    try:
        return build(args)
    except Refused as problem:
        print(f"release_history: refused: {problem}. Nothing was changed.", file=sys.stderr)
        return REFUSED
    except release_scan.ScanError as problem:
        print(f"release_history: refused: {problem}. Nothing was changed.", file=sys.stderr)
        return REFUSED


if __name__ == "__main__":
    sys.exit(main())
