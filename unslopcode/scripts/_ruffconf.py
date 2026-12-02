"""What the real ruff says is enabled for a repository, and the file and line of the configuration that says so.

ruff decides. The set of enabled rule codes, the config file it used and the per-file ignores come from ruff's own
`check --show-settings` (the repository's configuration) and `check --isolated --show-settings` (ruff's built-in
defaults, with every config file ignored); a selector that is not a plain code is expanded by ruff too, with
`--isolated --select`. Nothing here merges configuration. The configuration files are read only to find the line a
selector or a per-file ignore stands on, so the answer can be traced; a line that cannot be found never changes the
answer. Standard library only; ruff is started once per question, with a timeout, caching off and nothing written.
"""
from __future__ import annotations

import os
import re
import subprocess
from typing import Callable, Dict, List, NamedTuple, Optional, Set, Tuple

import inventory

CODE = re.compile(r"^[A-Z]{1,9}[0-9]{3}$")
CODE_IN_LIST = re.compile(r"\(([A-Z]+[0-9]+)\)")
NO_FILES = re.compile(r"No files found")
SETTINGS_PATH = re.compile(r'^Settings path: "(.*)"$', re.M)
CONFIG_PROBLEM = re.compile(r"Failed to (?:parse|read)|TOML parse error|Failed to load|invalid configuration", re.I)
TABLES = ("", "tool.ruff", "tool.ruff.lint", "lint")  # "" is the top of a ruff.toml; a pyproject.toml starts in no table
IGNORE_TABLES = ("tool.ruff.lint.per-file-ignores", "tool.ruff.lint.extend-per-file-ignores", "lint.per-file-ignores",
                 "lint.extend-per-file-ignores", "per-file-ignores", "extend-per-file-ignores", "tool.ruff.per-file-ignores")
STRING = re.compile(r'"((?:[^"\\]|\\.)*)"|\'([^\']*)\'')
KEY = re.compile(r'^\s*("(?:[^"\\]|\\.)*"|\'[^\']*\'|[A-Za-z0-9_.-]+)\s*=\s*(.*)$')
HEADER = re.compile(r"^\s*\[\[?\s*([^\]]+?)\s*\]\]?\s*$")
EXTEND = re.compile(r"""^\s*extend\s*=\s*["']([^"']+)["']""")
EXTEND_DEPTH = 5


class RuffFailure(Exception):
    """ruff could not answer: `kind` is a reason kind (tool-missing, timeout, config-unreadable, no-files, tool-failed)."""

    def __init__(self, kind: str, message: str):
        super().__init__(message)
        self.kind = kind


class PerFileIgnore(NamedTuple):
    pattern: str
    negated: bool
    codes: Tuple[str, ...]


class Settings(NamedTuple):
    enabled: Set[str]
    config_path: Optional[str]  # as ruff printed it, None when no configuration file was used
    per_file_ignores: List[PerFileIgnore]


class Selector(NamedTuple):
    line: int
    key: str
    value: str


def error_text(stderr: str) -> str:
    lines = [line.strip() for line in stderr.strip().splitlines() if line.strip()]
    return " ".join(lines[:3]) if lines else "no error output"


def run_ruff(exe: str, argv: List[str], root: str, timeout: int) -> str:
    """ruff's standard output, or a RuffFailure that says why there is none."""
    try:
        done = subprocess.run([exe, *argv], cwd=root, capture_output=True, timeout=timeout)
    except subprocess.TimeoutExpired:
        raise RuffFailure("timeout", f"ruff did not finish within {timeout}s") from None
    except OSError as error:
        raise RuffFailure("tool-missing", f"ruff could not start: {error}") from None
    stdout, stderr = done.stdout.decode("utf-8", "replace"), done.stderr.decode("utf-8", "replace")
    if done.returncode:
        kind = "no-files" if NO_FILES.search(stderr) else "config-unreadable" if CONFIG_PROBLEM.search(stderr) else "tool-failed"
        raise RuffFailure(kind, f"ruff exited {done.returncode}: {error_text(stderr)}")
    return stdout


def version(exe: str, root: str, timeout: int) -> str:
    return run_ruff(exe, ["--version"], root, timeout).strip()


def parse_settings(text: str) -> Settings:
    """The enabled codes, the config file and the per-file ignores in the text of `check --show-settings`."""
    if "linter.rules.enabled = [" not in text:
        raise RuffFailure("tool-failed", "ruff printed settings this screen cannot read: no linter.rules.enabled list")
    block = text.split("linter.rules.enabled = [", 1)[1].split("\n]", 1)[0]
    path = SETTINGS_PATH.search(text)
    ignores: List[PerFileIgnore] = []
    if "linter.per_file_ignores = {" in text:
        section = text.split("linter.per_file_ignores = {", 1)[1].split("\n}", 1)[0]
        pattern, negated, codes, listing = "", False, [], False
        for line in section.splitlines():
            line = line.strip()
            if line.startswith("basename_matcher = "):
                pattern = line[len("basename_matcher = "):].strip('"')
            elif line.startswith("negated = "):
                negated = line.endswith("true")
            elif line.startswith("data = ["):
                codes, listing = [], True
            elif listing and line == "]":
                ignores.append(PerFileIgnore(pattern, negated, tuple(codes)))
                listing = False
            elif listing:
                codes += CODE_IN_LIST.findall(line)
    return Settings(set(CODE_IN_LIST.findall(block)), path.group(1) if path else None, ignores)


