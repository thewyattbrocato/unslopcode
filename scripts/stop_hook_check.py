#!/usr/bin/env python3
"""Stop hook for coding agents: fast repository checks before an agent finishes a turn.

    stop_hook_check.py                 run the gate, Claude Code contract (.claude/settings.json)
    stop_hook_check.py --antigravity   run the gate, Antigravity contract (.agents/hooks.json)
    stop_hook_check.py --reset         clear the count of failures in a row

What it does:
1. No uncommitted change (staged, unstaged or untracked): exit 0 at once, no output, nothing run.
2. Otherwise, under one hard time limit (HARD_LIMIT seconds; the hook configs allow 30):
   - the dash scan: no en dash (U+2013) or em dash (U+2014) on a line the change adds. A tracked file is judged by
     the lines added since HEAD, an untracked file whole; a file that is not UTF-8 text is left out;
   - `make validate selfcheck site-check`, the fast part of `make check`. The unit tests (`make test`) take minutes,
     so they are not run here; run `make check` before you push.
3. Checks pass: exit 0, and the failure count goes back to 0.
4. Checks fail or run out of time: the details go to stderr and the exit status is 2. Stdout stays empty.
5. After MAX_FAILURES blocked stops in a row the next failing one is let through (exit 0 and a short notice on stderr), so
   an agent is never held in a loop. A passing run or --reset arms the gate again.

With --antigravity a failure is reported as {"decision": "continue", "reason": "..."} on stdout with exit 0, because that
harness reads a non-zero exit as a broken hook; every other outcome prints {}. That harness also runs Stop hooks when the
turn did not end normally. Its stdin names the reason, and for USER_CANCELED, ERROR, MAX_* and TERMINAL_* the gate
lets the stop through without running anything or counting a failure.

The gate never holds an agent for a reason the agent cannot fix: outside a git work tree, without make on PATH, or when
the count cannot be written, it says so on stderr and lets the stop through.

The count is one small file per work tree, in STOP_HOOK_STATE_DIR or the system's temporary folder. STOP_HOOK_TIMEOUT
(whole seconds) can shorten the time limit and never extends it. Standard library only, no network.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import List, Optional, Sequence, Tuple

MAX_FAILURES = 3
HARD_LIMIT = 25  # seconds for every check together; both hook configs allow 30
REASON_MAX_CHARS = 4000
FAST_TARGETS = ("validate", "selfcheck", "site-check")
DASHES = {"\u2013": "en dash (U+2013)", "\u2014": "em dash (U+2014)"}
# Reasons an Antigravity turn ends that are not the agent finishing its work.
ABNORMAL_EXACT = frozenset({"USER_CANCELED", "ERROR"})
ABNORMAL_PREFIXES = ("MAX_", "TERMINAL_")
HUNK = re.compile(r"^@@ -\d+(?:,\d+)? \+(\d+)(?:,\d+)? @@")


def git(root: Path, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run(["git", "--no-optional-locks", "-C", str(root), *args], capture_output=True, stdin=subprocess.DEVNULL)


def find_root(start: Path) -> Optional[Path]:
    try:
        found = git(start, "rev-parse", "--show-toplevel")
    except OSError:  # no git program
        return None
    top = found.stdout.decode("utf-8", "replace").strip()
    return Path(top) if found.returncode == 0 and top else None


def changed_paths(root: Path) -> List[Tuple[str, str]]:
    """(status, path) of every staged, unstaged or untracked file. NUL separated, so no path is quoted."""
    out = git(root, "status", "--porcelain=v1", "-z", "--untracked-files=all").stdout.decode("utf-8", "surrogateescape")
    entries = out.split("\0")
    found, at = [], 0
    while at < len(entries):
        entry = entries[at]
        at += 1
        if len(entry) < 4:
            continue
        status, path = entry[:2], entry[3:]
        if "R" in status or "C" in status:
            at += 1  # the next field is the path it was renamed or copied from
        found.append((status, path))
    return found


def added_lines(root: Path, status: str, path: str) -> List[Tuple[int, str]]:
    """(line number, text) of the lines the change adds to `path`; nothing for a file that is not UTF-8 text."""
    target = root / path
    if target.is_symlink() or not target.is_file():
        return []
    try:
        text = target.read_bytes().decode("utf-8")
    except (OSError, UnicodeDecodeError):
        return []
    if "\0" in text:
        return []
    whole = list(enumerate(text.splitlines(), 1))
    if status == "??" or git(root, "cat-file", "-e", "HEAD:" + path).returncode != 0:
        return whole  # untracked, or new since HEAD
    diff = git(root, "diff", "HEAD", "--unified=0", "--no-color", "--no-ext-diff", "--", path)
    if diff.returncode != 0:
        return whole
    found, number = [], 0
    for line in diff.stdout.decode("utf-8", "replace").splitlines():
        hunk = HUNK.match(line)
        if hunk:
            number = int(hunk.group(1))
        elif line.startswith("+") and not line.startswith("+++"):
            found.append((number, line[1:]))
            number += 1
    return found


def dash_problems(root: Path, changes: Sequence[Tuple[str, str]]) -> List[str]:
    problems = []
    for status, path in changes:
        for number, text in added_lines(root, status, path):
            for dash, name in DASHES.items():
                if dash in text:
                    problems.append(f"{path}:{number}: {name}; write a plain hyphen or reword the line")
    return problems


def run_bounded(command: Sequence[str], root: Path, seconds: float) -> Tuple[Optional[int], str]:
    """Run `command` in its own process group for at most `seconds`. Returns (exit status, output); the status is None
    when the time ran out, and then the whole group is stopped."""
    if seconds <= 0:
        return None, ""
    process = subprocess.Popen(list(command), cwd=str(root), stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                               stderr=subprocess.STDOUT, start_new_session=True)
    try:
        out, _ = process.communicate(timeout=seconds)
        return process.returncode, out.decode("utf-8", "replace")
    except subprocess.TimeoutExpired:
        try:
            os.killpg(process.pid, signal.SIGKILL)
        except OSError:
            process.kill()
        out, _ = process.communicate()
        return None, out.decode("utf-8", "replace")


def run_checks(root: Path, changes: Sequence[Tuple[str, str]], limit: int) -> List[str]:
    """Every problem found, as lines for the agent to read; an empty list is a pass."""
    deadline = time.monotonic() + limit
    report = []
    dashes = dash_problems(root, changes)
    if dashes:
        report.append("stop-hook: the dash scan failed:")
        report.extend(dashes)
    command = ["make", "--no-print-directory", *FAST_TARGETS]
    status, out = run_bounded(command, root, deadline - time.monotonic())
    if status is None:
        report.append(f"stop-hook: `{' '.join(command)}` did not finish within {limit} seconds and was stopped.")
        report.extend(out.splitlines()[-40:])
    elif status != 0:
        report.append(f"stop-hook: `{' '.join(command)}` failed (exit {status}):")
        report.extend(out.splitlines()[-100:])
    return report


def counter_file(root: Path) -> Path:
    folder = os.environ.get("STOP_HOOK_STATE_DIR") or tempfile.gettempdir()
    key = hashlib.sha256(str(root.resolve()).encode("utf-8", "surrogateescape")).hexdigest()[:16]
    return Path(folder) / f"stop-hook-{key}.count"


def read_count(path: Path) -> int:
    try:
        text = path.read_text(encoding="ascii").strip() if path.is_file() and not path.is_symlink() else ""
    except (OSError, ValueError):
        return 0
    return int(text) if text.isdigit() else 0


def write_count(path: Path, value: int) -> bool:
    """Replace the count through a fresh file beside it, so a planted link is replaced and never written through."""
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        handle, name = tempfile.mkstemp(dir=str(path.parent), prefix=".stop-hook.")
        with os.fdopen(handle, "w", encoding="ascii") as stream:
            stream.write(f"{value}\n")
        os.replace(name, path)
        return True
    except OSError:
        return False


def termination_reason() -> str:
    """Why the Antigravity turn is ending, from the JSON on stdin; empty when there is none to read."""
    if sys.stdin is None or sys.stdin.isatty():
        return ""
    try:
        payload = json.loads(sys.stdin.read() or "{}")
    except (OSError, ValueError):
        return ""
    reason = payload.get("terminationReason", "") if isinstance(payload, dict) else ""
    return reason if isinstance(reason, str) else ""


def is_abnormal(reason: str) -> bool:
    return reason in ABNORMAL_EXACT or reason.startswith(ABNORMAL_PREFIXES)


def time_limit() -> int:
    asked = os.environ.get("STOP_HOOK_TIMEOUT", "")
    if asked.isascii() and asked.isdigit() and 1 <= int(asked) < HARD_LIMIT:
        return int(asked)
    return HARD_LIMIT


def allow(antigravity: bool, notice: str = "") -> int:
    if notice:
        print(notice, file=sys.stderr)
    if antigravity:
        print("{}")
    return 0


def block(antigravity: bool, text: str) -> int:
    print(text, file=sys.stderr)
    if antigravity:
        print(json.dumps({"decision": "continue", "reason": text[:REASON_MAX_CHARS]}))
        return 0
    return 2


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(prog="stop_hook_check.py", description=__doc__.split("\n\n")[0])
    parser.add_argument("--antigravity", action="store_true", help="answer in the Antigravity Stop hook format (JSON on stdout)")
    parser.add_argument("--reset", action="store_true", help="clear the count of failures in a row and exit")
    args = parser.parse_args(list(sys.argv[1:] if argv is None else argv))
    antigravity = args.antigravity

    root = find_root(Path(__file__).resolve().parent)
    if root is None:
        return allow(antigravity, "stop-hook: not in a git work tree, nothing checked.")
    counter = counter_file(root)
    if args.reset:
        if not write_count(counter, 0):
            print(f"stop-hook: cannot write {counter}.", file=sys.stderr)
            return 1
        return 0

    if antigravity and is_abnormal(termination_reason()):
        return allow(antigravity)
    changes = changed_paths(root)
    if not changes:
        return allow(antigravity)
    if shutil.which("make") is None:
        return allow(antigravity, "stop-hook: make is not on PATH, nothing checked.")

    report = run_checks(root, changes, time_limit())
    if not report:
        write_count(counter, 0)
        return allow(antigravity)

    count = read_count(counter)
    if count >= MAX_FAILURES:
        return allow(antigravity, f"stop-hook: the checks still fail, but {MAX_FAILURES} stops in a row were already blocked, so "
                                  "this one goes through. Get the checks green or run scripts/stop_hook_check.py --reset to "
                                  "arm the gate again.")
    if not write_count(counter, count + 1):
        return allow(antigravity, f"stop-hook: the checks fail, but {counter} cannot be written, so the cap of {MAX_FAILURES} "
                                  "cannot be kept and this stop goes through.")
    head = (f"stop-hook: checks failed (failure {count + 1} of {MAX_FAILURES} before the cap). Fix what is listed below, "
            "then finish again.")
    return block(antigravity, "\n".join([head, *report]))


if __name__ == "__main__":
    sys.exit(main())
