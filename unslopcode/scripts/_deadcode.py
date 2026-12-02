"""The dead-code finders detect runs as separate processes: vulture for Python, knip for TypeScript and JavaScript.

vulture reads source with Python's own parser and never runs it, so (unlike eslint) it needs no consent. It prints
text lines, `FILE:LINE: MESSAGE (N% confidence)`, and exits 0 (nothing found), 3 (found something), 1 (an error, or
a file it could not parse) or 2 (usage). Its own documentation says the confidence values are rough: unreachable
code and unused arguments are 100, an unused import 90, and an unused function, class, method, property, attribute
or variable 60, and a name called by string (`getattr`), by a framework or by a decorator is marked unused.

A check's `detection.ref` is comma-separated: exactly one `min-confidence=N` (0 to 100) and any number of
`kind=K`, K one of `function class method property attribute variable import`. A diagnostic counts for the check
when its confidence is at least N and, when kinds are given, it is an `unused K` finding of one of them. One vulture
run serves every vulture check: it runs at the lowest floor asked, and each check keeps only its own.

vulture is given every tracked Python file, not a folder, because it decides what is unused from the files it reads:
a function used only from another package, or only from a test, is used. `--scope` therefore narrows what is
reported, not what is read. Its own configuration (`[tool.vulture]` in pyproject.toml: ignore_names,
ignore_decorators, exclude) applies; the confidence floor on the command line wins over the file's.

knip reads a project from its entry files and reports files, exports and dependencies that nothing reaches. It may load the
repository's own configuration (knip.json, knip.config.ts, a plugin's config such as vite.config.ts), which is repository code,
and detect may run the repository's own copy under node_modules/.bin, so it runs behind the same consent as eslint: a caller
that was told no passes `--skip-tool knip`. A check's `detection.ref` is `--include TYPE[,TYPE...]`, TYPE one of KNIP_TYPES;
one run serves every knip check, with the union of the types asked, and each check keeps only the types it names. A site is the
file and line knip reports; knip reports an unused file with no line, so it is line 1. knip decides what is used from the
entry files it can infer, so a repository whose entries it cannot see gets false findings; `--scope` narrows what is
reported, not what knip reads. knip is run with no fixing, no cache and no progress output.
"""
from __future__ import annotations

import os
import re
import subprocess
from typing import Dict, List, Optional, Tuple

from _toolrun import ToolFailure, error_line, relative_path, run_json

Diagnostic = Tuple[str, int, str]  # path relative to the root, 1-based line, rule
UNUSED_KINDS = ("function", "class", "method", "property", "attribute", "variable", "import")
VULTURE_ARGV_LIMIT = 150_000  # bytes of file names one vulture command may carry; past this the run is inconclusive
VULTURE_OUTPUT = re.compile(r"^(?P<file>.+):(?P<line>\d+): (?P<message>.+) \((?P<confidence>\d+)% confidence(?:, \d+ lines?)?\)$")
VULTURE_UNUSED = re.compile(r"^unused (\w+) ")
VULTURE_SYNTAX = re.compile(r"^(?P<file>.+):(?P<line>\d+|None): (?!\w*Warning:)(?P<message>.+)$")  # a file it cannot parse, on stderr


def parse_vulture_ref(refs: List[str]) -> Tuple[int, Optional[frozenset]]:
    """(confidence floor, kinds or None for every kind) from a vulture check's `ref`; ValueError says what is wrong."""
    floors, kinds = [], set()
    for ref in refs:
        name, _, value = ref.partition("=")
        if name == "min-confidence" and value.isdigit() and 0 <= int(value) <= 100:
            floors.append(int(value))
        elif name == "kind" and value in UNUSED_KINDS:
            kinds.add(value)
        else:
            raise ValueError(f"vulture ref {ref!r} is not min-confidence=0..100 or kind=<{'|'.join(UNUSED_KINDS)}>")
    if len(floors) != 1:
        raise ValueError("a vulture ref needs exactly one min-confidence=N")
    return floors[0], frozenset(kinds) or None


def unused_kind(message: str) -> str:
    """`function` for "unused function 'f'"; `other` for unreachable code and unsatisfiable conditions."""
    found = VULTURE_UNUSED.match(message)
    return found.group(1) if found else "other"


def vulture_lines(text: str) -> List[Tuple[str, int, str, int]]:
    """(file, line, message, confidence) for each line of vulture's output; a line it cannot read is an error."""
    found = []
    for line in text.splitlines():
        match = VULTURE_OUTPUT.match(line)
        if match is None:
            raise ToolFailure(f"vulture printed a line detect cannot read: {line[:120]!r}", kind="tool-failed")
        found.append((match["file"], int(match["line"]), match["message"], int(match["confidence"])))
    return found


def in_scope_path(path: str, scope: Optional[str]) -> bool:
    if not scope:
        return True
    wanted = os.path.normpath(scope)
    return wanted == "." or path == wanted or path.startswith(wanted + os.sep)


