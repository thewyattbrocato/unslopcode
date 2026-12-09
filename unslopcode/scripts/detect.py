"""Run the analysis tools that are already installed and rank what they find.

    detect.py [ROOT] --checks FILE [FILE ...] [--scope PATH] [--skip-tool TOOL] [--timeout SECONDS]
                [--all-unparsed]

Prints one JSON object, then exits 0 (clean), 1 (findings) or 2 (inconclusive): see "Exit status" below.
A checks file is a miniyaml sequence, or a catalog
mapping whose `entries` key holds that sequence. Each item needs
`id`, `severity` (high, medium or low) and `detection` with `method` (ruff,
eslint, ast-grep, script, vulture or knip) and `ref`: comma-separated rule codes or prefixes for
ruff, comma-separated rule names for eslint, a rule file path relative to the
checks file for ast-grep, a check script path relative to the checks file for
script, `min-confidence=N` and optional `kind=K` items for vulture, `--include TYPE[,TYPE]` for knip (see below). `detection.counter` is an optional ast-grep rule file whose first match
is a site that already follows the rule.

Script checks. A project-written check is a Python script that uses only the
standard library. detect runs it as `python -I -B SCRIPT --json PATH`, with the
repository as the working directory and PATH the `--scope` or `.`, and reads one
JSON object from stdout: `findings`, a list of `{file, line, message}`, and
`unchecked`, a list of the paths it did not check. The script parses the files and
never runs them. detect never runs a script that lives inside the scanned
repository, or inside the git repository that holds the scan root, unless the
script is inside the skill's own folder: a check lives in the skill or in a
folder of the user's own outside the repository, and a refused script's check is
reported as skipped with the reason. Whether a path is inside is decided by file
identity, not by how it is spelled. `--skip-tool script` skips the Python ones. A `.mjs` ref is a
Node check, run as `node --permission` (see _nodecheck.py) behind the same consent as eslint; `--skip-tool node`
skips it. A script
check's result also carries `unchecked`, the number of paths the script did not
check: a file that is not valid Python 3, a folder it could not list, a file that
is not a regular file, one over 2,000,000 bytes, or one that nests too deeply. Only
paths in the entry's scope count, and a path that is not source (a test, fixture,
generated, vendored or untracked file) is left out as `excluded` is; a folder counts
when it holds a tracked in-scope file.

Vulture checks (see _deadcode.py). vulture finds Python code that nothing uses. It reads every tracked
Python file, parses and never runs them, so it needs no consent, and detect runs it once, at the lowest
confidence floor any vulture check asks for; each check keeps only findings at or above its own floor and,
when it names kinds, of those kinds. A site is the file and line vulture reports. vulture marks an unused
function, class or method at 60% and says its values are rough: a name called by `getattr`, a framework or
a decorator is reported too, so such a finding is a place to look, never proof. `--scope` narrows what is
reported, not what vulture reads. A file vulture cannot parse is `unparsed`.

Knip checks (see _deadcode.py). knip finds files, exports and dependencies that nothing reaches in TypeScript and
JavaScript. detect runs it once, with the union of the issue types its checks name, read-only, and each check keeps only
its own types; a site is the file and line knip reports, and an unused file, which has no line, is line 1. knip decides
what is used from the entry files it can infer, so `--scope` narrows what is reported, not what it reads. Like eslint it
loads the repository's own configuration and plugins, which is repository code, and it comes from the repository's
node_modules/.bin or PATH, only when the repository has a package.json at its root; so it runs behind the same consent,
and `--skip-tool knip` does not run it at all.

Tools are looked up, never installed, and nothing here uses the network. ruff,
ast-grep and vulture come from PATH; eslint and knip come from the repository's node_modules/.bin
or PATH, eslint only when the repository has an eslint config at its root. Running
eslint loads that config, which is repository code. A missing or failing tool
skips its checks and says why. Tools run with the repository's own config, and
with fixing and caching off so the working tree is not written. `--skip-tool eslint`
(repeatable) does not run that tool at all, so a caller can honour a user's "no" to
running repository code; its checks are reported as skipped at the user's request.
`--scope PATH` must name an existing path inside the repository; `.` is the whole repository.

eslint rules. Each eslint check's rules are passed explicitly (`--rule 'name:
error'`), so a rule the repository's config leaves off, or never mentions,
still runs and reports what it finds; without that, such a check reports 0 and
looks clean. The repository's config still supplies the parser, plugins, globals,
ignores and `files`, and any options it sets for a rule are kept (a repo that sets
`no-empty` with `allowEmptyCatch` keeps that option); the rule's severity is
forced to error, so a rule the repo sets to "off" runs too. A rule the loaded
config cannot resolve (a plugin rule without its plugin) fails eslint's whole run,
so every eslint check in that run is skipped, not only the one that names the rule,
and each skipped entry carries eslint's message.

Catalog scope. A check item may carry the catalog's `scope` mapping; its `paths`
and `exclude` lists are globs, matched against each diagnostic's path relative
to the repository root (the `--scope` option above is a different thing: it
only narrows where the tools run). A diagnostic counts for a check only when
its file is in the check's scope. The glob language, defined here and nowhere
else:
  - Paths use `/` and are anchored at the repository root. A pattern has no
    implicit "any depth": `*.py` matches root files only, `**/*.py` any depth.
  - A leading `./` or `/` is ignored. A trailing `/` means the directory and
    everything under it, so `docs/` is `docs/**`.
  - `*` matches any run of characters except `/`; `?` matches one character
    except `/`. Nothing else is special (no `[...]` classes, no `{a,b}`), and
    matching is case-sensitive.
  - A whole segment `**` matches zero or more directories: `**/x` matches `x`
    and `a/b/x`, `a/**/b` matches `a/b` and `a/x/y/b`. A trailing `**` matches
    everything under the directory, at least one path segment: `a/**` matches
    `a/b` and `a/b/c`, not `a`. `**` inside a longer segment acts as `*`.
A path is in scope when `paths` is empty or missing, or one pattern matches it,
and no `exclude` pattern matches it. A check that declares neither has no
filtering. An exclude pattern wins over a paths pattern.

ast-grep languages. A rule file names one `language`, and ast-grep applies it to
the files whose suffix belongs to that language only: TypeScript covers .ts .mts
.cts, Tsx covers .tsx, JavaScript covers .js .jsx .mjs .cjs. AST_GREP_LANGUAGE
below is that table. A check whose rule file names one of these three languages
and whose `scope.languages` lists typescript and/or javascript runs the rule once
per ast-grep language of the suffixes of those catalog languages, with the rule's
`language` line replaced (typescript: TypeScript and Tsx; javascript: JavaScript),
so .tsx, .jsx, .mjs and .cjs files are scanned too. The catalog scope's `paths`
and `exclude` then decide which of those files count. A check without
`scope.languages`, or with another rule language, runs its rule file as written.
The same goes for its `detection.counter` rule.

A rule may use something only one of those grammars has (the angle-bracket
`type_assertion` of TypeScript does not exist in Tsx or JavaScript), so a run for a
language other than the rule's own can fail to compile (ast-grep exits 8). That is
"the rule does not apply to this language", and the run is skipped, only when none of
the check's `scope.paths` can reach a file of that language (see `paths_reach_language`:
a `.ts`-only rule is not run on `.tsx` files it could never report; a glob it cannot
decide counts as reaching, so the failure is not tolerated). Any other
failure is still a failure: a compile error for a language the paths do reach, a
failure of the rule's own language, a timeout or a crash skips the check with the
language named, never a silent clean.

Test-targeting checks. A check whose `scope.paths` all name test files (each
pattern, with every wildcard replaced by a placeholder name, classifies as `test`
under inventory.py) is about tests, for example "no .only in a test". Test files
count as source for such a check: its hits and counter-example may be in test
files. Vendored, generated and fixture files, and every other class, still never
count, and every other check still treats test files as not source.

Counts per check:
  diagnostics   what the tool reported for the check's rules, as a direct run would
  out_of_scope  those diagnostics in files outside the check's catalog scope
  excluded      the in-scope diagnostics in files that are not source (see inventory.py)
  hits          distinct file:line sites among the in-scope source diagnostics
  targets_tests whether the check is test-targeting (see above)
So diagnostics = out_of_scope + the excluded counts + the in-scope source diagnostics.
Checks are ranked by severity, then hits, then whether a counter-example exists.

Candidates for the model. The detector runs first and settles what it can: a diagnostic outside
the check's scope or in a file that is not source is only counted, in `out_of_scope` and
`excluded`. `sites` (at most SITE_LIMIT) are the in-scope source sites that remain, the only
candidates left to judge. A check item may carry `keep_when` and `drop_when`, each a non-empty list
of statements (every catalog entry that has a detector has `keep_when`; `drop_when` is optional); each ran check then carries the lists it has
beside its `sites`, and the model judges those sites against them.

What could not be read. A file that ruff cannot parse (a syntax error, or newer syntax than
the target version allows) or cannot read (not UTF-8, no permission, a link to nothing), or that
eslint cannot parse (a fatal parsing error, as for TypeScript under a JavaScript-only config), is
checked by no rule of that tool, so its absence from the counts is not a clean result. Such files
are listed in `unparsed` (tool, file, first line, the tool's message; source and test files only;
a file ruff could not read has no line and ruff's reason as the message) and counted by class in
`unparsed_excluded` (vendored, generated and so on). `unparsed_total` counts the listed kind and
`unparsed_by_tool` splits that count by tool. The list holds the first 20 files by name;
`--all-unparsed` prints all of them. stderr names the first few of each tool, with names escaped.
ast-grep recovers from syntax errors and reports none, so `unparsed` says nothing about its checks.

Exit status. The result's `status` is `clean`, `findings` or `inconclusive`, and the exit status is 0, 1
or 2 to match. `inconclusive` means the run could not honestly say clean, and `reasons` lists why, each
{kind, tool, checks, message} (and `count` for files): `tool-missing` (a tool, or the eslint config it
needs, is not there), `tool-too-old` (ruff does not know a selector), `tool-failed`, `rule-failed` (a rule
did not compile or run, a script's report was bad, or a script was refused), `timeout`, `unparsed` (files
no check of the tool read), `unchecked` (paths a script check could not check) and `skipped-by-request`
(`--skip-tool`). Any one of them makes the status `inconclusive`, never `clean`, and the findings of the checks
that did run are still listed, so an inconclusive run may also have findings; inconclusive wins the exit
status. The checks file or the repository could not be loaded, a usage error and a crash also exit 2, with
the message on stderr and no report. Before this, detect exited 0 whenever it printed a report, 1 only for
a checks file or repository it could not load, and showed a missing tool, an unparsed file or a timeout in
the JSON and on stderr alone.

One selector a tool does not know. ruff stops on a selector its version lacks (a rule added in a
later release). When the run of all ruff checks exits with an error, each ruff check runs alone,
so only the check whose selector fails is skipped, with ruff's message; the tool's status is then
`partial`. A timeout is not retried.
"""
from __future__ import annotations

