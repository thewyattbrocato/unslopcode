"""Run one process for fixapply.py: bounded, killed as a group on a timeout, and never through a shell.

A fix tool or the repository's own test command can hang, print without end, or leave children behind. Every run here
starts its own session (so the whole group can be killed), reads the output through a pipe and keeps only the last
`keep` bytes of it (a program printing without end cannot fill the disk or the memory), has no input, and ends with the
group killed, so nothing the run started can write to the repository after fixapply.py has looked at it.

Environments are built here too. A tool gets a short list of variables (the PATH and what a program needs to run, no
variable that names a configuration, a plugin or code to load). The test command is the repository's own code, which the
user agreed to run, so it gets the caller's environment, less the variables that would point a git process it starts at
the repository fixapply.py is working in.

POSIX only: macOS and Linux. Standard library only.
"""
from __future__ import annotations

import contextlib
import os
import re
import shlex
import signal
import subprocess
import threading
import time
from collections import deque
from typing import Callable, Deque, Dict, Iterator, List, NamedTuple, Optional

KEEP_BYTES = 65536
TOOL_ENV_KEYS = ("PATH", "HOME", "USER", "LOGNAME", "LANG", "LC_ALL", "LC_CTYPE", "TMPDIR")
# The variables git itself clears before it runs a hook: they point a git process at one particular repository.
GIT_LOCATION_VARIABLES = (
    "GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE", "GIT_COMMON_DIR", "GIT_PREFIX", "GIT_OBJECT_DIRECTORY",
    "GIT_ALTERNATE_OBJECT_DIRECTORIES", "GIT_NAMESPACE", "GIT_CEILING_DIRECTORIES", "GIT_DISCOVERY_ACROSS_FILESYSTEM",
)
ASSIGNMENT = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*=")


class RunResult(NamedTuple):
    code: Optional[int]  # None when the program could not be started or was killed for running too long
    timed_out: bool
    output: bytes  # the last KEEP_BYTES of what it printed
    truncated: bool
    seconds: float
    error: str  # why it could not be started; empty otherwise


def tool_env() -> Dict[str, str]:
    found = {name: os.environ[name] for name in TOOL_ENV_KEYS if name in os.environ}
    found["TERM"] = "dumb"
    found["NO_COLOR"] = "1"
    return found


def test_env(original: Dict[str, str]) -> Dict[str, str]:
    """The environment the user ran fixapply.py in, less the variables that point git at one repository."""
    found = {name: value for name, value in original.items() if name not in GIT_LOCATION_VARIABLES}
    found["NO_COLOR"] = "1"
    return found


def kill_group(pid: int) -> None:
    try:
        os.killpg(pid, signal.SIGKILL)
    except (ProcessLookupError, PermissionError):
        pass


def wait_without_reaping(process: "subprocess.Popen[bytes]", timeout: float) -> bool:
    """Wait for the process to exit, True when `timeout` ran out first, without collecting its exit status yet.

    A process group is killed by its leader's id, and that id may belong to somebody else once the leader has been
    collected and the group is empty; so the group is killed first and the leader collected after.
    """
    waitid = getattr(os, "waitid", None)
    if waitid is None:
        try:
            process.wait(timeout=timeout)
        except subprocess.TimeoutExpired:
            return True
        return False
    deadline = time.monotonic() + timeout
    while True:
        if waitid(os.P_PID, process.pid, os.WEXITED | os.WNOWAIT | os.WNOHANG) is not None:
            return False
        if time.monotonic() >= deadline:
            return True
        time.sleep(0.02)


TERMINATING = ("SIGHUP", "SIGINT", "SIGQUIT", "SIGTERM")


def _terminating() -> List[int]:
    return [getattr(signal, name) for name in TERMINATING if hasattr(signal, name)]


def catch_terminating(handler: Callable[..., None]) -> None:
    """Route the signals that end a program politely (a closed terminal, Ctrl-C, kill) to `handler`.

    A signal that was ignored when the program started stays ignored: that is how `nohup` and a background job say they must
    not be stopped by it. SIGKILL cannot be caught.
    """
    for number in _terminating():
        try:
            if signal.getsignal(number) != signal.SIG_IGN:
                signal.signal(number, handler)
        except (ValueError, OSError):
            pass


