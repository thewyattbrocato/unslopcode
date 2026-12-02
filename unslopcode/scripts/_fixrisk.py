"""Whether tests exercise a file, how public a site is, how risky it is, and how risky sites are packed into batches.

The whole of it is a stated heuristic. "Tested" errs toward "not tested". "Public" is narrower: public_api marks only
top-level names (a column-0 def, class or assignment, and export lines), so a site inside a method, or indented inside an
exported class, is not marked public. That only changes the ranking score, never safety: whether a fix is safe or manual is
decided elsewhere. Nothing here runs a file of the repository: test files are parsed (Python with ast, JavaScript and
TypeScript by pattern) and read, never imported or executed.

A source file is *tested* when a test file (inventory's class "test") either
  - imports it: a Python import whose dotted name is the module's name from its import root (the nearest folder with
    no __init__.py above it counts as the root), or the module's full path name read from any folder of its path, when
    exactly one module has that name; a JavaScript or TypeScript import of a relative path that resolves to the file;
  - or names it: test_<stem>.py or <stem>_test.py, <stem>.test.<ext> or <stem>.spec.<ext>, when exactly one source
    file of that language has that stem.
An import of a module that imports the file, an alias or package import in JavaScript, and a test of another language
count for nothing, so such a file is untested.

Being imported or named is not yet being run: the plan has one test command, and a test counts only when that command
would collect it (run_by): the file and its test are in the command's folder, and the test's name is one the command's
runner discovers (discovers). A helper or support module under tests/ is not collected, and a command whose runner or
pattern is not known collects nothing.
"""
from __future__ import annotations

import ast
import fnmatch
import json
import os
import posixpath
import re
import shlex
from typing import Callable, Dict, List, Optional, Set, Tuple

import inventory

JS_SUFFIXES = (".js", ".jsx", ".mjs", ".cjs", ".ts", ".tsx", ".mts", ".cts")
JS_TO_TS = {".js": (".ts", ".tsx"), ".jsx": (".tsx",), ".mjs": (".mts",), ".cjs": (".cts",)}
PY_NAMED = (re.compile(r"^test_(?P<stem>.+)\.py$"), re.compile(r"^(?P<stem>.+)_test\.py$"))
JS_NAMED = re.compile(r"^(?P<stem>.+)\.(?:test|spec)\.[cm]?[jt]sx?$")
JEST_TEST = re.compile(r"^.+\.(?:test|spec)\.[jt]sx?$")
VITEST_TEST = re.compile(r"^.+\.(?:test|spec)\.[cm]?[jt]sx?$")
JEST_ENDINGS = (".js", ".jsx", ".ts", ".tsx")
LINE_COMMENT = re.compile(r"//[^\n]*")
# The text between `import`/`export` and `from` stops at the next such keyword as well as at a quote or semicolon, so a
# scan from one keyword never reads past the next one and the whole scan stays linear in the size of the file.
JS_IMPORTS = (
    re.compile(r"\b(?:import|export)\b(?:(?!\b(?:import|export)\b)[^'\"`;])*?\bfrom\s*(['\"])(?P<spec>[^'\"\n]+)\1"),
    re.compile(r"\bimport\s*(['\"])(?P<spec>[^'\"\n]+)\1"),
    re.compile(r"\b(?:import|require)\s*\(\s*(['\"])(?P<spec>[^'\"\n]+)\1\s*\)"),
)
ALL_ASSIGN = re.compile(r"^__all__\s*(?::[^=\n]+)?(?:=|\+=)", re.M)
PY_PUBLIC_LINE = re.compile(r"^(?:(?:async\s+def|def|class)\s+[A-Za-z]\w*|[A-Za-z]\w*\s*(?::[^=\n]+)?=)")  # a name starting with a letter, so never _private
EXPORT_LINE = re.compile(r"^\s*export\b")
SITE_BASE, SITE_SIZE_STEP, SITE_SIZE_MAX, PUBLIC_POINTS, UNTESTED_POINTS = 1, 3, 10, 25, 40
UNITTEST_FILE = re.compile(r"[_a-z]\w*\.py$", re.I)
UNITTEST_FLAGS = frozenset({"-v", "--verbose", "-q", "--quiet", "-f", "--failfast", "-b", "--buffer", "-c", "--catch", "--locals"})
PYTEST_FLAGS = frozenset({"-q", "--quiet", "-v", "--verbose"})
JS_MANAGERS = ("npm", "pnpm", "yarn", "bun")
JS_RUNNER_FLAGS = frozenset({"--ci", "--coverage"})
JS_CONFIG_NAME = re.compile(r"^(?:(?:jest|vitest|vite)\.config|vitest\.(?:workspace|projects))\.[\w.]+$")
PYTEST_CONFIG_FILES = ("pytest.ini", ".pytest.ini", "pytest.toml", ".pytest.toml")
PYTEST_CONFIG_TABLES = (("pyproject.toml", re.compile(r"^\s*\[tool\.pytest\b", re.M)), ("setup.cfg", re.compile(r"^\s*\[tool:pytest\]", re.M)),
                        ("tox.ini", re.compile(r"^\s*\[pytest\]", re.M)))