import argparse
import functools
import json
import os
import re
import shutil
import sys
from collections import Counter
from concurrent.futures import Future, ThreadPoolExecutor
from pathlib import Path
from typing import Callable, Dict, List, Optional, Tuple

import _deadcode
import _nodecheck
import inventory
import miniyaml
from _toolrun import AST_GREP_RULE_ERROR, RUFF_UNKNOWN_SELECTOR, ToolFailure, error_line, relative_path, run_json, tool_version  # noqa: F401

Diagnostic = Tuple[str, int, str]  # path relative to the root, 1-based line, rule
Unparsed = Tuple[str, str, Optional[int], str]  # tool, path relative to the root, 1-based line (None: unread), the tool's message
SEVERITIES = {"high": 0, "medium": 1, "low": 2}
TOOLS = ("ruff", "eslint", "ast-grep", "script", "vulture", "knip", "node")
METHODS = tuple(tool for tool in TOOLS if tool != "node")  # a Node check is a `script` entry whose ref is a .mjs file
SKILL_DIR = Path(__file__).resolve().parents[1]
SITE_LIMIT = 3
NODE_SUFFIX = _nodecheck.SUFFIX
SYNTAX_ERROR_CODE = "invalid-syntax"  # what ruff puts in `code` for a file it cannot parse
UNPARSED_NAMES_SHOWN = 5  # file names in the stderr note
UNPARSED_CLASSES = {"source", "test", "skipped"}  # skipped: inventory could not read the file either, and it still counts
UNPARSED_LISTED = 20  # files `unparsed` lists unless --all-unparsed is given; the totals count them all
FAILED_TO_LINT = re.compile(r"^warning: Failed to lint (.+)$")  # what ruff says on stderr about a file it could not read
STATUS_EXIT = {"clean": 0, "findings": 1, "inconclusive": 2}  # the exit status of each result status
REASON_ORDER = ("tool-missing", "tool-too-old", "tool-failed", "rule-failed", "timeout", "unparsed", "unchecked", "skipped-by-request")
REACH_STATE_LIMIT = 20000  # paths_reach_language gives up, and says "reaches", past this many states
AST_GREP_LANGUAGE = {
    ".ts": "TypeScript", ".mts": "TypeScript", ".cts": "TypeScript", ".tsx": "Tsx",
    ".js": "JavaScript", ".jsx": "JavaScript", ".mjs": "JavaScript", ".cjs": "JavaScript",
}
RULE_LANGUAGE = re.compile(r"^language:[ \t]*[\"']?(\w+)[\"']?(?:[ \t]+#.*)?[ \t]*$", re.M)
ESLINT_ROOT_CONFIG = re.compile(r"^(eslint\.config\.[cm]?[jt]s|\.eslintrc(\.[cm]?js|\.json|\.ya?ml)?)$")


