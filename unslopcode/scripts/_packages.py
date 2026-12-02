"""Package roots and test commands, taken from manifests and workspace declarations.

A workspace declaration (npm/pnpm workspaces, uv workspace, Cargo workspace,
go.work) decides which directories are packages. Manifests that no declaration
covers are not packages when the same ecosystem has a declaration; an
ecosystem with no declaration treats each of its manifests as a package.
Commands come from manifests and config only, never from prose.
"""
from __future__ import annotations

import json
import re
import shlex
from typing import Callable, Dict, List, Optional, Set, Tuple

MANIFESTS = {"package.json": "npm", "pyproject.toml": "python", "Cargo.toml": "cargo", "go.mod": "go"}
READ_NAMES = frozenset(MANIFESTS) | {"pnpm-workspace.yaml", "go.work", "Makefile", "setup.cfg", "tox.ini"}
NPM_SCRIPTS = ("test", "typecheck", "lint")
LOCKFILES = (("pnpm-lock.yaml", "pnpm"), ("yarn.lock", "yarn"), ("bun.lockb", "bun"), ("bun.lock", "bun"))
PYTEST_FILE = re.compile(r"^(test_.*|.*_test|conftest)\.py$")
PYTEST_IMPORT = re.compile(r"^[ \t]*(?:import pytest\b|from pytest\b)", re.MULTILINE)
UNITTEST_IMPORT = re.compile(r"^[ \t]*(?:import unittest\b|from unittest\b)", re.MULTILINE)
PYTEST_COMMAND = "python -m pytest -q"
TEST_FILE_READS = 200  # most Python test files read per package to tell unittest from pytest
TOML_STRING = re.compile(r"""["']([^"']+)["']""")
Declaration = Tuple[str, str, List["re.Pattern"], List["re.Pattern"]]


def parent(path: str) -> str:
    return path.rpartition("/")[0]


def glob_regex(pattern: str) -> "re.Pattern":
    """Directory glob: `*` and `?` stay inside one segment, `**` spans segments."""
    pieces = []
    segments = pattern.split("/")
    for index, segment in enumerate(segments):
        last = index == len(segments) - 1
        if segment == "**":
            pieces.append(".+" if last else "(?:[^/]+/)*")
            continue
        body = "".join(
            "[^/]*" if char == "*" else "[^/]" if char == "?" else re.escape(char) for char in segment
        )
        pieces.append(body if last else body + "/")
    return re.compile("".join(pieces) + r"\Z")


def toml_array(text: str, table: str, key: str) -> List[str]:
    """Strings of `key = [...]` in `[table]`; handles multi-line arrays and comments."""
    body = re.search(rf"^\[{re.escape(table)}\][ \t]*$(.*?)(?=^\[|\Z)", text, re.MULTILINE | re.DOTALL)
    if body is None:
        return []
    cleaned = re.sub(r"(?m)#.*$", "", body.group(1))
    array = re.search(rf"^{re.escape(key)}\s*=\s*\[(.*?)\]", cleaned, re.MULTILINE | re.DOTALL)
    return TOML_STRING.findall(array.group(1)) if array else []


def yaml_packages(text: str) -> List[str]:
    """Entries of the top-level `packages:` list in pnpm-workspace.yaml."""
    found: List[str] = []
    inside = False
    for line in text.splitlines():
        if re.match(r"^packages\s*:", line):
            inline = TOML_STRING.findall(line)
            if inline:
                return inline
            inside = True
        elif inside:
            item = re.match(r"""^\s+-\s*["']?([^"'#]+?)["']?\s*(?:#.*)?$""", line)
            if item:
                found.append(item.group(1))
            elif line.strip() and not line.startswith((" ", "\t", "#")):
                break
    return found


def go_work_uses(text: str) -> List[str]:
    uses: List[str] = []
    block = False
    for raw in text.splitlines():
        line = raw.split("//")[0].strip()
        if block:
            if line == ")":
                block = False
            elif line:
                uses.append(line.strip('"'))
        elif re.match(r"use\s*\($", line):
            block = True
        elif line.startswith("use "):
            uses.append(line[4:].strip().strip('"'))
    return uses


def npm_workspaces(text: str) -> List[str]:
    try:
        declared = json.loads(text).get("workspaces")
    except (ValueError, AttributeError):
        return []
    if isinstance(declared, dict):
        declared = declared.get("packages")
    return [item for item in declared if isinstance(item, str)] if isinstance(declared, list) else []


