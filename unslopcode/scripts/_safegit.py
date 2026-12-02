"""How the scripts start git: it may read the repository, and nothing else.

A repository carries its own git config, and a hostile one can name a program for git to run (a signature
checker, a filesystem monitor, a pager, an external diff) or leave a partial clone whose missing objects git
would fetch over the network and write into the repository. Every git process of the scripts is started here,
with the settings that close those doors and the environment that keeps git from fetching, asking or writing:

- the config keys that name a program are overridden on the command line, which outranks the repository's
  config and any file it includes;
- `--no-pager`, and for `git log` the caller adds `--no-ext-diff --no-textconv --no-show-signature`;
- `GIT_NO_LAZY_FETCH=1`, `GIT_ALLOW_PROTOCOL=none` and `protocol.allow=never`: an object a partial clone lacks is an
  error, never a download, even when the repository's own config allows a protocol;
- `core.attributesFile` and `core.excludesFile` point at /dev/null, so a config cannot name a file that blocks or
  never ends (the repository's own .gitattributes and .gitignore are still read);
- `GIT_OPTIONAL_LOCKS=0`: a read does not refresh the index.

Standard library only.
"""
from __future__ import annotations

import os
import subprocess
from typing import Dict, List, NamedTuple, Optional

OVERRIDES = (
    "core.fsmonitor=false", "core.hooksPath=/dev/null", "core.sshCommand=false", "core.askPass=false",
    "log.showSignature=false", "gpg.program=false", "gpg.openpgp.program=false", "gpg.x509.program=false",
    "gpg.ssh.program=false", "protocol.allow=never", "maintenance.auto=false", "gc.auto=0", "core.quotepath=false",
    "core.attributesFile=/dev/null", "core.excludesFile=/dev/null",
)
TIMEOUT = 60


class Result(NamedTuple):
    code: int
    out: bytes
    err: str


def env() -> Dict[str, str]:
    found = dict(os.environ)
    found.update(GIT_OPTIONAL_LOCKS="0", GIT_TERMINAL_PROMPT="0", GIT_NO_LAZY_FETCH="1", GIT_ALLOW_PROTOCOL="none", LC_ALL="C",
                 GIT_PAGER="cat")
    for name in ("GIT_EXTERNAL_DIFF", "GIT_ASKPASS", "GIT_SSH", "GIT_SSH_COMMAND", "GIT_PROXY_COMMAND", "SSH_ASKPASS"):
        found.pop(name, None)
    return found


def command(root: str, *args: str) -> List[str]:
    config: List[str] = []
    for setting in OVERRIDES:
        config += ["-c", setting]
    return ["git", "--no-pager", *config, "-C", root, *args]


def run(root: str, *args: str, stdin: Optional[bytes] = None, timeout: float = TIMEOUT) -> Result:
    """One git call to completion. Result.code is -1 when git could not be run or ran out of time."""
    try:
        done = subprocess.run(command(root, *args), input=stdin, capture_output=True, env=env(), timeout=timeout)
    except subprocess.TimeoutExpired:
        return Result(-1, b"", f"git did not finish within {timeout:g} seconds")
    except (OSError, subprocess.SubprocessError):
        return Result(-1, b"", "git could not be run")
    return Result(done.returncode, done.stdout, done.stderr.decode("utf-8", "replace").strip())