@contextlib.contextmanager
def critical(reraise: bool) -> Iterator[None]:
    """Hold off the terminating signals while a step that must not be cut in two runs.

    A signal that arrives meanwhile is remembered. With `reraise` it is delivered as KeyboardInterrupt when the step is over,
    so the run still stops; without it, the step was cleaning up after a failure and the run goes on to report.
    """
    arrived: List[int] = []
    old = {}
    for number in _terminating():
        try:
            old[number] = signal.signal(number, lambda received, frame: arrived.append(received))
        except (ValueError, OSError):
            pass
    try:
        yield
    finally:
        for number, handler in old.items():
            try:
                signal.signal(number, handler)
            except (ValueError, OSError):
                pass
    if arrived and reraise:
        raise KeyboardInterrupt


def run(argv: List[str], cwd: str, env: Dict[str, str], timeout: float, keep: int = KEEP_BYTES,
        started: Optional[Callable[[int], None]] = None) -> RunResult:
    """Run `argv` (no shell) in `cwd`. At the end the process group is killed whether or not the run timed out.

    `started` is called with the process group's id as soon as the program is running, so that a run that is killed without
    a chance to clean up can still say which group to look for.
    """
    began = time.monotonic()
    try:
        process = subprocess.Popen(argv, cwd=cwd, env=env, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                   stderr=subprocess.STDOUT, start_new_session=True)
    except (OSError, ValueError) as error:
        return RunResult(None, False, b"", False, 0.0, f"{argv[0]} could not be started: {getattr(error, 'strerror', None) or error}")
    if started is not None:
        try:
            started(process.pid)
        except BaseException:
            kill_group(process.pid)
            process.wait()
            raise
    chunks: Deque[bytes] = deque()
    state = {"size": 0, "total": 0}

    def drain() -> None:
        stream = process.stdout
        while True:
            try:
                chunk = os.read(stream.fileno(), 65536)
            except OSError:
                return
            if not chunk:
                return
            state["total"] += len(chunk)
            chunks.append(chunk)
            state["size"] += len(chunk)
            while state["size"] - len(chunks[0]) >= keep:
                state["size"] -= len(chunks.popleft())

    reader = threading.Thread(target=drain, daemon=True)
    reader.start()
    try:
        timed_out = wait_without_reaping(process, timeout)
    except BaseException:
        kill_group(process.pid)
        process.wait()
        raise
    kill_group(process.pid)
    process.wait()
    reader.join(timeout=5)
    try:
        process.stdout.close()
    except OSError:
        pass
    data = b"".join(chunks)
    return RunResult(None if timed_out else process.returncode, timed_out, data[-keep:], state["total"] > len(data[-keep:]),
                     time.monotonic() - began, "")


def split_test_command(command: str) -> List[List[str]]:
    """The simple commands of a recorded test command, split at `&&`, each as an argument list; never a shell line.

    The commands the skill records are one command or several joined by `&&`. Any other shell syntax (`;`, `|`, `&`, a
    redirect, a subshell, a variable assignment in front) raises ValueError: this command does not run a shell, so it
    would run the words literally and not what the line means.
    """
    lexer = shlex.shlex(command, posix=True, punctuation_chars="&;|<>()")
    lexer.whitespace_split = True
    try:
        tokens = list(lexer)
    except ValueError as error:
        raise ValueError(f"the test command cannot be read ({error})") from None
    segments: List[List[str]] = [[]]
    for token in tokens:
        if token == "&&":
            segments.append([])
        elif token and all(char in "&;|<>()" for char in token):
            raise ValueError(f"the test command uses shell syntax ({token!r}) that this command does not run")
        else:
            segments[-1].append(token)
    if not all(segments) or ASSIGNMENT.match(segments[0][0]) or any(ASSIGNMENT.match(s[0]) for s in segments):
        raise ValueError("the test command is empty, has an empty part or starts a part with a variable assignment")
    return segments