def normalize(pattern: str) -> str:
    pattern = pattern.strip()
    while pattern.startswith("./"):
        pattern = pattern[2:]
    return "" if pattern == "." else pattern.strip("/")


def find_declarations(texts: Dict[str, str]) -> List[Declaration]:
    found: List[Declaration] = []
    for path in sorted(texts):
        name, text, base = path.rpartition("/")[2], texts[path], parent(path)
        if name == "package.json":
            ecosystem, include, exclude = "npm", npm_workspaces(text), []
        elif name == "pnpm-workspace.yaml":
            ecosystem, include, exclude = "npm", yaml_packages(text), []
        elif name == "pyproject.toml":
            table = "tool.uv.workspace"
            ecosystem, include, exclude = "python", toml_array(text, table, "members"), toml_array(text, table, "exclude")
        elif name == "Cargo.toml":
            ecosystem, include, exclude = "cargo", toml_array(text, "workspace", "members"), toml_array(text, "workspace", "exclude")
        elif name == "go.work":
            ecosystem, include, exclude = "go", go_work_uses(text), []
        else:
            continue
        exclude = exclude + [item[1:] for item in include if item.startswith("!")]
        include = [item for item in include if not item.startswith("!")]
        if include:
            found.append(
                (ecosystem, base, [glob_regex(normalize(i)) for i in include], [glob_regex(normalize(e)) for e in exclude])
            )
    return found


def is_member(directory: str, declaration: Declaration) -> bool:
    _, base, include, exclude = declaration
    if directory == base:
        return True
    if base and not directory.startswith(base + "/"):
        return False
    relative = directory[len(base) + 1 :] if base else directory
    return any(p.match(relative) for p in include) and not any(p.match(relative) for p in exclude)


def package_roots(manifest_dirs: Dict[str, Set[str]], declarations: List[Declaration]) -> List[dict]:
    roots = []
    for ecosystem, directories in manifest_dirs.items():
        covering = [d for d in declarations if d[0] == ecosystem]
        for directory in sorted(directories):
            if not covering or any(is_member(directory, d) for d in covering):
                roots.append({"path": directory or ".", "ecosystem": ecosystem, "declared": bool(covering)})
    return sorted(roots, key=lambda root: (root["path"], root["ecosystem"]))


def package_manager(files: Set[str], directory: str) -> str:
    for base in (directory, ""):
        for lockfile, manager in LOCKFILES:
            if (base + "/" + lockfile if base else lockfile) in files:
                return manager
    return "npm"


def join(directory: str, name: str) -> str:
    return directory + "/" + name if directory else name


def pytest_configured(directory: str, files: Set[str], texts: Dict[str, str]) -> bool:
    """Whether the package's own config says it uses pytest: pyproject.toml, pytest.ini, setup.cfg or tox.ini."""
    return (
        "[tool.pytest" in texts.get(join(directory, "pyproject.toml"), "")
        or join(directory, "pytest.ini") in files
        or "[tool:pytest" in texts.get(join(directory, "setup.cfg"), "")
        or re.search(r"^\[pytest\]", texts.get(join(directory, "tox.ini"), ""), re.MULTILINE) is not None
    )


def test_file_pattern(names: List[str]) -> str:
    """The `-p` pattern that makes unittest discover every name in `names`; "" is its default, test*.py."""
    trailing = [name for name in names if not name.rpartition("/")[2].startswith("test")]
    if not trailing:
        return ""
    return "*_test.py" if len(trailing) == len(names) else "*test*.py"


def discover_start(holder: str, directory: str, files: Set[str]) -> str:
    """The folder `unittest discover -s` must start in to reach tests kept in `holder`.

    Discover makes its start folder the top-level one, so a start that is a package breaks the tests' relative
    imports, and a folder that is not a package is not entered. The start is therefore `holder` itself when it is
    not a package, and otherwise the first folder above it that is not one.
    """
    start = holder
    while start != directory and join(start, "__init__.py") in files:
        start = parent(start)
    return start


