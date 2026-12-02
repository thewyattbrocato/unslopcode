"""Starting a project-written Node check: the one place that knows how node is run for it.

A check is a single ES module (`.mjs`) that uses only Node's built-in modules. detect runs it as a separate `node` process,
`node --permission --allow-fs-read=<scan root> --allow-fs-read=<script> SCRIPT --json PATH`, so the script can read the files
it is asked to check and nothing else: Node's permission model refuses every write, every child process and every worker,
and Node 25 and newer refuse the network too. The permission model is a seat belt for code that is trusted, not a sandbox for
code that is not; running a check is still running code, which is why it sits behind the consent eslint and knip need.
A node without `--permission` (older than 22.13) is skipped with that reason, never run without it.
"""
from __future__ import annotations

import os
import shutil
import subprocess
from typing import Dict, List, Optional, Tuple

from _toolrun import tool_version

MINIMUM = "22.13"
SUFFIX = ".mjs"  # a check script with this suffix is a Node check; any other is a Python one
NOT_INSTALLED = ("skipped: node is not installed; this script never installs tools; to get it, install Node.js "
                 f"{MINIMUM} or newer (a Node check runs under node --permission)")


def locate() -> Tuple[Optional[str], str, str]:
    """(executable, version, note). The executable is None when node is missing or cannot run a check under --permission."""
    exe = shutil.which("node")
    if exe is None:
        return None, "", NOT_INSTALLED
    version = tool_version(exe)
    try:
        probe = subprocess.run([exe, "--permission", "--version"], capture_output=True, timeout=30)
    except (OSError, subprocess.TimeoutExpired):
        return None, version, "skipped: node could not be started"
    if probe.returncode != 0:
        return None, version, (f"skipped: this node ({version or 'unknown version'}) has no --permission flag, which a Node check "
                               f"runs under; it needs Node.js {MINIMUM} or newer")
    return exe, version, ""


def argv(exe: str, script: str, root: str, target: str) -> List[str]:
    """The command that runs the check: read access to the scan root and to the script, and no other permission."""
    return [exe, "--permission", f"--allow-fs-read={os.path.realpath(root)}", f"--allow-fs-read={os.path.realpath(script)}",
            os.path.realpath(script), "--json", target]


def clean_env() -> Dict[str, str]:
    """The environment without any NODE_* variable, so NODE_OPTIONS cannot add code or flags to the run."""
    return {name: value for name, value in os.environ.items() if not name.startswith("NODE_")}