def strip_block_comments(text: str) -> str:
    """`text` without its /* ... */ comments; the rest of the text after a comment that never ends is dropped (one pass)."""
    parts: List[str] = []
    position = 0
    while True:
        start = text.find("/*", position)
        if start < 0:
            parts.append(text[position:])
            return "".join(parts)
        parts.append(text[position:start])
        end = text.find("*/", start + 2)
        if end < 0:
            return "".join(parts)
        position = end + 2


class CoverageIndex:
    """Which source files tests import or name. Build it once per plan."""

    def __init__(self, root: str, tracked: List[str], classes: Dict[str, Optional[str]]):
        self.root = root
        self.tracked = set(tracked)
        self.classes = classes
        self.tests = [p for p in tracked if classes.get(p) == "test"]
        self.sources = [p for p in tracked if classes.get(p) is None]
        self.reason: Dict[str, str] = {}
        self.covering: Dict[str, List[Tuple[str, str]]] = {}
        self._python_modules()
        self._javascript_modules()

    def _read(self, path: str) -> Optional[str]:
        data = inventory.read_file(self.root, path)
        return None if data is None else data.decode("utf-8", "replace")

    def note(self, target: str, how: str, test: str) -> None:
        self.reason.setdefault(target, f"{how} by {test}")
        self.covering.setdefault(target, []).append((how, test))

    # ---- Python ----
    def package_name(self, path: str) -> str:
        """Dotted name of a Python file from its import root: the folders above it that hold an __init__.py."""
        parts = path.split("/")
        stem, folders = parts[-1][:-3], parts[:-1]
        chain: List[str] = []
        while folders and "/".join(folders) + "/__init__.py" in self.tracked:
            chain.insert(0, folders.pop())
        return ".".join(chain + ([] if stem == "__init__" else [stem]))

    def _python_modules(self) -> None:
        modules = [p for p in self.sources if p.endswith(".py")]
        by_package: Dict[str, List[str]] = {}
        by_path: Dict[str, List[str]] = {}
        for path in modules:
            by_package.setdefault(self.package_name(path), []).append(path)
            full = path[:-3].replace("/", ".")
            by_path[full[:-9] if full.endswith(".__init__") else full] = [path]
        stems: Dict[str, List[str]] = {}
        for path in modules:
            stems.setdefault(posixpath.basename(path)[:-3], []).append(path)

        def resolve(name: str) -> Optional[str]:
            exact = by_package.get(name, [])
            if len(exact) == 1:
                return exact[0]
            if exact or "." not in name:
                return None
            matches = [p for full, found in by_path.items() if full == name or full.endswith("." + name) for p in found]
            return matches[0] if len(matches) == 1 else None

        for test in self.tests:
            if not test.endswith(".py"):
                continue
            for name in self._python_imports(test):
                target = resolve(name)
                if target:
                    self.note(target, "imported", test)
            base = posixpath.basename(test)
            for pattern in PY_NAMED:
                found = pattern.match(base)
                if found and len(stems.get(found.group("stem"), [])) == 1:
                    self.note(stems[found.group("stem")][0], "named", test)

    def _python_imports(self, test: str) -> Set[str]:
        text = self._read(test)
        try:
            tree = ast.parse(text or "")
        except (SyntaxError, ValueError, RecursionError, MemoryError):
            return set()
        here = self._package_of_folder(test)
        names: Set[str] = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                names.update(alias.name for alias in node.names)
            elif isinstance(node, ast.ImportFrom):
                if node.level:
                    if here is None or node.level - 1 > len(here):
                        continue
                    base = here[:len(here) - (node.level - 1)]
                    module = ".".join(base + ([node.module] if node.module else []))
                else:
                    module = node.module or ""
                if module:
                    names.add(module)
                names.update(f"{module}.{alias.name}" if module else alias.name for alias in node.names if alias.name != "*")
        return names

    def _package_of_folder(self, path: str) -> Optional[List[str]]:
        """The dotted package a file's own folder is, as a list; None when the folder is not a package."""
        folders = path.split("/")[:-1]
        chain: List[str] = []
        while folders and "/".join(folders) + "/__init__.py" in self.tracked:
            chain.insert(0, folders.pop())
        return chain or None

    # ---- JavaScript and TypeScript ----
    def _javascript_modules(self) -> None:
        modules = [p for p in self.sources if p.endswith(JS_SUFFIXES)]
        stems: Dict[str, List[str]] = {}
        for path in modules:
            stems.setdefault(posixpath.splitext(posixpath.basename(path))[0], []).append(path)
        for test in self.tests:
            if not test.endswith(JS_SUFFIXES):
                continue
            for spec in self._javascript_specifiers(test):
                target = self._resolve_relative(posixpath.dirname(test), spec)
                if target and target in modules:
                    self.note(target, "imported", test)
            found = JS_NAMED.match(posixpath.basename(test))
            if found and len(stems.get(found.group("stem"), [])) == 1:
                self.note(stems[found.group("stem")][0], "named", test)

    def _javascript_specifiers(self, test: str) -> List[str]:
        text = self._read(test)
        if text is None:
            return []
        text = LINE_COMMENT.sub("", strip_block_comments(text))
        return [found.group("spec") for pattern in JS_IMPORTS for found in pattern.finditer(text)]

    def _resolve_relative(self, folder: str, spec: str) -> Optional[str]:
        if not (spec in (".", "..") or spec.startswith(("./", "../"))):
            return None
        base = posixpath.normpath(posixpath.join(folder, spec))
        ext = posixpath.splitext(base)[1]
        candidates = [base] + [base + suffix for suffix in JS_SUFFIXES]
        candidates += [base[:-len(ext)] + other for other in JS_TO_TS.get(ext, ())]
        candidates += [f"{base}/index{suffix}" for suffix in JS_SUFFIXES]
        return next((c for c in candidates if c in self.tracked), None)

    def tested(self, path: str) -> Tuple[bool, str]:
        reason = self.reason.get(path)
        return (True, reason) if reason else (False, "no test file imports or names this module")

    def run_by(self, path: str, command: dict) -> Tuple[bool, str]:
        """Whether the one test command would run a test that covers `path`; the reason is the test, or why none counts."""
        if below(command, path) is not None:
            for how, test in self.covering.get(path, []):
                if discovers(command, test, self.tracked):
                    return True, f"{how} by {test}"
        place = "" if command["root"] in ("", ".") else f" in {command['root']}"
        return False, (f"a test imports or names this module, but the test command ({command['command']}{place}) "
                       "would not run that test")