def split_refs(ref: str) -> List[str]:
    return [part.strip() for part in ref.split(",") if part.strip()]


@functools.lru_cache(maxsize=None)
def _segment_pattern(segment: str) -> "re.Pattern[str]":
    parts = ["[^/]*" if char == "*" else "[^/]" if char == "?" else re.escape(char)
             for char in re.sub(r"\*+", "*", segment)]
    return re.compile("".join(parts), re.S)


def _match_segments(pattern: Tuple[str, ...], parts: Tuple[str, ...]) -> bool:
    if not pattern:
        return not parts
    head, rest = pattern[0], pattern[1:]
    if head == "**":
        if not rest:
            return len(parts) >= 1
        return any(_match_segments(rest, parts[skip:]) for skip in range(len(parts) + 1))
    return bool(parts) and _segment_pattern(head).fullmatch(parts[0]) is not None and _match_segments(rest, parts[1:])


def glob_segments(pattern: str) -> Tuple[str, ...]:
    """The pattern as path segments: a leading `./` or `/` dropped, a trailing `/` read as `/**`."""
    while pattern.startswith("./"):
        pattern = pattern[2:]
    pattern = pattern.lstrip("/")
    if pattern.endswith("/"):
        pattern += "**"
    return tuple(segment for segment in pattern.split("/") if segment)


def glob_match(pattern: str, path: str) -> bool:
    """Whether a repository-relative `/` path matches a scope glob (language: see the module docstring)."""
    return _match_segments(glob_segments(pattern), tuple(path.split("/")))


def in_scope(scope: dict, path: str) -> bool:
    """True when `path` is in the catalog scope: matches `paths` (or none are declared) and no `exclude`."""
    normal = path.replace(os.sep, "/")
    if scope["paths"] and not any(glob_match(pattern, normal) for pattern in scope["paths"]):
        return False
    return not any(glob_match(pattern, normal) for pattern in scope["exclude"])


def placeholder_path(pattern: str) -> str:
    """A concrete path the glob matches, every wildcard replaced by the name `x`."""
    return "/".join(re.sub(r"[*?]+", "x", segment) for segment in glob_segments(pattern))


def targets_tests(scope: dict) -> bool:
    """True when every `paths` pattern names test files, by the inventory's own definition of a test file."""
    return bool(scope["paths"]) and all(
        inventory.classify_path(placeholder_path(pattern)) == "test" for pattern in scope["paths"])


def parse_scope(item: dict, where: str) -> dict:
    scope = item.get("scope")
    if scope is None:
        return {"paths": [], "exclude": [], "languages": []}
    if not isinstance(scope, dict):
        raise SystemExit(f"{where}: scope must be a mapping")
    parsed = {}
    for key in ("paths", "exclude", "languages"):
        value = scope.get(key, [])
        if not isinstance(value, list) or not all(isinstance(glob, str) and glob for glob in value):
            raise SystemExit(f"{where}: scope.{key} must be a list of non-empty glob strings")
        parsed[key] = value
    return parsed


def parse_criteria(item: dict, where: str) -> dict:
    """The check's `keep_when` and `drop_when` lists when the checks file gives them: statements the model judges sites against."""
    found = {}
    for key in ("keep_when", "drop_when"):
        if key in item:
            statements = item[key]
            if not isinstance(statements, list) or not statements or not all(isinstance(text, str) and text.strip() for text in statements):
                raise SystemExit(f"{where}: {key} must be a list of non-empty strings")
            found[key] = statements
    return found


def load_checks(paths: List[str]) -> List[dict]:
    checks: List[dict] = []
    for path in paths:
        try:
            items = miniyaml.loads(Path(path).read_text(encoding="utf-8"))
        except (OSError, miniyaml.YamlError) as error:
            raise SystemExit(f"{path}: {error}")
        if isinstance(items, dict) and isinstance(items.get("entries"), list):
            items = items["entries"]
        if not isinstance(items, list):
            raise SystemExit(f"{path}: expected a sequence of checks")
        for number, item in enumerate(items, 1):
            checks.append(parse_check(item, Path(path), number))
    seen = set()
    for check in checks:
        if check["id"] in seen:
            raise SystemExit(f"duplicate check id {check['id']}")
        seen.add(check["id"])
    return checks


