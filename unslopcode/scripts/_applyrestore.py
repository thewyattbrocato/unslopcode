"""Putting a unit's files back after a failed step, without ever overwriting what someone else wrote.

A unit that fails after the tool ran leaves the tool's edits in the working tree. They are put back with
`git checkout HEAD -- <files>`, and only a file that holds nothing but the fix is touched. Two things decide that:

- what changed from the file's bytes before the run to the bytes the tool left, read from git's diff against HEAD (which is
  those bytes): a changed line outside every line of the unit's own sites cannot be told from a save made while the tool ran, so
  the file is left as it is, named, and not put back (`suspects`). This is decided from the diff, never from a fingerprint taken
  after the tool, which would call whatever is in the file by then the fix's own;
- what the file holds when it is put back: its bytes are compared with the fingerprint taken the moment the tool ended, and the
  index entry must be the file's blob at HEAD or the blob of the tool's output. A file that holds anything else was changed by
  somebody else after the fix (an editor saving, a `git add`, a test command that rewrites sources, the user): it is left exactly
  as it is, named, and the restoration is reported as not complete.

The restoration is also never run unless HEAD is still the commit this run recorded, and every file that was put back is proved
to hold the bytes and permission bits it held before.

What this cannot see: a save that lands in the few milliseconds between the comparison and the checkout, an edit of a line the
tool itself was fixing (the tool's own edit replaces it, as running the tool by hand would), and the edit of a file that is
byte-identical to what the tool left.

Standard library only.
"""
from __future__ import annotations

import hashlib
from typing import Dict, List, NamedTuple, Sequence, Set, Tuple

import _applycheck
import _applygit
from _applygit import FileSnapshot, Git, GitError
from _applyrepo import listed

MAX_FILE_BYTES = 4 * 1024 * 1024
Written = Dict[str, Tuple[Tuple[str, ...], str]]  # path from the top -> (fingerprint of the file as the tool left it, its blob id)


class Restore(NamedTuple):
    ok: bool
    text: str
    left: Tuple[str, ...]  # what git status shows afterwards
    kept: Tuple[str, ...] = ()  # files not put back because they no longer held what the fix left


def safe_status(git: Git) -> List[Tuple[str, str]]:
    try:
        return git.status()
    except GitError:
        return [("??", "(git status could not be read)")]


def written_of(git: Git, top: str, files: Sequence[str]) -> Written:
    """The files as the tool left them: what to compare with before anything is put back."""
    found: Written = {}
    for path in files:
        print_ = _applygit.fingerprint(top, path, MAX_FILE_BYTES)
        blob = ""
        if print_[0] == "file":
            try:
                blob = git.worktree_blob(path)
            except GitError:
                blob = ""
        found[path] = (print_, blob)
    return found


def suspects(git: Git, top: str, files: Sequence[str], spans: Dict[str, Set[int]], before: Dict[str, FileSnapshot],
             written: Written) -> Dict[str, str]:
    """The files whose change since before the run is not only the fix's, and why: they are not put back, whatever they hold now.

    Called as soon as the tool has ended. A file is cleared only when git's diff of it against HEAD (the bytes it held before the
    run) lies wholly in the lines of the unit's sites and it still holds what `written` says. Whatever cannot be read is suspect.
    """
    found: Dict[str, str] = {}
    for path in files:
        try:
            held = _applygit.snapshot(top, path, MAX_FILE_BYTES)
        except OSError:
            continue  # gone, retyped or unreadable: the fingerprint comparison at restore time handles these
        if held.data == before[path].data:
            continue  # nothing of the file's content changed, so there is nothing of anyone's to protect
        try:
            outside = _applycheck.outside_spans(git, path, spans.get(path, set()))
            shown = bool(_applycheck.hunk_texts(git, path))
        except GitError:
            found[path] = "git could not show what changed in it, so it cannot be told from your own change"
            continue
        if outside:
            found[path] = ("a line outside the lines of the unit's sites changed while the run worked, and it cannot be told from a save of "
                           "yours made while the tool ran")
        elif not shown:
            found[path] = "its content changed in a way git's diff does not show as lines, so it cannot be told from your own change"
        elif path in written and _applygit.fingerprint(top, path, MAX_FILE_BYTES) != written[path][0]:
            found[path] = "its content changed again while it was being looked at after the tool"
    return found