def pytest_configured(start: str, top: str) -> bool:
    """Whether any pytest configuration exists in `start` or a folder above it up to `top`. Only its presence is asked, never its
    settings (testpaths, python_files, addopts, ...): any of them can change which tests run, so with one, what runs is unclear."""
    folder, top = os.path.realpath(start), os.path.realpath(top)
    while True:
        if any(os.path.lexists(os.path.join(folder, name)) for name in PYTEST_CONFIG_FILES):
            return True
        for name, table in PYTEST_CONFIG_TABLES:
            data = inventory.read_file(folder, name)
            if data is None and os.path.lexists(os.path.join(folder, name)):
                return True
            if data is not None and table.search(data.decode("utf-8", "replace")):
                return True
        parent = os.path.dirname(folder)
        if folder == top or parent == folder:
            return False
        folder = parent


def js_configured(start: str, top: str) -> bool:
    """Whether any jest or vitest configuration exists in `start` or a folder above it up to `top`: a jest.config.*, vitest.config.*,
    vite.config.*, vitest.workspace.* or vitest.projects.* file, or a "jest" key in a package.json. Only presence is asked, never the
    settings (testMatch, roots, include, exclude, projects, ...): any of them can change which tests run, so with one, what runs is unclear."""
    folder, top = os.path.realpath(start), os.path.realpath(top)
    while True:
        try:
            if any(JS_CONFIG_NAME.match(name) for name in os.listdir(folder)):
                return True
        except OSError:
            return True
        manifest = os.path.join(folder, "package.json")
        if os.path.lexists(manifest):
            data = inventory.read_file(folder, "package.json")
            try:
                if data is None or "jest" in json.loads(data.decode("utf-8", "replace")):
                    return True
            except (ValueError, TypeError):
                return True
        parent = os.path.dirname(folder)
        if folder == top or parent == folder:
            return False
        folder = parent