def parse_check(item: object, path: Path, number: int) -> dict:
    where = f"{path}: item {number}"
    detection = item.get("detection") if isinstance(item, dict) else None
    if not isinstance(item, dict) or not isinstance(item.get("id"), str) or not isinstance(detection, dict):
        raise SystemExit(f"{where}: needs id and detection")
    if item.get("severity") not in SEVERITIES:
        raise SystemExit(f"{where}: severity must be one of {', '.join(SEVERITIES)}")
    tool, ref, counter = detection.get("method"), detection.get("ref"), detection.get("counter")
    if tool not in METHODS:
        raise SystemExit(f"{where}: detection.method must be one of {', '.join(METHODS)}")
    if not isinstance(ref, str) or not split_refs(ref):
        raise SystemExit(f"{where}: detection.ref is required")
    if tool in ("vulture", "knip"):
        try:
            (_deadcode.parse_vulture_ref if tool == "vulture" else _deadcode.parse_knip_ref)(split_refs(ref))
        except ValueError as error:
            raise SystemExit(f"{where}: {error}")
    rule_files = [("ref", ref)] if tool in ("ast-grep", "script") else []
    if tool == "script" and isinstance(ref, str) and ref.endswith(NODE_SUFFIX):
        tool = "node"
    rule_files += [("counter", counter)] if counter is not None else []
    scope = parse_scope(item, where)
    criteria = parse_criteria(item, where)
    resolved = {}
    for key, value in rule_files:
        target = (path.parent / str(value)).resolve()
        if not isinstance(value, str) or not target.is_file():
            raise SystemExit(f"{where}: detection.{key} is not a rule file: {value}")
        resolved[key] = str(target)
    return {
        "id": item["id"], "severity": item["severity"], "tool": tool,
        "refs": split_refs(ref), "rule_file": resolved.get("ref"), "counter_file": resolved.get("counter"),
        "scope": scope, "targets_tests": targets_tests(scope), **criteria,
    }


def has_eslint_config(root: str, tracked: List[str]) -> bool:
    if any("/" not in path and ESLINT_ROOT_CONFIG.match(path) for path in tracked):
        return True
    data = inventory.read_file(root, "package.json") if "package.json" in tracked else None
    try:
        return data is not None and "eslintConfig" in json.loads(data)
    except (ValueError, TypeError):
        return False


INSTALL_HINTS = {
    "ruff": "pip install ruff",
    "ast-grep": "pip install ast-grep-cli, or npm install --global @ast-grep/cli",
    "eslint": "npm install --save-dev eslint, and an eslint config at the repository root",
    "vulture": "pip install vulture",
    "knip": "npm install --save-dev knip, and a package.json at the repository root",
}


def locate(tool: str, root: str, tracked: List[str]) -> Tuple[Optional[str], str, str]:
    """(executable, version, note). The executable is None when the tool must be skipped."""
    if tool == "eslint":
        if not has_eslint_config(root, tracked):
            return None, "", "skipped: the repository has no eslint config at its root"
        local = os.path.join(root, "node_modules", ".bin", "eslint")
        candidates = [local if os.access(local, os.X_OK) else shutil.which("eslint")]
    elif tool == "knip":
        if "package.json" not in tracked:
            return None, "", "skipped: the repository has no package.json at its root"
        local = os.path.join(root, "node_modules", ".bin", "knip")
        candidates = [local if os.access(local, os.X_OK) else shutil.which("knip")]
    elif tool == "node":
        return _nodecheck.locate()
    elif tool == "script":
        candidates = [sys.executable]
    elif tool == "ast-grep":
        candidates = [shutil.which(name) for name in ("ast-grep", "sg")]
    else:
        candidates = [shutil.which(tool)]
    for exe in candidates:
        version = tool_version(exe) if exe else ""
        if exe and (tool != "ast-grep" or "ast-grep" in version):
            return exe, version, ""
    hint = f"; to get it, run: {INSTALL_HINTS[tool]}" if tool in INSTALL_HINTS else ""
    return None, "", f"skipped: {tool} is not installed; this script never installs tools{hint}"


def unread_files(root: str, lines: List[str]) -> List[Tuple[str, str]]:
    """(file, reason) for each `warning: Failed to lint FILE: REASON` line of ruff's stderr.

    A file name can hold ": ", so the split is the first one that leaves a name that exists."""
    found = []
    for line in lines:
        match = FAILED_TO_LINT.match(line)
        if match is None:
            continue
        text = match.group(1)
        splits = [at for at in range(len(text)) if text.startswith(": ", at)]
        if not splits:
            continue
        at = next((at for at in splits if os.path.lexists(os.path.join(root, text[:at]))), splits[0])
        found.append((relative_path(root, text[:at]), text[at + 2:]))
    return found


def ruff_run(exe: str, root: str, checks: List[dict], scope: Optional[str], timeout: int,
             unparsed: Optional[List[Unparsed]] = None) -> Dict[str, List[Diagnostic]]:
    selectors = sorted({ref for check in checks for ref in check["refs"]})
    argv = [exe, "check", "--select", ",".join(selectors), "--output-format", "json",
            "--no-cache", "--no-fix", "--exit-zero", scope or "."]
    found: Dict[str, List[Diagnostic]] = {check["id"]: [] for check in checks}
    warnings: List[str] = []
    for item in run_json(argv, root, timeout, (0,), stderr=warnings):
        code = item.get("code")
        if code is None or code == SYNTAX_ERROR_CODE:  # ruff names a syntax error by code, older ruff by no code at all
            if unparsed is not None:
                unparsed.append(("ruff", relative_path(root, item["filename"]), item["location"]["row"], item.get("message", "")))
        elif code:
            diagnostic = (relative_path(root, item["filename"]), item["location"]["row"], code)
            for check in checks:
                if code.startswith(tuple(check["refs"])):
                    found[check["id"]].append(diagnostic)
    if unparsed is not None:
        unparsed.extend(("ruff", name, None, reason) for name, reason in unread_files(root, warnings))
    return found


