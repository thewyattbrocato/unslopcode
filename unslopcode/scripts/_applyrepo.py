"""The repository checks fixapply.py makes before it changes anything, shared by `apply` and `undo`. Nothing here writes.

Each check is a refusal with a reason the user can act on: not a git repository, a detached HEAD, a merge or rebase or
cherry-pick or revert half done, uncommitted changes or untracked files (never stashed, never cleaned), no committer
identity configured, a repository config that names a program git would run to compare files (a filter, a merge driver), a
plan whose commit no longer matches.

Standard library only.
"""
from __future__ import annotations

import os
from typing import List, NamedTuple, Optional, Tuple

import _applygit
import _applystate
import fixplan
from _applygit import Git, GitError

SHOWN = 8
MERGE_KEY_SUFFIXES = (".driver", ".recursive")
EXIT_REFUSED, EXIT_NO_TOOL, EXIT_STOPPED, EXIT_UNVERIFIED = 2, 3, 4, 5


class Refusal(Exception):
    def __init__(self, message: str, code: int = EXIT_REFUSED):
        super().__init__(message)
        self.code = code


class Repo(NamedTuple):
    git: Git
    top: str  # the top folder of the repository, links resolved
    git_dir: str
    prefix: str  # the folder the plan ran in, below the top ("" at the top), with its slash
    store: _applystate.Store


def listed(items: List[str]) -> str:
    return ", ".join(fixplan.show(i) for i in items[:SHOWN]) + (f" and {len(items) - SHOWN} more" if len(items) > SHOWN else "")


def open_repository(folder: str, expected_prefix: Optional[str]) -> Repo:
    """The repository that holds `folder`. With `expected_prefix`, `folder` must be exactly that folder below the top."""
    real = os.path.realpath(folder)
    if not os.path.isdir(real):
        raise Refusal(f"{fixplan.show(folder)} is not a folder; the plan was made for a repository that is not here")
    probe = Git(real)
    found = probe.run("rev-parse", "--show-toplevel", "--show-prefix", "--is-bare-repository")
    if found.code or not found.out.strip():
        raise Refusal(f"{fixplan.show(real)} is not a git repository (or not a working tree of one)")
    lines = found.out.decode("utf-8", "replace").split("\n")
    top, prefix = os.path.realpath(lines[0]), lines[1]
    if lines[2].strip() == "true":
        raise Refusal("a bare repository has no working tree to fix")
    if expected_prefix is not None and prefix != expected_prefix:
        raise Refusal(f"the plan was made for the folder {fixplan.show(expected_prefix) or 'at the top'} of a repository, and this is "
                      f"{fixplan.show(prefix) or 'the top'}; the plan does not belong to this checkout")
    git = Git(top, _applygit.user_excludes())
    try:
        git_dir = os.path.realpath(git.text("rev-parse", "--absolute-git-dir"))
    except GitError as error:
        raise Refusal(str(error)) from None
    return Repo(git, top, git_dir, prefix, _applystate.Store(git_dir))


def refuse_hazards(git: Git) -> None:
    """Refuse a repository whose own config names a program git would run on a file: a filter, or a merge driver."""
    done = git.run("config", "--list", "--includes", "--show-scope", "-z")
    if done.code:
        raise Refusal(f"the repository's git config cannot be read: {fixplan.show(done.err)}")
    tokens = done.out.decode("utf-8", "replace").split("\0")
    found = []
    for scope, entry in zip(tokens[0::2], tokens[1::2]):
        key, _, value = entry.partition("\n")
        if scope not in ("local", "worktree"):
            continue
        if fixplan.FILTER_KEY.match(key) and value not in fixplan.LFS_OWN_COMMANDS.get(key, ()):
            found.append(key)
        elif key.lower().startswith("merge.") and key.lower().endswith(MERGE_KEY_SUFFIXES):
            found.append(key)
    if found:
        raise Refusal(f"the repository's git config defines {listed(sorted(set(found)))}, a program git would run on a file; "
                      "review .git/config first. Nothing was changed")


def require_identity(git: Git) -> None:
    """The commits need the user's own name and email, configured; a guessed one is never used."""
    missing = [key for key in ("user.name", "user.email") if not git.config_value(key).strip()]
    if missing:
        raise Refusal(f"git has no {' and '.join(missing)} configured for this repository, so there is nobody to make the commits as; "
                      "set them with git config, then run this again. Nothing was changed")


def require_branch(git: Git) -> str:
    branch = git.branch()
    if branch is None:
        raise Refusal("HEAD is detached: a commit made here is on no branch and is easy to lose; switch to a branch first")
    pending = git.unfinished()
    if pending:
        raise Refusal(f"git has an unfinished operation in this repository ({', '.join(pending)}); finish or abort it first")
    return branch


def head_of(git: Git) -> Tuple[str, str]:
    try:
        return git.head()
    except GitError:
        raise Refusal("the repository has no commit yet") from None


def require_clean(git: Git, extra: str = "") -> None:
    """No change to a tracked file (staged or not), no untracked file, no file hidden from git status by a flag."""
    shown = git.status()
    hidden = [e[2:] for e in git.parts("ls-files", "-v", "-z") if e[0].islower() or e[0] == "S"]
    if shown or hidden:
        names = [name for _, name in shown] + hidden
        raise Refusal(f"the working tree is not clean ({listed(names)}); commit or restore it first (this command never stashes, "
                      f"cleans or commits anything but its own batches){extra}")


def chain_problem(git: Git, state: dict, base_head: str, base_tree: str) -> Optional[str]:
    """Why the commits this plan already made are not what the repository holds now, or None when HEAD is the last of them."""
    head, tree = head_of(git)
    commits = state["commits"] if state else []
    if state and state.get("intent"):
        return None  # an interrupted run's marker is read by _applyintent first; its own message says more than "stale"
    if not commits:
        if head != base_head or tree != base_tree:
            return (f"HEAD is {head[:12]} (tree {tree[:12]}), and the plan was made at {base_head[:12]} (tree {base_tree[:12]}); "
                    "the plan is stale, so make a new one with fixplan.py")
        return None
    if state.get("undone"):
        return "this plan was applied and then undone; it is used up, so make a new one with fixplan.py"
    parent = base_head
    for item in commits:
        if not (isinstance(item, dict) and isinstance(item.get("commit"), str) and git.commit_exists(item["commit"])):
            return "the state of this plan names a commit the repository does not have"
        found = git.run("rev-parse", "--verify", "-q", f"{item['commit']}^")
        if found.code or found.out.decode().strip() != parent or git.text("rev-parse", f"{item['commit']}^{{tree}}") != item.get("tree"):
            return "the state of this plan does not match the commits in the repository"
        parent = item["commit"]
    if head != parent:
        return f"HEAD is {head[:12]}, and the last commit of this plan is {parent[:12]}; HEAD has moved since, so the plan is stale"
    return None