def vulture_run(exe: str, root: str, checks: List[dict], scope: Optional[str], timeout: int,
                unparsed: Optional[list] = None, tracked: Optional[List[str]] = None) -> Dict[str, List[Diagnostic]]:
    wants = {check["id"]: parse_vulture_ref(check["refs"]) for check in checks}
    files = [path for path in (tracked or []) if path.endswith(".py") and os.path.isfile(os.path.join(root, path))]
    found: Dict[str, List[Diagnostic]] = {check["id"]: [] for check in checks}
    if not files:
        return found
    if sum(len(path) + 1 for path in files) > VULTURE_ARGV_LIMIT:
        raise ToolFailure(f"vulture was not run: {len(files)} Python files do not fit in one command, and vulture needs "
                          "them all to tell what is unused", kind="tool-failed")
    argv = [exe, "--min-confidence", str(min(floor for floor, _ in wants.values())),
            *("./" + path if path.startswith("-") else path for path in files)]
    try:
        done = subprocess.run(argv, cwd=root, capture_output=True, timeout=timeout)
    except subprocess.TimeoutExpired:
        raise ToolFailure(f"vulture timed out after {timeout}s", kind="timeout") from None
    except OSError as error:
        raise ToolFailure(f"vulture could not start: {error}", kind="tool-missing") from None
    stderr = done.stderr.decode("utf-8", "replace").splitlines()
    unreadable = [VULTURE_SYNTAX.match(line) for line in stderr]
    unreadable = [match for match in unreadable if match]
    if done.returncode not in (0, 3) and not (done.returncode == 1 and unreadable
                                              and not any(line.startswith("Error:") for line in stderr)):
        raise ToolFailure(f"vulture exited {done.returncode}: {error_line([line for line in stderr if line.strip()])}",
                          done.returncode, "tool-failed")
    for match in unreadable:
        if unparsed is not None:
            unparsed.append(("vulture", relative_path(root, match["file"]),
                             None if match["line"] == "None" else int(match["line"]), match["message"]))
    for file, line, message, confidence in vulture_lines(done.stdout.decode("utf-8", "replace")):
        path = relative_path(root, file)
        if not in_scope_path(path, scope):
            continue
        for check in checks:
            floor, kinds = wants[check["id"]]
            if confidence >= floor and (kinds is None or unused_kind(message) in kinds):
                found[check["id"]].append((path, line, check["id"]))
    return found


KNIP_TYPES = ("files", "exports", "types", "unlisted", "unresolved", "dependencies", "devDependencies", "optionalPeerDependencies",
              "binaries", "duplicates", "enumMembers", "namespaceMembers", "catalog", "catalogReferences")
KNIP_REF = re.compile(r"^--include (?P<types>[A-Za-z]+(?:,[A-Za-z]+)*)$")


def parse_knip_ref(refs: List[str]) -> frozenset:
    """The issue types of a knip check's `ref` (`--include a,b`; the comma split detect made is undone); ValueError says what is wrong."""
    found = KNIP_REF.match(",".join(refs))
    types = found["types"].split(",") if found else []
    if not types or any(kind not in KNIP_TYPES for kind in types):
        raise ValueError(f"knip ref {','.join(refs)!r} is not --include followed by issue types from {', '.join(KNIP_TYPES)}")
    return frozenset(types)


def knip_issues(report: object, types: frozenset) -> List[Tuple[str, str, int]]:
    """(issue type, file, line) from knip's JSON report for the types asked; a shape it does not know is a failure."""
    issues = report.get("issues") if isinstance(report, dict) else None
    if not isinstance(issues, list) or not all(isinstance(issue, dict) and isinstance(issue.get("file"), str) for issue in issues):
        raise ToolFailure("knip printed a report that is not a list of issues", kind="tool-failed")
    found = []
    for issue in issues:
        for kind in sorted(types):
            items = issue.get(kind, [])
            if not isinstance(items, list) or not all(isinstance(item, dict) for item in items):
                raise ToolFailure(f"knip printed a report whose {kind} are not a list", kind="tool-failed")
            for item in items:
                line = item.get("line", 1)  # an unused file has no line
                found.append((kind, issue["file"], line if type(line) is int and line >= 1 else 1))
    return found


def knip_run(exe: str, root: str, checks: List[dict], scope: Optional[str], timeout: int,
             unparsed: Optional[list] = None) -> Dict[str, List[Diagnostic]]:
    wants = {check["id"]: parse_knip_ref(check["refs"]) for check in checks}
    asked = frozenset().union(*wants.values())
    argv = [exe, "--no-progress", "--reporter", "json", "--include", ",".join(sorted(asked))]
    report = run_json(argv, root, timeout, (0, 1), "knip")
    found: Dict[str, List[Diagnostic]] = {check["id"]: [] for check in checks}
    for kind, file, line in knip_issues(report, asked):
        path = relative_path(root, file)
        if not in_scope_path(path, scope):
            continue
        for check in checks:
            if kind in wants[check["id"]]:
                found[check["id"]].append((path, line, check["id"]))
    return found
