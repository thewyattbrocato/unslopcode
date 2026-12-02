"""Run a script under a Python audit hook that sees what the interpreter does, whatever the script catches.

Not a test module: test_audit_control.py, test_export_counts.py and test_export_counts_out.py use it.

A script can hide a network call from a patched `socket` function (it can import the original, or reach the network
through a program it starts), and it can swallow an exception a guard raises. The audit hook is called by the
interpreter itself for every socket operation, every started program and every rename, and `os._exit` ends the
process at once, so no `except` in the script can turn the event into a pass. The events are also logged to a file,
so a test can read what a run really did (which files it renamed, which it opened for writing).
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import List, NamedTuple

import helpers  # noqa: F401  (puts the skill's scripts on sys.path)

EXIT_ON_FORBIDDEN = 97
# Audit event names (docs.python.org, "Audit events table"): any of these means a network or program call.
FORBIDDEN = (
    "socket.", "subprocess.Popen", "os.system", "os.exec", "os.posix_spawn", "os.spawn", "os.fork", "os.forkpty",
    "webbrowser.open", "smtplib.", "ftplib.", "telnetlib.", "urllib.Request", "http.client.",
)
LOGGED = ("os.rename", "open", "os.remove", "os.mkdir", "os.chmod", "shutil.copymode")

LAUNCHER = r"""
import json, os, runpy, sys
forbidden = tuple(json.loads(os.environ["AUDIT_FORBIDDEN"]))
allowed = set(json.loads(os.environ["AUDIT_ALLOWED_PROGRAMS"]))
logged = set(json.loads(os.environ["AUDIT_LOGGED"]))
log = open(os.environ["AUDIT_LOG"], "a", buffering=1)
def hook(event, args):
    if event == "subprocess.Popen" and os.path.basename(str(args[0])) in allowed:
        return
    if event.startswith(forbidden):
        os.write(2, ("AUDIT-FORBIDDEN " + event + "\n").encode())
        os._exit(%d)
    if event in logged:
        log.write(json.dumps([event, [a if isinstance(a, (str, int, float)) or a is None else repr(a) for a in args]]) + "\n")
sys.argv = sys.argv[1:]
sys.path.insert(0, os.path.dirname(os.path.abspath(sys.argv[0])))
sys.addaudithook(hook)
runpy.run_path(sys.argv[0], run_name="__main__")
""" % EXIT_ON_FORBIDDEN


class Audited(NamedTuple):
    process: subprocess.CompletedProcess
    events: List[list]


def run(script: Path, *args: str, cwd: Path = None, env: dict = None, forbidden=FORBIDDEN, allow_programs=()) -> Audited:
    """Run `script` as a command with the hook installed; the events listed in LOGGED come back as [name, args] pairs.

    `allow_programs` names programs (by file name) the script may start; any other program, and any socket, is still forbidden."""
    with tempfile.TemporaryDirectory() as folder:
        log = Path(folder) / "events.jsonl"
        log.write_text("")
        environment = {**os.environ, **(env or {}), "AUDIT_LOG": str(log), "AUDIT_FORBIDDEN": json.dumps(list(forbidden)),
                       "AUDIT_LOGGED": json.dumps(list(LOGGED)),
                       "AUDIT_ALLOWED_PROGRAMS": json.dumps(list(allow_programs))}
        done = subprocess.run([sys.executable, "-B", "-c", LAUNCHER, str(script), *args], capture_output=True, cwd=cwd, env=environment)
        events = [json.loads(line) for line in log.read_text().splitlines() if line]
    return Audited(done, events)