def eslint_run(exe: str, root: str, checks: List[dict], scope: Optional[str], timeout: int,
               unparsed: Optional[List[Unparsed]] = None) -> Dict[str, List[Diagnostic]]:
    found: Dict[str, List[Diagnostic]] = {check["id"]: [] for check in checks}
    rules = [arg for ref in sorted({ref for check in checks for ref in check["refs"]}) for arg in ("--rule", f"{ref}: error")]
    for report in run_json([exe, scope or ".", "--format", "json", "--no-cache", *rules], root, timeout, (0, 1)):
        for message in report["messages"]:
            if message.get("ruleId") is None and message.get("fatal"):  # a parsing error: no rule ran on this file
                if unparsed is not None:
                    unparsed.append(("eslint", relative_path(root, report["filePath"]), message.get("line", 1),
                                     message.get("message", "")))
            for check in checks:
                if message.get("ruleId") in check["refs"]:
                    found[check["id"]].append((relative_path(root, report["filePath"]), message["line"], message["ruleId"]))
    return found


def rule_text_and_language(rule_file: str) -> Tuple[str, str]:
    try:
        text = Path(rule_file).read_text(encoding="utf-8")
    except OSError as error:
        raise ToolFailure(f"cannot read rule file {rule_file}: {error}", kind="rule-failed") from None
    found = RULE_LANGUAGE.search(text)
    return text, found.group(1) if found else ""


def ast_grep_languages(scope: dict, declared: str) -> List[str]:
    """The ast-grep languages to run a rule in; [] means run the rule file as written."""
    if declared not in set(AST_GREP_LANGUAGE.values()):
        return []
    wanted = {AST_GREP_LANGUAGE[suffix] for suffix, language in inventory.LANGUAGES.items()
              if suffix in AST_GREP_LANGUAGE and language in scope.get("languages", [])}
    return sorted(wanted)


def _segment_tokens(segment: str) -> List[str]:
    """A glob segment as tokens: each literal character, `?`, and `*` (a run of stars is one)."""
    tokens: List[str] = []
    for char in segment:
        if char != "*" or not tokens or tokens[-1] != "*":
            tokens.append(char)
    return tokens


def _segment_can_end_with(segment: str, suffix: str) -> Optional[bool]:
    """Whether some file name that the glob segment matches ends with `suffix`; None if undecided.

    It searches the glob's matcher together with how much of the suffix the name read so far ends
    in, over the glob's own characters, the suffix's and one character that is neither. None means
    the search grew past REACH_STATE_LIMIT.
    """
    tokens = _segment_tokens(segment)
    letters = {char for char in tokens if char not in "*?"} | set(suffix)
    spare = next(chr(code) for code in range(0xE000, 0xF8FF) if chr(code) not in letters)
    alphabet = sorted(letters) + [spare]

    def close(positions: set) -> frozenset:
        closed = set(positions)
        for position in positions:
            while position < len(tokens) and tokens[position] == "*":
                position += 1
                closed.add(position)
        return frozenset(closed)

    def matched(kept: int, char: str) -> int:
        """How long a prefix of `suffix` the text ends in, after reading `char` when it ended in `kept`."""
        text = suffix[:kept] + char
        return max(size for size in range(len(suffix) + 1) if text.endswith(suffix[:size]))

    start = (close({0}), 0)
    seen, pending = {start}, [start]
    while pending:
        positions, kept = pending.pop()
        if len(tokens) in positions and kept == len(suffix):
            return True
        for char in alphabet:
            following = set()
            for position in positions:
                if position < len(tokens) and tokens[position] in ("*", "?", char):
                    following.add(position if tokens[position] == "*" else position + 1)
            if following:
                state = (close(following), matched(kept, char))
                if state not in seen:
                    if len(seen) >= REACH_STATE_LIMIT:
                        return None
                    seen.add(state)
                    pending.append(state)
    return False


def paths_reach_language(scope: dict, language: str) -> bool:
    """Whether some `scope.paths` glob can match a file of the ast-grep `language`; no `paths` reaches all.

    The folders of a glob can always be filled in, so only its last segment decides: a trailing `**`
    matches any file name, and any other last segment is searched for a name that ends with one of
    the language's suffixes. It fails closed: a glob the search cannot decide counts as reaching, so
    a rule's compile failure is tolerated only when no file of the language can possibly match.
    """
    if not scope.get("paths"):
        return True
    suffixes = [suffix for suffix, name in AST_GREP_LANGUAGE.items() if name == language]
    for pattern in scope["paths"]:
        segments = glob_segments(pattern)
        if not segments:
            continue  # a glob with no segment matches no file
        if segments[-1] == "**":
            return True
        if any(_segment_can_end_with(segments[-1], suffix) is not False for suffix in suffixes):
            return True
    return False


def ast_grep_scan(exe: str, root: str, rule_file: str, scope: Optional[str], timeout: int,
                  check_scope: Optional[dict] = None) -> List[Diagnostic]:
    text, declared = rule_text_and_language(rule_file)
    languages = ast_grep_languages(check_scope or {}, declared)
    runs = [(None, ["--rule", rule_file])] if not languages else [
        (language, ["--rule", rule_file] if language == declared else
         ["--inline-rules", RULE_LANGUAGE.sub(f"language: {language}", text, count=1)])
        for language in languages
    ]
    found: List[Diagnostic] = []
    for language, rule_args in runs:
        argv = [exe, "scan", *rule_args, "--json=compact", scope or "."]
        try:
            matches = run_json(argv, root, timeout, (0, 1))
        except ToolFailure as error:
            if (language and language != declared and error.code == AST_GREP_RULE_ERROR
                    and not paths_reach_language(check_scope or {}, language)):
                continue  # the rule does not compile there, and its paths never reach those files
            raise ToolFailure(f"{error} (rule run as {language})" if language else str(error), error.code, error.kind) from None
        found += [(relative_path(root, match["file"]), match["range"]["start"]["line"] + 1, match.get("ruleId", ""))
                  for match in matches]
    return found


