"""Running an analysis tool as a separate process and reading its JSON, shared by detect.py and the adapters it uses."""
from __future__ import annotations

import json
import os
import re
import subprocess
from typing import List, Optional, Tuple

AST_GREP_RULE_ERROR = 8  # ast-grep's exit code for a rule it cannot compile
NODE_ERROR = re.compile(r"^(?:[A-Za-z]+)?Error\b.*:|^Error\b")  # "Error: message", "TypeError: message": the line node prints for an uncaught throw
RUFF_UNKNOWN_SELECTOR = re.compile(r"unknown rule selector", re.I)  # what ruff says about a rule added in a later release


class ToolFailure(Exception):
    def __init__(self, message: str, code: Optional[int] = None, kind: str = "tool-failed"):
        super().__init__(message)
        self.code = code  # the tool's exit code, when it ran and exited
        self.kind = kind  # why the check could not run: a reason kind in REASON_ORDER


def relative_path(root: str, path: str) -> str:
    if not os.path.isabs(path):
        return os.path.normpath(path)
    for base in (os.path.abspath(root), os.path.realpath(root)):
        if path.startswith(base + os.sep):
            return path[len(base) + 1:]
    return os.path.relpath(path, root)


def error_line(lines: List[str]) -> str:
    """The line of a tool's stderr that says what went wrong.

    eslint prints "ESLint: <version>" and then the error, followed by advice or a stack trace, so
    its last line is a "common causes" item or a stack frame; knip starts the error with "ERROR:" and ends on
    a help line; ruff and ast-grep end on the error.
    """
    for index, line in enumerate(lines):
        if line.startswith("ESLint:"):
            message = [text.strip() for text in lines[index + 1:] if text.strip()]
            if message:
                return message[0]
    for line in lines:
        if line.startswith("ERROR:"):  # knip: "ERROR: <what went wrong>", then a blank line and a help line
            return line
    if lines and lines[-1].startswith("Node.js v"):  # node ends an uncaught error on its own version line; the error is above its stack
        for line in lines:
            if NODE_ERROR.match(line):
                return line
        named = [text for text in lines[:-1] if text.strip() and not text.lstrip().startswith("at ")]
        return named[-1] if named else lines[-1]
    return lines[-1] if lines else "no error output"


def run_json(argv: List[str], root: str, timeout: int, ok_codes: Tuple[int, ...], name: Optional[str] = None,
             stderr: Optional[List[str]] = None, env: Optional[dict] = None) -> object:
    name = name or os.path.basename(argv[0])
    try:
        done = subprocess.run(argv, cwd=root, capture_output=True, timeout=timeout, env=env)
    except subprocess.TimeoutExpired:
        raise ToolFailure(f"{name} timed out after {timeout}s", kind="timeout") from None
    except OSError as error:
        raise ToolFailure(f"{name} could not start: {error}", kind="tool-missing") from None
    if done.returncode not in ok_codes:
        lines = done.stderr.decode("utf-8", "replace").strip().splitlines()
        message = error_line(lines)
        kind = ("tool-too-old" if RUFF_UNKNOWN_SELECTOR.search(message)
                else "rule-failed" if done.returncode == AST_GREP_RULE_ERROR else "tool-failed")
        raise ToolFailure(f"{name} exited {done.returncode}: {message}", done.returncode, kind)
    if stderr is not None:
        stderr.extend(done.stderr.decode("utf-8", "replace").splitlines())
    if done.returncode and not done.stdout.strip():  # a non-zero exit with no report is not an empty report
        lines = done.stderr.decode("utf-8", "replace").strip().splitlines()
        raise ToolFailure(f"{name} exited {done.returncode} and printed no report: {error_line(lines)}", done.returncode, "tool-failed")
    try:
        return json.loads(done.stdout or b"[]")
    except ValueError:
        raise ToolFailure(f"{name} printed output that is not JSON", kind="tool-failed") from None


def tool_version(exe: str) -> str:
    try:
        done = subprocess.run([exe, "--version"], capture_output=True, timeout=30)
    except (OSError, subprocess.TimeoutExpired):
        return ""
    return done.stdout.decode("utf-8", "replace").strip()
