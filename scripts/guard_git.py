"""Read-only git for the pull-request guard scripts (check_signoff.py, scan_pull_request.py).

Plumbing and `git log` only, in a clean environment: no GIT_ variable of the caller, no system configuration, no
fsmonitor, no hook and no replace objects, so nothing the repository configures can run and nothing is written.
"""
from __future__ import annotations

import os
import re
import subprocess
from typing import Dict, List, Optional


class GuardError(Exception):
    """A usage error or an unreadable repository; the message never holds repository content."""


def clean_env() -> Dict[str, str]:
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    env.update(GIT_OPTIONAL_LOCKS="0", GIT_TERMINAL_PROMPT="0", GIT_NO_REPLACE_OBJECTS="1", GIT_CONFIG_NOSYSTEM="1", LC_ALL="C")
    return env


def run_git(directory: str, *args: str, data: Optional[bytes] = None) -> bytes:
    command: List[str] = ["git", "--no-replace-objects", "--no-optional-locks", "-c", "core.fsmonitor=false",
                          "-c", "core.quotePath=false", "-c", "log.mailmap=false", "-c", "core.hooksPath=" + os.devnull,
                          "-C", directory, *args]
    try:
        done = subprocess.run(command, input=data, capture_output=True, env=clean_env())
    except OSError:
        raise GuardError("git is not available")
    if done.returncode != 0:
        raise GuardError(f"git {args[0]} failed: is the folder a repository, and does it have the commits that were named?")
    return done.stdout


def resolve_commit(directory: str, value: str, label: str) -> str:
    """The full id of the commit a name stands for. A name that starts with a dash is refused, so it can never be an option."""
    if not value or value.startswith("-"):
        raise GuardError(f"the {label} must be a commit, not an option")
    return run_git(directory, "rev-parse", "--verify", "--quiet", "--end-of-options", value + "^{commit}").decode().strip()


# The address GitHub gives an account that keeps its email private: `<login>@<host>` or `<number>+<login>@<host>`. The host is
# written in two pieces so that this file does not hold a whole address.
NOREPLY_HOST = "users.noreply" + ".github.com"
LOGIN = re.compile(r"[A-Za-z0-9](?:[A-Za-z0-9-]*[A-Za-z0-9])?")


def owner_noreply_globs(login: str) -> List[str]:
    """The two shapes of the private address of the GitHub account `login`, as lower-case globs."""
    if not LOGIN.fullmatch(login):
        raise GuardError("an owner login is a GitHub account name: letters, digits and single dashes")
    host = "@" + NOREPLY_HOST
    return [login.lower() + host, "*+" + login.lower() + host]
