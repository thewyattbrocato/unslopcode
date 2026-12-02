"""The marker a run leaves in its state file before it changes anything, and what the next run makes of it.

A run that is killed with no chance to clean up (SIGKILL, a power cut) cannot restore its files or finish its record. So
before the tool runs, the state file gets an `intent`: the unit, the commit it started from, the files it will change and, as
the run goes on, the fingerprints of those files as the tool left them and, before the commit, the commit's subject. A run
that ends in any way it can see clears the marker. One that does not leaves it, and the next run, which can only get the lock
when no other run is alive, reads it:

- HEAD is still the commit the dead run started from and git shows nothing changed: nothing is left, the marker is cleared;
- HEAD is still that commit and files are changed: those are the dead run's edits, or yours; they are named, each with what
  is known about it, with the one command that puts them back, and nothing is touched;
- HEAD is a commit made on top of that one, with the subject and the files the dead run was about to commit: that commit is
  the run's own, and `undo` adopts it into the state so it is reverted with the rest;
- anything else: named, not guessed at.

Standard library only.
"""
from __future__ import annotations

import os
import shlex
from typing import Dict, Optional, Sequence, Tuple

import _applygit
import fixplan
from _applygit import Git, GitError
from _applyrepo import listed

MAX_FILE_BYTES = 4 * 1024 * 1024


def start(kind: str, number: int, of: int, label: str, parent: str, files: Sequence[str], sites: Sequence[str], tested_by: Dict[str, str],
          before: Dict[str, Tuple[str, ...]]) -> dict:
    return {"kind": kind, "batch": number, "of": of, "label": label, "parent": parent, "files": list(files), "sites": list(sites),
            "tested_by": dict(tested_by), "stage": "fix", "before": {name: list(value) for name, value in before.items()},
            "written": None, "subject": "", "pgid": None}


MAX_PGID = 2 ** 31 - 1


def _texts(value: object) -> bool:
    return isinstance(value, list) and all(isinstance(item, str) for item in value)


def _prints(value: object) -> bool:
    return isinstance(value, dict) and all(isinstance(k, str) and _texts(v) for k, v in value.items())


def shape_problem(intent: object) -> Optional[str]:
    """Why a marker is not one this program wrote, as text, or None when its fields all have the types it reads them with.

    The marker is a file inside .git, so a wrong one needs write access there and is no boundary; but whatever it holds, the
    next run says so and refuses, and never fails with a traceback.
    """
    pgid = intent.get("pgid") if isinstance(intent, dict) else None
    good = (isinstance(intent, dict)
            and all(isinstance(intent.get(key), str) for key in ("kind", "label", "parent", "stage", "subject"))
            and type(intent.get("batch")) is int and type(intent.get("of", 0)) is int
            and _texts(intent.get("files")) and _texts(intent.get("sites"))
            and isinstance(intent.get("tested_by", {}), dict)
            and _prints(intent.get("before", {})) and (intent.get("written") is None or _prints(intent.get("written")))
            and (pgid is None or (type(pgid) is int and 0 <= pgid <= MAX_PGID)))
    if good:
        return None
    return ("the marker an earlier run of this plan left in its state file is not one this command wrote (it is damaged or was edited), so it "
            "is not used and nothing was changed. Look at `git status` and `git log` before you do anything else")


def committed_by_it(git: Git, intent: dict) -> Optional[str]:
    """The commit at HEAD when it is the one the interrupted run was making, else None."""
    try:
        head = git.head()[0]
        parent = git.run("rev-parse", "--verify", "-q", "HEAD^").out.decode().strip()
        if intent.get("stage") != "commit" or parent != intent.get("parent") or not intent.get("subject"):
            return None
        if git.text("log", "-1", "--format=%s", "HEAD") != intent["subject"]:
            return None
        changes = git.tree_changes(parent, head)
    except GitError:
        return None
    made = {name for kind, old, new, name in changes if kind == "M" and old == new}
    if made != set(intent.get("files", [])) or len(changes) != len(made):
        return None
    return head


def adopt(git: Git, state: dict, commit: str) -> dict:
    """Write the interrupted run's commit into the state as its own, and clear the marker. Returns the record."""
    intent = state["intent"]
    tree = git.text("rev-parse", f"{commit}^{{tree}}")
    files = list(intent["files"])
    record = {"kind": intent["kind"], "batch": intent["batch"], "of": intent.get("of", 0), "commit": commit, "parent": intent["parent"],
              "tree": tree, "files": files, "sites": list(intent["sites"]), "tested_by": dict(intent.get("tested_by", {})),
              "before_blobs": {name: git.blob_at(intent["parent"], name) for name in files},
              "after_blobs": {name: git.blob_at(commit, name) for name in files},
              "tests_before": "pass", "tests_after": "pass", "subject": intent["subject"], "adopted": True}
    state["commits"].append(record)
    state["intent"] = None
    return record


def _classify(top: str, intent: dict, name: str) -> str:
    now = list(_applygit.fingerprint(top, name, MAX_FILE_BYTES))
    before = intent.get("before", {}).get(name)
    written = (intent.get("written") or {}).get(name)
    if before is not None and now == before:
        return "as it was before"
    if written is not None and now == written:
        return "exactly as the fix left it"
    if written is not None:
        return "changed since the fix was written (by that run being killed midway, or by you)"
    return "differs from the committed file; the fix may have been cut off midway, or you changed it"


def problem(git: Git, top: str, state: dict) -> Optional[str]:
    """Why an earlier run's marker stops this one, or None when it is stale and harmless (the caller may clear it)."""
    intent = state.get("intent")
    if not intent:
        return None
    bad = shape_problem(intent)
    if bad:
        return bad
    try:
        head = git.head()[0]
    except GitError:
        return "the repository has no commit"
    parent = intent.get("parent", "")
    label = fixplan.show(intent.get("label", "a unit"))
    status = git.status()
    if head == parent:
        if not status:
            return None
        names = [name for _, name in status]
        mine = [name for name in intent.get("files", []) if name in names]
        others = [name for name in names if name not in mine]
        lines = [f"an earlier run of this plan was killed while it worked on {label}, so the edits it was making may still be in the working "
                 f"tree: {listed(mine) if mine else 'none of its files is changed'}. This command cannot tell them from yours."]
        lines += [f"  {name}: {_classify(top, intent, name)}" for name in mine]
        if others:
            lines.append(f"Also changed, and not by it: {listed(others)}.")
        if mine:
            lines.append("Look at `git diff` first. If nothing in those files is yours, put them back with:")
            lines.append("  " + " ".join(shlex.quote(part) for part in ["git", "-C", top, "checkout", "HEAD", "--", *mine]))
        pgid = intent.get("pgid")
        if isinstance(pgid, int) and pgid > 1:
            try:
                os.killpg(pgid, 0)
                running = "fix tool" if intent.get("stage") == "fix" else "test command"
                lines.append(f"Its {running} (process group {pgid}) may still be running: check with `ps -g {pgid}` before you stop it "
                             f"(`kill -- -{pgid}`).")
            except (ProcessLookupError, PermissionError, OSError, OverflowError):
                pass
        lines.append("Then run this command again.")
        return "\n".join(lines)
    commit = committed_by_it(git, intent)
    if commit:
        return (f"an earlier run of this plan was interrupted just after it made commit {commit[:12]}, which its state file does not list yet. "
                "`undo` finds that commit and reverts it with the rest of the plan; this command does not apply anything past it.")
    return (f"an earlier run of this plan was interrupted while it worked on {label}, and HEAD is {head[:12]}, not {parent[:12]} where that run "
            "started; this command does not guess, so look at it with git log and git status")