def python_command(
    directory: str, files: Set[str], texts: Dict[str, str], test_paths: List[str],
    read_text: Callable[[str], Optional[str]], nested: Tuple[str, ...] = (),
) -> Optional[str]:
    """The command for a Python package's tests, or None when it has no sign of any.

    pytest when the config, a conftest.py or an import says so, or when a test file does not import
    unittest (plain test functions are pytest's). unittest when every test file under the package
    imports it and nothing says pytest: `python -m unittest discover`, once for each folder that holds
    tests and is not inside a package, with the `-p` pattern the file names need. Test files under a
    package nested in this one (`nested`) belong to that package.
    """
    prefix = directory + "/" if directory else ""
    names = sorted(
        path for path in test_paths
        if path.startswith(prefix) and PYTEST_FILE.match(path.rpartition("/")[2])
        and not any(path.startswith(inner + "/") for inner in nested)
    )
    if pytest_configured(directory, files, texts):
        return PYTEST_COMMAND
    if not names:
        return None
    if any(path.rpartition("/")[2] == "conftest.py" for path in names):
        return PYTEST_COMMAND
    for path in names[:TEST_FILE_READS]:
        text = read_text(path) or ""
        if PYTEST_IMPORT.search(text) or not UNITTEST_IMPORT.search(text):
            return PYTEST_COMMAND
    pattern = test_file_pattern(names)
    commands = []
    for start in sorted({discover_start(parent(path), directory, files) for path in names}):
        relative = start[len(prefix):] if start != directory else ""
        commands.append(
            "python -m unittest discover"
            + (f" -s {shlex.quote(relative)}" if relative else "")
            + (f" -p {shlex.quote(pattern)}" if pattern else "")
        )
    return " && ".join(commands)


def test_commands(
    roots: List[dict], files: Set[str], texts: Dict[str, str], test_paths: List[str],
    read_text: Callable[[str], Optional[str]],
) -> List[dict]:
    commands = []

    def add(directory: str, command: str) -> None:
        commands.append({"root": directory or ".", "command": command})

    for root in roots:
        directory = "" if root["path"] == "." else root["path"]
        ecosystem = root["ecosystem"]
        if ecosystem == "npm":
            try:
                scripts = json.loads(texts.get(join(directory, "package.json"), "{}")).get("scripts", {})
            except (ValueError, AttributeError):
                scripts = {}
            manager = package_manager(files, directory)
            for script in NPM_SCRIPTS:
                if isinstance(scripts, dict) and script in scripts:
                    add(directory, f"{manager} run {script}")
        elif ecosystem == "python":
            inside = tuple(
                other for other in sorted(r["path"] for r in roots if r["ecosystem"] == "python")
                if other != "." and other != directory and (not directory or other.startswith(directory + "/"))
            )
            command = python_command(directory, files, texts, test_paths, read_text, inside)
            if command:
                add(directory, command)
        elif ecosystem == "go":
            add(directory, "go test ./...")
        elif ecosystem == "cargo":
            add(directory, "cargo test")
    for directory in sorted({""} | {"" if r["path"] == "." else r["path"] for r in roots}):
        if re.search(r"^test\s*:", texts.get(join(directory, "Makefile"), ""), re.MULTILINE):
            add(directory, "make test")
    return commands


def analyze(
    files: List[str],
    eligible: Callable[[str], bool],
    read_text: Callable[[str], Optional[str]],
    test_paths: List[str],
) -> Tuple[List[dict], List[dict]]:
    """Return (package roots, test commands).

    `eligible` says whether a manifest may be read and counted (not sensitive,
    vendored, generated, fixture or test); `test_paths` are files that may
    prove Python tests exist, and `read_text` reads them to see which test
    framework they import.
    """
    texts: Dict[str, str] = {}
    manifest_dirs: Dict[str, Set[str]] = {}
    for path in files:
        name = path.rpartition("/")[2]
        if name not in READ_NAMES or not eligible(path):
            continue
        text = read_text(path)
        if text is None:
            continue
        texts[path] = text
        if name in MANIFESTS:
            manifest_dirs.setdefault(MANIFESTS[name], set()).add(parent(path))
    if not manifest_dirs:
        # No manifest of any ecosystem: a pytest config at the top, or any Python test file, makes the top a
        # Python package, so its tests get a command.
        configured = ("pytest.ini" in files and eligible("pytest.ini")) or pytest_configured("", set(), texts)
        tests = any(PYTEST_FILE.match(path.rpartition("/")[2]) for path in test_paths)
        if configured or tests:
            manifest_dirs["python"] = {""}
    roots = package_roots(manifest_dirs, find_declarations(texts))
    return roots, test_commands(roots, set(files), texts, test_paths, read_text)