def ast_grep_run(exe: str, root: str, checks: List[dict], scope: Optional[str], timeout: int,
                 unparsed: Optional[List[Unparsed]] = None) -> Dict[str, List[Diagnostic]]:
    # ast-grep recovers from syntax errors and reports none, so there is nothing to add to `unparsed`.
    return {check["id"]: ast_grep_scan(exe, root, check["rule_file"], scope, timeout, check["scope"]) for check in checks}


def at_or_below(path: Path, folder: Path) -> bool:
    """Whether `path` is `folder` or somewhere under it, decided by file identity and not by spelling, so a
    path written in another case on a file system that folds case still counts as inside."""
    try:
        wanted = os.stat(folder)
        return any(os.path.samestat(os.stat(candidate), wanted) for candidate in (path, *path.parents))
    except OSError:
        return False


def repository_top(root: str) -> str:
    """The top folder of the git repository that holds `root`, or `root` itself when git cannot say."""
    try:
        return inventory.git(root, "rev-parse", "--show-toplevel").decode("utf-8", "replace").strip() or root
    except SystemExit:
        return root


def script_problem(script: str, root: str) -> str:
    """Why a check script must not run, or "" when it may: inside the scanned repository means repository code.

    The repository is the whole git repository that holds the scan root, not only the root, since a scan of
    one package of a monorepo still scans repository code that sits beside it."""
    real = Path(script).resolve()
    if not at_or_below(real, SKILL_DIR) and (at_or_below(real, Path(root)) or at_or_below(real, Path(repository_top(root)))):
        return (f"refused: {os.path.basename(script)} is inside the scanned repository, and detect never runs "
                "repository code; keep the script in the skill or in a folder outside the repository")
    return ""


def script_report(done: object, name: str) -> Tuple[List[dict], List[str]]:
    findings = done.get("findings") if isinstance(done, dict) else None
    unchecked = done.get("unchecked") if isinstance(done, dict) else None
    good = (isinstance(findings, list) and isinstance(unchecked, list)
            and all(isinstance(item, dict) and isinstance(item.get("file"), str) and isinstance(item.get("line"), int)
                    for item in findings))
    if not good:
        raise ToolFailure(f"{name} printed a report that is not findings and unchecked", kind="rule-failed")
    return findings, [str(path) for path in unchecked]


def script_run(exe: str, root: str, checks: List[dict], scope: Optional[str], timeout: int,
               unchecked: Optional[Dict[str, List[str]]] = None, node: bool = False) -> Dict[str, List[Diagnostic]]:
    found: Dict[str, List[Diagnostic]] = {}
    for check in checks:
        problem = script_problem(check["rule_file"], root)
        if problem:
            raise ToolFailure(problem, kind="rule-failed")
        name = os.path.basename(check["rule_file"])
        target = scope or "."
        if target.startswith("-"):
            target = "./" + target  # a script reads its path after --json, and a dash would make it an option
        argv, env = ((_nodecheck.argv(exe, check["rule_file"], root, target), _nodecheck.clean_env()) if node
                     else ([exe, "-I", "-B", check["rule_file"], "--json", target], None))
        findings, missed = script_report(run_json(argv, root, timeout, (0, 1, 2), name, env=env), name)
        found[check["id"]] = [(relative_path(root, item["file"]), item["line"], check["id"]) for item in findings]
        if unchecked is not None:
            unchecked[check["id"]] = [relative_path(root, path) for path in missed]
    return found


def start_scripts(exe: str, root: str, batches: List[List[dict]], scope: Optional[str], timeout: int) -> Dict[int, Future]:
    """Start every script check in `batches` at once; the Future of each, by id(batch), gives (found, unchecked)
    or raises the ToolFailure a sequential script_run would have raised."""
    pool = ThreadPoolExecutor(max_workers=min(len(batches), os.cpu_count() or 1) or 1)

    def one(batch: List[dict]) -> Tuple[Dict[str, List[Diagnostic]], Dict[str, List[str]]]:
        missed: Dict[str, List[str]] = {}
        return script_run(exe, root, batch, scope, timeout, missed), missed

    futures = {id(batch): pool.submit(one, batch) for batch in batches}
    pool.shutdown(wait=False)
    return futures


def node_run(exe: str, root: str, checks: List[dict], scope: Optional[str], timeout: int,
             unchecked: Optional[Dict[str, List[str]]] = None) -> Dict[str, List[Diagnostic]]:
    return script_run(exe, root, checks, scope, timeout, unchecked, node=True)


RUNNERS: Dict[str, Callable] = {"ruff": ruff_run, "eslint": eslint_run, "ast-grep": ast_grep_run, "script": script_run,
                                "vulture": _deadcode.vulture_run, "knip": _deadcode.knip_run, "node": node_run}


def rank_key(check: dict) -> tuple:
    return SEVERITIES[check["severity"]], -check["hits"], check["counter_example"] is None, check["id"]


def group_reasons(causes: List[dict]) -> List[dict]:
    """The reasons a run is inconclusive, one per (kind, tool, message, count), each with the checks it touched."""
    grouped: Dict[tuple, dict] = {}
    for cause in causes:
        key = (cause["kind"], cause["tool"], cause["message"], cause.get("count"))
        reason = grouped.setdefault(key, {"kind": cause["kind"], "tool": cause["tool"], "checks": [], "message": cause["message"],
                                          **({"count": cause["count"]} if "count" in cause else {})})
        reason["checks"] += [cause["check"]] if "check" in cause else cause.get("checks", [])
    return sorted(grouped.values(), key=lambda reason: (REASON_ORDER.index(reason["kind"]), reason["tool"], reason["checks"][:1],
                                                         reason["message"]))


