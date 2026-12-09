#!/usr/bin/env python3
"""Check the agent labels of a pull request: the `Assisted-by` trailers, the `# Assisted-by:` comments above tests, and the
`Co-authored-by` trailers, and name each commit or file that breaks the rule.

    check_trailers.py --base BASE --head HEAD [--repo DIR]

This is CONTRIBUTING.md's labelling rule as a command, so the prose does not have to be remembered. For the commits on HEAD that
are not on BASE (merge commits left out) it fails a commit when
- a line starting `Assisted-by:` is not `Assisted-by: <tool name>, approved by <approver>`, or
- a `Co-authored-by:` trailer names a coding agent or a bot (an agent gets the `Assisted-by` trailer instead).
It fails a file under tests/ when a line the pull request adds there starts `# Assisted-by:` and is not
`# Assisted-by: <tool name>, approved by <approver>`.

Whether a commit or a test was made with an agent is not something a script can tell, so a missing label is not an error here;
only a label that is present is checked. Plain git and the standard library, read-only, like check_signoff.py. A commit message is
never printed.

Exit status: 0 every label is well formed (or there is none), 1 at least one is not, 2 a usage error or an unreadable repository.
"""
from __future__ import annotations

import argparse
import re
import sys
from typing import List, Optional, Sequence

from check_signoff import commits_of
from guard_git import GuardError, resolve_commit, run_git

LABEL = re.compile(r"^Assisted-by: [^,\n]+, approved by \S[^\n]*$")
COMMENT_LABEL = re.compile(r"^# Assisted-by: [^,\n]+, approved by \S[^\n]*$")
AGENT_WORDS = re.compile(r"claude|anthropic|copilot|codex|openai|chatgpt|gpt-?\d|gemini|cursor|devin|aider|\[bot\]|\bbot\b|\bagent\b|\bai\b",
                         re.IGNORECASE)


def message_problems(message: str) -> List[str]:
    problems = []
    for line in message.splitlines():
        if line.lower().startswith("assisted-by:") and not LABEL.match(line):
            problems.append("an Assisted-by trailer is not `Assisted-by: <tool name>, approved by <approver>`")
        if line.lower().startswith("co-authored-by:") and AGENT_WORDS.search(line):
            problems.append("a Co-authored-by trailer names a coding agent; use the Assisted-by trailer")
    return problems


def comment_problems(directory: str, base: str, head: str) -> List[str]:
    diff = run_git(directory, "diff", "--unified=0", "--no-color", "--end-of-options", resolve_commit(directory, base, "base"),
                   resolve_commit(directory, head, "head"), "--", "tests").decode("utf-8", "replace")
    found, path = [], ""
    for line in diff.splitlines():
        if line.startswith("+++ b/"):
            path = line[6:]
        elif line.startswith("+") and not line.startswith("+++"):
            text = line[1:].strip()
            if text.lower().startswith("# assisted-by:") and not COMMENT_LABEL.match(text):
                found.append(path)
    return sorted(set(found))


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(prog="check_trailers.py", description=__doc__.split("\n\n")[0])
    parser.add_argument("--repo", default=".", help="the repository folder (default: the current folder)")
    parser.add_argument("--base", required=True, help="the commit the pull request is based on (not judged)")
    parser.add_argument("--head", required=True, help="the last commit of the pull request")
    try:
        args = parser.parse_args(list(sys.argv[1:] if argv is None else argv))
    except SystemExit as stop:
        return 2 if stop.code not in (0, None) else 0
    try:
        commits = commits_of(args.repo, args.base, args.head)
        files = comment_problems(args.repo, args.base, args.head)
    except GuardError as problem:
        print(f"check_trailers: {problem}", file=sys.stderr)
        return 2
    failed = 0
    for commit in commits:
        for problem in sorted(set(message_problems(commit.message))):
            failed += 1
            print(f"label {commit.sha[:12]} author={commit.name}: {problem}")
    for path in files:
        failed += 1
        print(f"label {path}: a `# Assisted-by:` comment is not `# Assisted-by: <tool name>, approved by <approver>`")
    noun = "commit" if len(commits) == 1 else "commits"
    print(f"check_trailers: {len(commits)} {noun} checked, {failed} label problems")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