def test_runner(root: str, folder: str, command: str, top: str) -> Optional[str]:
    """The runner of the one test command when its collection is known: "pytest" with no pytest configuration in `folder` or above it
    up to `top`, "jest" or "vitest" (see js_runner), else None."""
    if command.split()[:3] == ["python", "-m", "pytest"]:
        return None if pytest_configured(os.path.join(root, folder), top) else "pytest"
    return js_runner(root, folder, command, top)


def js_runner(root: str, folder: str, command: str, top: str) -> Optional[str]:
    """"jest" or "vitest" when the `test` script of the package.json in `folder` is that runner alone (optionally via npx, vitest
    optionally with `run`) and flags that leave the set of test files alone, and no jest or vitest configuration exists in `folder` or
    above it up to `top` (js_configured); anything else is unclear and gives None."""
    words = command.split()
    if not words or words[0] not in JS_MANAGERS or js_configured(os.path.join(root, folder), top):
        return None
    data = inventory.read_file(root, posixpath.join("" if folder in ("", ".") else folder, "package.json"))
    try:
        body = json.loads(data.decode("utf-8", "replace"))["scripts"]["test"] if data else None
    except (ValueError, KeyError, TypeError):
        return None
    try:
        words = shlex.split(body) if isinstance(body, str) else []
    except ValueError:
        return None
    if words[:1] == ["npx"]:
        words = words[1:]
    if not words or words[0] not in ("jest", "vitest"):
        return None
    rest = words[1:]
    if words[0] == "vitest" and rest[:1] == ["run"]:
        rest = rest[1:]
    return words[0] if all(word in JS_RUNNER_FLAGS for word in rest) else None


def is_not_a_test_script(command: str) -> bool:
    """Whether `command` is a JavaScript package script that does not run tests (`npm run lint`, `npm run typecheck`)."""
    words = command.split()
    return bool(words) and words[0] in JS_MANAGERS and words[1:2] == ["run"] and words[2:] != ["test"]


def below(command: dict, path: str) -> Optional[str]:
    """`path` written from the folder `command` runs in, or None when it lies outside that folder."""
    folder = str(command["root"]).strip("/")
    if folder in ("", "."):
        return path
    return path[len(folder) + 1:] if path.startswith(folder + "/") else None


def discovers(command: dict, test: str, tracked: Set[str]) -> bool:
    """Whether the runner of `command` would collect the test file `test`. A command it cannot read collects nothing.

    `tracked` is every tracked path: unittest enters a folder below its start only when the folder holds an __init__.py.

    Commands are the ones inventory writes: `python -m pytest -q`, `python -m unittest discover [-s DIR] [-p PATTERN]`
    (several joined by &&) and `npm|pnpm|yarn|bun run test` whose script names jest or vitest (command["runner"], from js_runner). Anything else, and any option not known to leave the
    set of collected files alone, is unclear and so collects nothing.
    """
    relative = below(command, test)
    try:
        words = shlex.split(str(command["command"]))
    except ValueError:
        return False
    segments: List[List[str]] = [[]]
    for word in words:
        if word == "&&":
            segments.append([])
        else:
            segments[-1].append(word)
    folder = str(command["root"]).strip("/")
    package = lambda inner: posixpath.join("" if folder == "." else folder, inner, "__init__.py") in tracked
    return relative is not None and any(collects(segment, relative, package, command.get("runner")) for segment in segments if segment)


def collects(words: List[str], relative: str, package: Callable[[str], bool], runner: Optional[str]) -> bool:
    name = posixpath.basename(relative)
    if words[:1] in (["python"], ["python3"]) and words[1:3] == ["-m", "pytest"]:
        return (runner == "pytest" and all(word in PYTEST_FLAGS for word in words[3:])
                and any(pattern.match(name) for pattern in PY_NAMED))
    if words[:1] in (["python"], ["python3"]) and words[1:4] == ["-m", "unittest", "discover"]:
        return unittest_collects(words[4:], relative, package)
    if words[:1] and words[0] in JS_MANAGERS and words[1:] == ["run", "test"]:
        if runner == "jest":
            return bool(JEST_TEST.match(name)) or ("__tests__" in relative.split("/")[:-1] and relative.endswith(JEST_ENDINGS))
        if runner == "vitest":
            return bool(VITEST_TEST.match(name))
    return False