def detect(root: str, checks: List[dict], scope: Optional[str] = None, timeout: int = 300,
           skip_tools: Tuple[str, ...] = ()) -> dict:
    tracked = inventory.list_files(root)
    wanted = [tool for tool in TOOLS if any(c["tool"] == tool for c in checks)]
    if any(c["counter_file"] for c in checks) and "ast-grep" not in wanted:
        wanted.append("ast-grep")
    tools: Dict[str, dict] = {}
    executables: Dict[str, str] = {}
    requested = set(skip_tools)  # tools the caller asked not to run
    for tool in wanted:
        if tool in skip_tools:
            tools[tool] = {"status": "skipped", "version": "", "note": "skipped: not run at the user's request"}
            continue
        exe, version, note = locate(tool, root, tracked)
        tools[tool] = {"status": "ok" if exe else "skipped", "version": version, "note": note}
        if exe:
            executables[tool] = exe

    found: Dict[str, List[Diagnostic]] = {}
    failed: Dict[str, str] = {}
    failed_kind: Dict[str, str] = {}  # why each failed check could not run: a reason kind
    unchecked: Dict[str, List[str]] = {}
    unparsed_raw: List[Unparsed] = []
    for tool, exe in executables.items():
        group = [check for check in checks if check["tool"] == tool]
        queue = [[check] for check in group] if tool in ("ast-grep", "script", "node") else [group]
        # Script checks read the tree and nothing else, and each runs in its own process, so they run side by side;
        # their results are taken in check order, so the report is the one a sequential run makes.
        ahead = start_scripts(exe, root, queue, scope, timeout) if tool == "script" else {}
        while queue:
            batch = queue.pop(0)
            try:
                extra = ({"unchecked": unchecked} if tool in ("script", "node") else
                         {"unparsed": unparsed_raw, "tracked": tracked} if tool == "vulture" else {"unparsed": unparsed_raw})
                if id(batch) in ahead:
                    done, missed = ahead[id(batch)].result()
                    found.update(done)
                    unchecked.update(missed)
                    continue
                found.update(RUNNERS[tool](exe, root, batch, scope, timeout, **extra))
            except ToolFailure as error:
                if tool == "ruff" and len(batch) > 1 and error.code is not None:
                    # ruff exited with an error: one selector it does not know fails the whole run.
                    # Run each check alone so the rest still report. A timeout is not retried.
                    queue = [[check] for check in batch] + queue
                    continue
                failed.update({check["id"]: str(error) for check in batch})
                failed_kind.update({check["id"]: error.kind for check in batch})
        failures = [check["id"] for check in group if check["id"] in failed]
        if failures:
            tools[tool].update(status="failed" if len(failures) == len(group) else "partial", note=failed[failures[0]])

    counters: Dict[str, List[Diagnostic]] = {}
    for check in checks:
        if check["counter_file"] and "ast-grep" in executables and tools["ast-grep"]["status"] == "ok":
            try:
                counters[check["id"]] = ast_grep_scan(
                    executables["ast-grep"], root, check["counter_file"], scope, timeout, check["scope"])
            except ToolFailure as error:
                failed[check["id"]] = f"counter rule failed: {error}"
                failed_kind[check["id"]] = error.kind

    inside = {check["id"]: [d for d in found.get(check["id"], []) if in_scope(check["scope"], d[0])] for check in checks}
    good_inside = {check["id"]: [d for d in counters.get(check["id"], []) if in_scope(check["scope"], d[0])] for check in checks}
    tracked_set = set(tracked)

    def is_folder(path: str) -> bool:
        return path not in tracked_set and os.path.isdir(os.path.join(root, path))

    def missed_in_scope(scope: dict, path: str) -> bool:
        if is_folder(path):
            return any(name.startswith(path + "/") and in_scope(scope, name) for name in tracked)
        return in_scope(scope, path)

    missed_inside = {check["id"]: [p for p in unchecked.get(check["id"], []) if missed_in_scope(check["scope"], p)]
                     for check in checks}
    first_unparsed: Dict[Tuple[str, str], Unparsed] = {}
    for item in sorted(unparsed_raw, key=lambda entry: (entry[0], entry[1], entry[2] or 0, entry[3])):
        first_unparsed.setdefault((item[0], item[1]), item)  # one entry per tool and file: its first line
    paths = {d[0] for diagnostics in (*inside.values(), *good_inside.values()) for d in diagnostics}
    folders = {p for listed in missed_inside.values() for p in listed if is_folder(p)}
    paths |= {p for listed in missed_inside.values() for p in listed} - folders
    paths |= {file for _, file in first_unparsed}
    classes = inventory.classify_paths(root, sorted(paths), tracked)
    classes.update({p: inventory.classify_path(p + "/") or "source" for p in folders})
    unparsed = [{"tool": tool, "file": file, "line": line, "message": message}
                for (tool, file), (_, _, line, message) in sorted(first_unparsed.items(), key=lambda pair: (pair[0][1], pair[0][0]))
                if classes[file] in UNPARSED_CLASSES]
    unparsed_excluded = Counter(classes[file] for _, file in first_unparsed if classes[file] not in UNPARSED_CLASSES)
    ran, skipped, causes = [], [], []
    for check in checks:
        cid = check["id"]
        reason = failed.get(cid) or ("" if check["tool"] in executables else tools[check["tool"]]["note"])
        if reason:
            skipped.append({"id": cid, "tool": check["tool"], "reason": reason})
            kind = failed_kind.get(cid) or ("skipped-by-request" if check["tool"] in requested else "tool-missing")
            causes.append({"kind": kind, "tool": check["tool"], "check": cid, "message": reason})
            continue
        evidence = {"source", "test"} if check["targets_tests"] else {"source"}
        sites, excluded = set(), Counter()
        for path, line, _ in inside[cid]:
            if classes[path] in evidence:
                sites.add((path, line))
            else:
                excluded[classes[path]] += 1
        good = sorted((p, n) for p, n, _ in good_inside[cid] if classes[p] in evidence)
        ran.append({
            "id": cid, "severity": check["severity"], "tool": check["tool"],
            "diagnostics": len(found[cid]), "out_of_scope": len(found[cid]) - len(inside[cid]),
            "excluded": dict(sorted(excluded.items())), "hits": len(sites), "targets_tests": check["targets_tests"],
            "sites": [{"file": p, "line": n} for p, n in sorted(sites)[:SITE_LIMIT]],
            "counter_example": {"file": good[0][0], "line": good[0][1]} if good else None,
            **{key: check[key] for key in ("keep_when", "drop_when") if key in check},
            **({"unchecked": sum(classes[p] in evidence | {"skipped"} for p in missed_inside[cid])}
               if check["tool"] in ("script", "node") else {}),
        })
        if ran[-1].get("unchecked"):
            count = ran[-1]["unchecked"]
            causes.append({"kind": "unchecked", "tool": check["tool"], "check": cid, "count": count,
                           "message": f"{count} {'path' if count == 1 else 'paths'} the check script could not check"})
    for tool, count in sorted(Counter(entry["tool"] for entry in unparsed).items()):
        causes.append({"kind": "unparsed", "tool": tool, "count": count, "checks": [c["id"] for c in ran if c["tool"] == tool],
                       "message": f"{tool} could not read or parse {count} {'file' if count == 1 else 'files'}, "
                                  f"so no check read {'it' if count == 1 else 'them'}"})
    reasons = group_reasons(causes)
    status = "inconclusive" if reasons else "findings" if any(entry["hits"] for entry in ran) else "clean"
    return {"status": status, "reasons": reasons,
            "root": root, "scope": scope, "tools": tools, "checks": sorted(ran, key=rank_key), "skipped": skipped,
            "unparsed": unparsed, "unparsed_total": len(unparsed),
            "unparsed_by_tool": dict(sorted(Counter(entry["tool"] for entry in unparsed).items())),
            "unparsed_excluded": dict(sorted(unparsed_excluded.items()))}


