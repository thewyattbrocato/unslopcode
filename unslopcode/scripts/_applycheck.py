"""The check that every changed line of a batch belongs to a reported site (check 5 of references/batched-fixes.md).

The tool that applies a fix is trusted with nothing: after it ran, the real change, as git sees it, must be exactly the
fix of the batch's own sites. It is read from git, not from the tool:

- the only changed paths are the batch's files, each changed in place: not added, deleted, renamed, retyped (a symlink for
  a file), or given another mode, and nothing is untracked or staged, so a tool that wrote another file, changed a
  permission or touched the index fails;
- every hunk of every file lies inside the union of the edit spans the plan recorded for that file's sites, and carries no more
  new lines than the edits it covers explain: git merges a line somebody adds right beside a site line with the tool's own change
  into one hunk, so a hunk's new lines are matched, in order, to its old lines (an edit adds lines only to a hunk that covers all its rows): a new line that is an old line with text cut out is
  the tool's when its edit adds no line, a line deleted outright leaves no new line, and any other new line has to be one the recorded edits add. A hunk with no old line, a
  pure insertion, is never explained by the tool's edits: a line the tool inserts cannot be told from one somebody saved there, so
  it fails the check, wherever it lies. The plan therefore never marks a fix that only inserts text as safe (fixsites.py: ruff's
  fix with equal start and end, eslint's with an empty range), so such a fix is a manual one and the run never applies it;
- no file is binary, and the lines added plus the lines deleted are at most the plan's cap: the size cap again, on the real
  diff, not on the tool's estimate.

A change git draws at another place than the tool's edit (a deleted line that is the same as its neighbour) fails the check
and the batch is restored. The check is best effort against an edit saved to the same lines while a fix runs, not a guarantee:
a line somebody saves that is itself a cut of a line the tool changes, for one, cannot be told from the tool's own change, and
nobody should edit the batch's files while an apply runs. It is strict where it can be, so it may also refuse a legitimate fix
(a multi-row edit that git draws in parts, say): the file is then left as the tool made it, named, with the command that puts it back.

Standard library only.
"""
from __future__ import annotations

import os
import re
import stat
from typing import List, Mapping, Sequence, Set, Tuple

from _applygit import FileSnapshot, Git

HUNK = re.compile(rb"^@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@")
REGULAR_MODES = ("100644", "100755")
KINDS = {"A": "added", "D": "deleted", "T": "changed from a file to something else", "U": "unmerged", "C": "copied", "R": "renamed"}


class Span(set):
    """The lines of a unit's edit spans for one file; it also keeps the edits (first line, last line, lines added), without repeats."""

    edits: Tuple[Tuple[int, int, int], ...] = ()


def span_lines(edits: Sequence[Tuple[int, int, int]]) -> Set[int]:
    lines = Span()
    for first, last, _ in edits:
        lines.update(range(first, last + 1))
    lines.edits = tuple(sorted({(first, last, added) for first, last, added in edits}))
    return lines


def raw_changes(git: Git) -> List[Tuple[str, str, str, str]]:
    """(kind, old mode, new mode, path) of every path whose working-tree content differs from HEAD."""
    tokens = git.must("diff", "--raw", "-z", "--no-renames", "--no-ext-diff", "--no-textconv", "--ignore-submodules=none",
                      "HEAD", "--").split(b"\0")
    found, index = [], 0
    while index < len(tokens) - 1:
        if not tokens[index].startswith(b":"):
            index += 1
            continue
        fields = tokens[index][1:].decode("ascii", "replace").split(" ")
        found.append((fields[4][:1] if len(fields) > 4 else "?", fields[0], fields[1], os.fsdecode(tokens[index + 1])))
        index += 2
    return found


def hunk_texts(git: Git, path: str) -> List[Tuple[int, int, int, List[bytes], List[bytes]]]:
    """(first old line, old lines, new lines, the old lines' text, the new lines' text) of each hunk against HEAD."""
    out = git.must("diff", "--unified=0", "--no-ext-diff", "--no-textconv", "--no-renames", "--no-color",
                   "--ignore-submodules=none", "HEAD", "--", path)
    found: List[Tuple[int, int, int, List[bytes], List[bytes]]] = []
    for line in out.split(b"\n"):
        match = HUNK.match(line)
        if match:
            old_count = 1 if match.group(2) is None else int(match.group(2))
            new_count = 1 if match.group(4) is None else int(match.group(4))
            found.append((int(match.group(1)), old_count, new_count, [], []))
        elif found and line[:1] == b"-" and not line.startswith(b"--- "):
            found[-1][3].append(line[1:].rstrip(b"\r"))
        elif found and line[:1] == b"+" and not line.startswith(b"+++ "):
            found[-1][4].append(line[1:].rstrip(b"\r"))
    return found


MAX_MATCHED = 100_000


def _cut_from(new: bytes, old: bytes) -> bool:
    """True when `new` is `old` with text cut out of it: what a partial edit leaves of a line. It is never empty, and never the whole line."""
    rest = iter(old)
    return len(new) < len(old) and bool(new.strip()) and all(byte in rest for byte in new)