def unittest_collects(args: List[str], relative: str, package: Callable[[str], bool]) -> bool:
    """`unittest discover` with `args` picks the file: it is under the start folder through packages only, its name fits the
    pattern and can be imported."""
    start, pattern = ".", "test*.py"
    index = 0
    while index < len(args):
        arg = args[index]
        flag, equals, value = arg.partition("=") if arg.startswith("--") else (arg[:2], "", arg[2:])
        if flag in ("-s", "--start-directory", "-p", "--pattern", "-t", "--top-level-directory"):
            if not (equals or value):
                index += 1
                if index >= len(args):
                    return False
                value = args[index]
            if flag in ("-s", "--start-directory"):
                start = posixpath.normpath(value)
            elif flag in ("-p", "--pattern"):
                pattern = value
        elif arg not in UNITTEST_FLAGS:
            return False
        index += 1
    name = posixpath.basename(relative)
    if not (start == "." or relative.startswith(start + "/")):
        return False
    inner = posixpath.dirname(relative)
    while inner not in ("", ".", start):
        if not package(inner):
            return False
        inner = posixpath.dirname(inner)
    return bool(UNITTEST_FILE.match(name)) and fnmatch.fnmatchcase(name, pattern)


# ---- how public a site is ---------------------------------------------------------------------------------------

def package_entries(root: str, tracked: Set[str], path: str) -> Set[str]:
    """Paths (without extension, relative to the repository) that the nearest package.json above `path` publishes."""
    folder = posixpath.dirname(path)
    while True:
        manifest = posixpath.join(folder, "package.json") if folder else "package.json"
        if manifest in tracked:
            break
        if not folder:
            return set()
        folder = posixpath.dirname(folder)
    data = inventory.read_file(root, manifest)
    try:
        info = json.loads(data.decode("utf-8", "replace")) if data else {}
    except ValueError:
        return set()
    values: List[str] = []

    def walk(node: object) -> None:
        if isinstance(node, str):
            values.append(node)
        elif isinstance(node, dict):
            for child in node.values():
                walk(child)
        elif isinstance(node, list):
            for child in node:
                walk(child)

    if isinstance(info, dict):
        for key in ("main", "module", "types", "typings", "bin", "exports"):
            walk(info.get(key))
    return {posixpath.splitext(posixpath.normpath(posixpath.join(folder, value)))[0] for value in values}


def is_public(root: str, tracked: Set[str], path: str, text: Optional[str], line: int) -> Tuple[bool, str]:
    """Whether the site is part of what other code imports. Unknown text counts as public."""
    if text is None:
        return True, "the file could not be read, so it is treated as public"
    lines = text.splitlines()
    site = lines[line - 1] if 0 < line <= len(lines) else ""
    name = posixpath.basename(path)
    if path.endswith(".py"):
        if name == "__init__.py":
            return True, "a package __init__.py is what importers see"
        if ALL_ASSIGN.search(text):
            return True, "the module declares __all__"
        if PY_PUBLIC_LINE.match(site):
            return True, "the site is a top-level public name"
        return False, ""
    if posixpath.splitext(name)[0] == "index":
        return True, "an index file is what importers see"
    if EXPORT_LINE.match(site):
        return True, "the site is an export"
    if posixpath.splitext(path)[0] in package_entries(root, tracked, path):
        return True, "package.json publishes this file"
    return False, ""


# ---- risk and batches --------------------------------------------------------------------------------------------

def site_risk(change_lines: int, public: bool, tested: bool) -> Tuple[int, Dict[str, int]]:
    parts = {"base": SITE_BASE, "size": SITE_SIZE_STEP * min(change_lines, SITE_SIZE_MAX),
             "public_api": PUBLIC_POINTS if public else 0, "untested": 0 if tested else UNTESTED_POINTS}
    return sum(parts.values()), parts


def pack(files: List[dict], max_sites: int, max_lines: int) -> Tuple[List[List[dict]], List[dict]]:
    """Next-fit packing of whole files, riskiest file first. Returns (batches of files, files too large for any batch).

    A file's sites are never split: the tool fixes a file as a whole. The order is by the file's riskiest site, then
    its total risk, then path, so the first batch holds the riskiest site and no later batch holds a riskier one.
    """
    ordered = sorted(files, key=lambda f: (-f["peak"], -f["total"], f["path"]))
    batches: List[List[dict]] = []
    oversize: List[dict] = []
    sites_in = lines_in = 0
    for entry in ordered:
        if entry["sites"] > max_sites or entry["lines"] > max_lines:
            oversize.append(entry)
            continue
        if not batches or sites_in + entry["sites"] > max_sites or lines_in + entry["lines"] > max_lines:
            batches.append([])
            sites_in = lines_in = 0
        batches[-1].append(entry)
        sites_in += entry["sites"]
        lines_in += entry["lines"]
    return batches, oversize