def printable(text: str) -> str:
    """`text` with every character that is not printable replaced by `?`, so it cannot move a terminal or end a line."""
    return "".join(char if char.isprintable() else "?" for char in text)


def quoted(name: str) -> str:
    """A file name as one JSON string: a control character or a line separator in it is written out, never printed."""
    return "".join(char if char.isprintable() else f"\\u{ord(char):04x}" if ord(char) < 0x10000 else f"\\U{ord(char):08x}"
                   for char in json.dumps(name, ensure_ascii=False))


def unparsed_note(unparsed: List[dict]) -> List[str]:
    """One stderr line per tool that could not read or parse some files that count, naming the first few.

    Names are quoted so that a file name cannot add a line to what the caller reads; the reason a file
    could not be read (it has no line) follows its name."""
    lines = []
    for tool in TOOLS:
        entries = [entry for entry in unparsed if entry["tool"] == tool]
        if entries:
            shown = ", ".join(
                quoted(entry["file"]) + (f" ({printable(entry['message'])})" if entry["line"] is None else "")
                for entry in entries[:UNPARSED_NAMES_SHOWN])
            more = f" and {len(entries) - UNPARSED_NAMES_SHOWN} more" if len(entries) > UNPARSED_NAMES_SHOWN else ""
            noun = "file" if len(entries) == 1 else "files"
            lines.append(f"detect: {tool} could not read or parse {len(entries)} {noun}, so no check read "
                         f"{'it' if len(entries) == 1 else 'them'}: {shown}{more}")
    return lines


def main(argv: List[str]) -> int:
    parser = argparse.ArgumentParser(description="Run installed analysis tools and rank the findings (no installs, no network).")
    parser.add_argument("root", nargs="?", default=".")
    parser.add_argument("--checks", nargs="+", required=True, metavar="FILE")
    parser.add_argument("--scope", help="run the tools on this path inside the repository only")
    parser.add_argument("--skip-tool", action="append", choices=TOOLS, default=[], metavar="TOOL",
                        help="do not run this tool (ruff, eslint, ast-grep, script, vulture, knip or node); its checks are reported as skipped")
    parser.add_argument("--timeout", type=inventory.positive_int, default=300, help="seconds allowed per tool run")
    parser.add_argument("--all-unparsed", action="store_true",
                        help=f"list every file a tool could not read or parse, not the first {UNPARSED_LISTED}")
    args = parser.parse_args(argv)
    problem = inventory.scope_problem(args.root, args.scope) if args.scope else None
    if problem:
        parser.error(problem)
    try:
        result = detect(args.root, load_checks(args.checks), args.scope, args.timeout, tuple(args.skip_tool))
    except SystemExit as stop:
        if isinstance(stop.code, str):  # a checks file or repository detect cannot read: it cannot say anything, so not 1 (findings)
            print(stop.code, file=sys.stderr)
            return STATUS_EXIT["inconclusive"]
        raise
    except Exception as error:  # a crash must not exit 1, which means findings
        print(f"detect: could not finish: {type(error).__name__}: {error}", file=sys.stderr)
        return STATUS_EXIT["inconclusive"]
    for tool, info in result["tools"].items():
        if info["status"] != "ok":  # a failure note already begins with the tool's name ("ruff exited 2: ...")
            print(f"detect: {info['note'] if info['note'].startswith(tool + ' ') else tool + ' ' + info['note']}", file=sys.stderr)
    for line in unparsed_note(result["unparsed"]):
        print(line, file=sys.stderr)
    if not args.all_unparsed:
        result["unparsed"] = result["unparsed"][:UNPARSED_LISTED]
    print(json.dumps(result, indent=2))
    return STATUS_EXIT[result["status"]]


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