def explained(edits: Sequence[Tuple[int, int, int]], first: int, old_count: int, new_count: int, old: List[bytes], new: List[bytes]) -> bool:
    """True when the recorded edits that cover a hunk that has old lines can account for all of its new lines.

    The new lines are matched, in order, to the old lines: a new line that is its old line with text cut out is the tool's own when
    the edit that covers that line adds nothing, and so is a line left outright (an old line with no new line, which lies inside the
    edit spans). Any other new line, a replaced or an inserted one, or a cut line whose edit adds a line (the line it adds is that
    one), has to be one of the lines the covering edits add, and there are no more of those than the edits' own count. An edit
    counts only for a hunk that covers all its rows: git draws only the lines that differ, so a hunk that holds part of a larger edit
    cannot tell the lines that edit adds from a line somebody saved beside it, and gets none of them.
    Anything more is somebody's own line merged into the hunk, which git does for a line added right beside a site line. A hunk
    too large to match is never explained.
    """
    last = first + old_count - 1
    edits = [(begin, end, added) for begin, end, added in edits if first <= begin and end <= last]
    predicted = sum(added for _, _, added in edits)
    if new_count <= predicted:
        return True
    if len(old) != old_count or len(new) != new_count or old_count * new_count > MAX_MATCHED:
        return False
    added_at = [sum(added for begin, end, added in edits if begin <= number <= end) for number in range(first, first + old_count)]
    cost = list(range(new_count + 1))
    for old_line, added in zip(old, added_at):
        row = [0]
        for j, new_line in enumerate(new):
            row.append(min(cost[j + 1], row[j] + 1, cost[j] + (0 if not added and _cut_from(new_line, old_line) else 1)))
        cost = row
    return cost[new_count] <= predicted


def outside_spans(git: Git, name: str, allowed: Set[int]) -> List[str]:
    """What is wrong with each hunk of the file's change against HEAD that the edit spans `allowed` do not account for, as text.

    [] when every hunk replaces or deletes lines inside the spans and carries no lines the recorded edits do not explain (see
    `explained`). A hunk that only adds lines is always a problem: see the module's description.
    """
    problems = []
    edits = getattr(allowed, "edits", None)
    for first, count, new_count, old, new in hunk_texts(git, name):
        if not count:
            problems.append(f"{name}: {new_count} line{'' if new_count == 1 else 's'} added after line {first} with none replaced, which the tool's "
                            "own edits never do, so it may be a line added beside a site or elsewhere")
            continue
        touched = f"lines {first} to {first + count - 1}" if count > 1 else f"line {first}"
        if not all(line in allowed for line in range(first, first + count)):
            problems.append(f"{name}: the change at {touched} is not inside the lines of any reported site")
        elif edits is not None and not explained(edits, first, count, new_count, old, new):
            problems.append(f"{name}: the change at {touched} has {new_count} new line{'' if new_count == 1 else 's'}, more than the tool's own edit "
                            "there explains, so a line may have been added beside it")
    return problems


def changed_line_total(git: Git) -> Tuple[int, List[str]]:
    """(lines added plus lines deleted against HEAD, the paths git shows as binary)."""
    total, binary = 0, []
    for entry in git.must("diff", "--numstat", "-z", "--no-renames", "--ignore-submodules=none", "HEAD", "--").split(b"\0"):
        if not entry:
            continue
        added, _, rest = entry.partition(b"\t")
        deleted, _, name = rest.partition(b"\t")
        if added == b"-" or deleted == b"-":
            binary.append(os.fsdecode(name))
        else:
            total += int(added) + int(deleted)
    return total, binary


def check_changes(git: Git, files: Sequence[str], spans: Mapping[str, Set[int]], cap_lines: int,
                  before: Mapping[str, FileSnapshot]) -> List[str]:
    """What is wrong with the working tree as a batch's change, as text; an empty list means every changed line belongs.

    `files` and `spans` are written from the top of the repository. `before` holds each file's bytes and permission bits
    from before the batch, which is where a file's mode and type are compared.
    """
    problems: List[str] = []
    wanted = set(files)
    for state, name in git.status():
        if state != " M":
            problems.append(f"{name}: git shows it as {'untracked' if state == '??' else repr(state)}, not as an edit of a tracked file")
        elif name not in wanted:
            problems.append(f"{name}: changed, and it is not a file of this batch")
    edited = []
    for kind, old_mode, new_mode, name in raw_changes(git):
        if name not in wanted:
            continue
        if kind != "M":
            problems.append(f"{name}: git shows the file as {KINDS.get(kind, 'not edited in place')}")
        elif old_mode != new_mode or old_mode not in REGULAR_MODES:
            problems.append(f"{name}: the file's mode changed from {old_mode} to {new_mode}")
        else:
            edited.append(name)
    for name in sorted(wanted):
        try:
            info = os.lstat(os.path.join(git.top, name))
        except OSError:
            problems.append(f"{name}: the file is gone")
            continue
        if not stat.S_ISREG(info.st_mode):
            problems.append(f"{name}: the file is no longer an ordinary file")
        elif stat.S_IMODE(info.st_mode) != before[name].mode:
            problems.append(f"{name}: the file's permissions changed from {before[name].mode:o} to {stat.S_IMODE(info.st_mode):o}")
        elif name not in edited and not any(p.startswith(f"{name}:") for p in problems):
            problems.append(f"{name}: the tool changed nothing in this file, so its sites are still there")
    for name in edited:
        problems += outside_spans(git, name, spans.get(name, set()))
    total, binary = changed_line_total(git)
    problems += [f"{name}: git shows the file as binary" for name in binary]
    if total > cap_lines:
        problems.append(f"the real change is {total} lines (added plus deleted), over the cap of {cap_lines}")
    return problems