def _before_print(held: FileSnapshot) -> Tuple[str, ...]:
    return ("file", hashlib.sha256(held.data).hexdigest())


def _foreign(top: str, path: str, before: FileSnapshot, written: Written, index, head_blob: str) -> str:
    """"" when the file holds only what the fix (or nothing yet) left in it and in the index; otherwise what is not the fix's."""
    now = _applygit.fingerprint(top, path, MAX_FILE_BYTES)
    allowed = {_before_print(before)}
    blobs = {head_blob}
    if path in written:
        allowed.add(written[path][0])
        if written[path][1]:
            blobs.add(written[path][1])
    if now not in allowed:
        return "its content is not what the fix left: it was changed after the fix"
    if index is None:
        return "the index could not be read"
    mode, blob, stage = index.get(path, ("", "", ""))
    if stage != "0" or blob not in blobs or mode not in ("100644", "100755"):
        return "the index holds content that is not the fix's or the committed one: it was staged or changed after the fix"
    return ""


def restore_unit(git: Git, top: str, tree: str, files: Sequence[str], head_blobs: Dict[str, str], before: Dict[str, FileSnapshot],
                 head: str, written: Written, suspect: Dict[str, str]) -> Restore:
    """Put the unit's files back to HEAD, except any that someone else changed, and prove what was done.

    `suspect` is what `suspects` found: a file in it is never put back, whatever it holds now.
    """
    try:
        now = git.head()[0]
    except GitError:
        now = ""
    if now != head:
        left = tuple(f"{state.strip()} {name}" for state, name in safe_status(git))
        return Restore(False, f"HEAD is {now[:12] or 'unreadable'}, not the recorded {head[:12]}, so nothing was restored; the unit's edits may "
                              "still be in its files", left)
    try:
        index = git.entries(list(files))
    except GitError:
        index = None
    restorable: List[str] = []
    kept: Dict[str, str] = {}
    for path in files:
        why = suspect.get(path) or _foreign(top, path, before[path], written, index, head_blobs.get(path, ""))
        if why:
            kept[path] = why
        else:
            restorable.append(path)
    problems = []
    if restorable:
        done = git.run("checkout", "HEAD", "--", *restorable, write=True)
        if done.code:
            problems.append(f"git checkout failed: {done.err}")
    for path in restorable:
        try:
            held = _applygit.snapshot(top, path, MAX_FILE_BYTES)
            if held.data == before[path].data and held.mode != before[path].mode and _applygit.set_mode(top, path, before[path].mode):
                held = _applygit.snapshot(top, path, MAX_FILE_BYTES)
        except OSError:
            problems.append(f"{path}: cannot be read after the restoration")
            continue
        if held != before[path]:
            problems.append(f"{path}: does not hold the bytes and permissions it held before the unit")
    status = safe_status(git)
    left = tuple(f"{state.strip()} {name}" for state, name in status)
    unexpected = [f"{state.strip()} {name}" for state, name in status if name not in kept]
    if unexpected:
        problems.append("git still shows changes: " + listed(unexpected))
    try:
        if git.head() != (head, tree):
            problems.append("HEAD or its tree changed during the restoration")
    except GitError:
        problems.append("HEAD cannot be read after the restoration")
    if kept:
        names = listed(sorted(kept))
        reasons = "; ".join(sorted({why for why in kept.values()}))
        problems.insert(0, f"{names} was NOT put back and was not touched: {reasons}. It holds the fix's own change, and may hold changes of yours as well")
    if problems:
        return Restore(False, "; ".join(problems), left, tuple(sorted(kept)))
    return Restore(True, f"The unit was restored and the restoration was verified: the files are byte-for-byte as before, git shows nothing "
                          f"changed, and HEAD and its tree ({tree[:12]}) are as before", (), ())