def resolve(exe: str, root: str, timeout: int) -> Settings:
    """What ruff enables for the repository with its own configuration."""
    return parse_settings(run_ruff(exe, ["check", "--show-settings", "--no-cache", "."], root, timeout))


def defaults(exe: str, root: str, timeout: int) -> Set[str]:
    """What ruff enables with every configuration file ignored: its own built-in selection."""
    return parse_settings(run_ruff(exe, ["check", "--isolated", "--show-settings", "--no-cache", "."], root, timeout)).enabled


def expand(exe: str, root: str, ref: str, timeout: int) -> Set[str]:
    """The codes a selector stands for, as ruff counts them: itself when it is one code, else ruff's own expansion."""
    if CODE.match(ref):
        return {ref}
    argv = ["check", "--isolated", "--select", ref, "--show-settings", "--no-cache", "."]
    return parse_settings(run_ruff(exe, argv, root, timeout)).enabled


def inside(root: str, path: str) -> Optional[str]:
    """`path` relative to the repository when it is inside it (links resolved on both sides), else None."""
    base, real = os.path.realpath(root), os.path.realpath(path)
    return os.path.relpath(real, base).replace(os.sep, "/") if real == base or real.startswith(base + os.sep) else None


def strip_comment(line: str) -> str:
    quote = ""
    for index, char in enumerate(line):
        if quote:
            quote = "" if char == quote else quote
        elif char in "'\"":
            quote = char
        elif char == "#":
            return line[:index]
    return line


def strings_in(text: str) -> List[str]:
    return [first or second for first, second in STRING.findall(text)]


def scan_toml(text: str, pyproject: bool) -> Tuple[List[Selector], List[Selector]]:
    """(selectors, per-file ignore keys): the `select` and `extend-select` strings, and the patterns of the per-file
    ignores, each with its line, found by reading the lines of a TOML file; ruff has already decided what they mean."""
    selectors: List[Selector] = []
    patterns: List[Selector] = []
    table, array = "" if not pyproject else "(none)", None
    for number, raw in enumerate(text.splitlines(), 1):
        line = strip_comment(raw)
        if array is not None:
            selectors += [Selector(number, array, value) for value in strings_in(line)]
            array = None if "]" in line else array
            continue
        header = HEADER.match(line)
        if header and not KEY.match(line):
            table = header.group(1).strip().strip("\"'")
            continue
        pair = KEY.match(line)
        if not pair:
            continue
        key, value = pair.group(1).strip("\"'"), pair.group(2)
        if table in TABLES and key in ("select", "extend-select"):
            selectors += [Selector(number, key, text_) for text_ in strings_in(value)]
            array = key if value.lstrip().startswith("[") and "]" not in value else None
        elif table in IGNORE_TABLES:
            patterns.append(Selector(number, key, value))
        elif table in TABLES and key in ("per-file-ignores", "extend-per-file-ignores"):
            patterns += [Selector(number, text_, "") for text_ in strings_in(value)]
    return selectors, patterns


def config_chain(root: str, first: str) -> List[str]:
    """The repository-relative paths of the config file ruff used and the files it `extend`s, inside the repository."""
    chain: List[str] = []
    path: Optional[str] = first
    for _ in range(EXTEND_DEPTH):
        relative = inside(root, path) if path else None
        if relative is None or relative in chain:
            break
        chain.append(relative)
        data = inventory.read_file(root, relative)
        match = next((EXTEND.match(line) for line in (data or b"").decode("utf-8", "replace").splitlines() if EXTEND.match(line)), None)
        path = os.path.join(os.path.dirname(os.path.join(root, relative)), match.group(1)) if match else None
    return chain


def covers(selector: str, code: str) -> bool:
    """A plain prefix test: a fallback only, because ruff matches a selector by linter (`B` does not cover BLE001)."""
    return selector == "ALL" or code.startswith(selector)


def find_selector(root: str, chain: List[str], code: str, covered: Callable[[str, str], bool] = covers) -> Optional[Dict[str, object]]:
    """The `select` or `extend-select` line of the configuration files that stands for `code`, or None.

    `covered(selector, code)` says whether a selector covers the code (redundancy.py passes ruff's own expansion). Of the
    entries that do, the exact code wins, then the longest selector, then the first in file order; `ALL` comes last."""
    found = []
    for relative in chain:
        data = inventory.read_file(root, relative)
        if data is None:
            continue
        selectors, _ = scan_toml(data.decode("utf-8", "replace"), os.path.basename(relative) == "pyproject.toml")
        for item in selectors:
            if covered(item.value, code):
                found.append((item.value != code, item.value == "ALL", -len(item.value), len(found), relative, item))
    if not found:
        return None
    *_, relative, item = min(found, key=lambda entry: entry[:4])
    return {"file": relative, "line": item.line, "selector": item.value}


def find_pattern(root: str, chain: List[str], pattern: str) -> Dict[str, object]:
    """The file and line a per-file ignore pattern stands on, or the first config file with no line when it is not found."""
    for relative in chain:
        data = inventory.read_file(root, relative)
        if data is None:
            continue
        _, patterns = scan_toml(data.decode("utf-8", "replace"), os.path.basename(relative) == "pyproject.toml")
        for item in patterns:
            if item.key == pattern:
                return {"file": relative, "line": item.line}
    return {"file": chain[0] if chain else None, "line": None}
