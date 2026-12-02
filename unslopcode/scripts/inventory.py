"""Read-only inventory of a git repository: what is in it and what must not be read.

Prints one JSON object. The only subprocesses are `git ls-files` and
`git check-attr`; there is no network. Every file read goes through
read_file(), which refuses sensitive paths and never follows symlinks.

Classes, first match wins: sensitive (never opened), vendored, generated,
fixture, test, skipped (symlink, missing or too large; not opened), source.
Only source files count as rule evidence, except test files for a check aimed at tests.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import stat
import sys
from collections import Counter
from typing import Dict, List, Optional, Set, Tuple

import _instrhealth
import _packages
import _safegit
from _config import LEDGER_DIR

MAX_BYTES = 2 * 1024 * 1024
HEADER_BYTES = 512
EXAMPLES = 5
LIST_CAP = 50

SENSITIVE_NAME = re.compile(
    r"""(?ix)^(
        \.env.* | .*\.env | \.netrc | \.npmrc | \.pypirc | \.pgpass | \.htpasswd | \.git-credentials | \.dockercfg
      | id_(rsa|dsa|ecdsa|ed25519) | credentials | kubeconfig
      | (secrets?|credentials?)\.(json|ya?ml|toml|ini|txt)
      | service[-_]?account.*\.json
      | .*\.(pem|key|p8|p12|pfx|ppk|jks|keystore|kdbx|gpg|tfstate|tfvars)
    )$"""
)
SENSITIVE_DIRS = frozenset({".ssh", ".aws", ".gnupg", ".kube", ".secrets"})
VENDORED_DIRS = frozenset(
    {"node_modules", "vendor", "vendored", "third_party", "third-party", "thirdparty",
     "bower_components", ".yarn", "pods", "site-packages", ".venv", "venv"}
)
GENERATED_DIRS = frozenset({"dist", "generated", "__generated__", ".next", "coverage"})
GENERATED_NAME = re.compile(
    r"""(?x)(
        ^(package-lock\.json|npm-shrinkwrap\.json|yarn\.lock|pnpm-lock\.yaml|bun\.lockb?|poetry\.lock
          |uv\.lock|Pipfile\.lock|Cargo\.lock|go\.sum|Gemfile\.lock|composer\.lock)$
      | \.min\.(js|css)$ | \.map$ | \.pb\.go$ | _pb2(_grpc)?\.pyi?$ | \.generated\.\w+$ | \.g\.dart$
    )"""
)
# The same names as GENERATED_NAME, as git pathspec globs, for a caller that must keep their patches out of `git log -p`.
GENERATED_NAME_GLOBS = (
    "package-lock.json", "npm-shrinkwrap.json", "yarn.lock", "pnpm-lock.yaml", "bun.lock", "bun.lockb", "poetry.lock",
    "uv.lock", "Pipfile.lock", "Cargo.lock", "go.sum", "Gemfile.lock", "composer.lock",
    "*.min.js", "*.min.css", "*.map", "*.pb.go", "*_pb2.py", "*_pb2.pyi", "*_pb2_grpc.py", "*_pb2_grpc.pyi", "*.g.dart",
)
GENERATED_HEADER = re.compile(rb"@generated|DO NOT EDIT|[Aa]uto-?generated")
FIXTURE_DIRS = frozenset(
    {"fixtures", "fixture", "__fixtures__", "testdata", "test-data", "test_data", "playground",
     "playgrounds", "__mocks__", "__snapshots__"}
)
TEST_DIRS = frozenset({"tests", "test", "__tests__", "spec", "e2e"})
TEST_NAME = re.compile(r"(^test_.*\.py$|_test\.(py|go)$|^conftest\.py$|\.(test|spec)\.\w+$)")

LANGUAGES = {
    ".py": "python", ".js": "javascript", ".jsx": "javascript", ".mjs": "javascript", ".cjs": "javascript",
    ".ts": "typescript", ".tsx": "typescript", ".mts": "typescript", ".cts": "typescript",
    ".vue": "vue", ".svelte": "svelte", ".go": "go", ".rs": "rust", ".java": "java", ".kt": "kotlin",
    ".rb": "ruby", ".php": "php", ".c": "c", ".h": "c", ".cc": "cpp", ".cpp": "cpp", ".hpp": "cpp",
    ".cs": "csharp", ".swift": "swift", ".sh": "shell", ".sql": "sql",
}

INSTRUCTION_NAMES = frozenset({"agents.md", "claude.md", "claude.local.md", "gemini.md", ".cursorrules", ".windsurfrules"})
LEDGER_RULES = f"{LEDGER_DIR}/rules.yaml".lower()
INSTRUCTION_PATHS = frozenset({".github/copilot-instructions.md", LEDGER_RULES})
FOREIGN_CLASSES = frozenset({"vendored", "generated", "fixture", "test"})
SKILL_DIRS = (".claude/skills/", ".agents/skills/")
INSTRUCTION_DIRS = (".cursor/rules/", ".claude/rules/", ".github/instructions/") + SKILL_DIRS
CI_FILES = re.compile(
    r"^(\.github/workflows/[^/]+\.ya?ml|\.gitlab-ci\.yml|\.circleci/config\.yml|azure-pipelines\.yml|Jenkinsfile)$"
)

HIDDEN_KINDS = (
    ("bidi", ((0x061C, 0x061C), (0x200E, 0x200F), (0x202A, 0x202E), (0x2066, 0x2069))),
    ("zero_width", ((0x180E, 0x180E), (0x200B, 0x200D), (0x2060, 0x2060), (0xFEFF, 0xFEFF))),
    ("invisible", ((0x034F, 0x034F), (0x115F, 0x1160), (0x2061, 0x2064), (0x3164, 0x3164), (0xFFA0, 0xFFA0))),
    ("tag", ((0xE0000, 0xE007F),)),
    ("variation_selector", ((0xE0100, 0xE01EF),)),
)
HIDDEN_RE = re.compile(
    "[" + "".join(f"\\U{lo:08x}-\\U{hi:08x}" for _, spans in HIDDEN_KINDS for lo, hi in spans) + "]"
)


def classify_path(relative: str) -> Optional[str]:
    """Class decidable from the path alone; None means the content must be looked at."""
    parts = relative.lower().split("/")
    name, directories = parts[-1], set(parts[:-1])
    if SENSITIVE_NAME.match(name) or directories & SENSITIVE_DIRS:
        return "sensitive"
    if directories & VENDORED_DIRS:
        return "vendored"
    if directories & GENERATED_DIRS or GENERATED_NAME.search(relative.rsplit("/", 1)[-1]):
        return "generated"
    if directories & FIXTURE_DIRS:
        return "fixture"
    if directories & TEST_DIRS or TEST_NAME.search(name):
        return "test"
    return None


def read_file(root: str, relative: str) -> Optional[bytes]:
    """The only place a working-tree file is opened. None when it should not be read."""
    if classify_path(relative) == "sensitive":
        raise ValueError(f"refusing to open sensitive path: {relative}")
    path = os.path.join(root, relative)
    try:
        info = os.lstat(path)
        if not stat.S_ISREG(info.st_mode) or info.st_size > MAX_BYTES:
            return None
        with open(path, "rb") as handle:
            return handle.read(MAX_BYTES)
    except OSError:
        return None


def git(root: str, *args: str, stdin: Optional[bytes] = None, timeout: float = _safegit.TIMEOUT) -> bytes:
    result = _safegit.run(root, *args, stdin=stdin, timeout=timeout)
    if result.code:
        raise SystemExit(f"git {args[0]} failed in {root}: {result.err}")
    return result.out


def list_files(root: str) -> List[str]:
    names = git(root, "ls-files", "-z").split(b"\0")
    return sorted(os.fsdecode(name) for name in names if name)


def attribute_paths(root: str, paths: List[str], tracked: Optional[List[str]] = None) -> Dict[str, Set[str]]:
    """Paths marked linguist-vendored or linguist-generated by .gitattributes.

    `tracked` is every tracked path when `paths` is only a subset of them.
    """
    found: Dict[str, Set[str]] = {"linguist-vendored": set(), "linguist-generated": set()}
    if not any(path.rsplit("/", 1)[-1] == ".gitattributes" for path in (tracked or paths)):
        return found
    stdin = b"".join(os.fsencode(path) + b"\0" for path in paths)
    fields = git(root, "check-attr", "-z", "--stdin", *found, stdin=stdin).split(b"\0")
    for path, attribute, value in zip(fields[0::3], fields[1::3], fields[2::3]):
        if value in (b"set", b"true"):
            found[attribute.decode()].add(os.fsdecode(path))
    return found


def skill_catalog_prefixes(tracked: List[str]) -> Tuple[str, ...]:
    """The `assets/catalog/` folder of every copy of this skill among `tracked`, as a path prefix.

    A copy is a folder that holds a SKILL.md and scripts/inventory.py. The catalog's fixtures must keep
    breaking their rules, so they are never the repository's own code, wherever the copy sits and whether
    or not the repository's .gitattributes says so.
    """
    present = set(tracked)
    found = []
    for path in tracked:
        if path.rpartition("/")[2] == "SKILL.md":
            folder = path[: -len("SKILL.md")]
            if folder + "scripts/inventory.py" in present:
                found.append(folder + "assets/catalog/")
    return tuple(found)


def path_classes(root: str, paths: List[str], tracked: Optional[List[str]] = None) -> Dict[str, Optional[str]]:
    """classify_path() for each path, then the skill's own catalog and the .gitattributes overrides."""
    path_class = {path: classify_path(path) for path in paths}
    catalogs = skill_catalog_prefixes(tracked or paths)
    for path in paths:
        if catalogs and path_class[path] != "sensitive" and path.startswith(catalogs):
            path_class[path] = "vendored"
    attributes = attribute_paths(root, [p for p in paths if path_class[p] != "sensitive"], tracked)
    for path in paths:
        if path_class[path] == "sensitive":
            continue
        if path in attributes["linguist-vendored"]:
            path_class[path] = "vendored"
        elif path in attributes["linguist-generated"] and path_class[path] != "vendored":
            path_class[path] = "generated"
    return path_class


def classify_paths(root: str, paths: List[str], tracked: List[str]) -> Dict[str, str]:
    """Final class of each path as collect() decides it, opening only these files.

    A path that git does not track is "untracked": it is never opened.
    """
    tracked_set = set(tracked)
    known = [path for path in paths if path in tracked_set]
    path_class = path_classes(root, known, tracked)
    result = {}
    for path in paths:
        if path not in tracked_set:
            result[path] = "untracked"
        elif path_class[path] is not None:
            result[path] = path_class[path]
        elif os.path.splitext(path)[1].lower() not in LANGUAGES:
            result[path] = "source"
        else:
            data = read_file(root, path)
            if data is None:
                result[path] = "skipped"
            else:
                result[path] = "generated" if GENERATED_HEADER.search(data[:HEADER_BYTES]) else "source"
    return result


def line_count(data: bytes) -> int:
    return data.count(b"\n") + (1 if data and not data.endswith(b"\n") else 0)


def is_instruction_file(relative: str) -> bool:
    lowered = relative.lower()
    if lowered in INSTRUCTION_PATHS or lowered.rsplit("/", 1)[-1] in INSTRUCTION_NAMES:
        return True
    return any(f"/{directory}" in f"/{lowered}" for directory in INSTRUCTION_DIRS)


def hidden_characters(text: str) -> List[dict]:
    """Bidi controls, zero-width and other invisible characters, with line and column.

    A leading byte order mark is ignored. A zero-width (non-)joiner between two
    non-ASCII characters is normal emoji and script use; next to ASCII it is not.
    """
    hits = []
    for match in HIDDEN_RE.finditer(text):
        position, codepoint = match.start(), ord(match.group())
        if codepoint == 0xFEFF and position == 0:
            continue
        if codepoint in (0x200C, 0x200D) and 0 < position < len(text) - 1:
            if ord(text[position - 1]) > 0x7F and ord(text[position + 1]) > 0x7F:
                continue
        kind = next(name for name, spans in HIDDEN_KINDS if any(lo <= codepoint <= hi for lo, hi in spans))
        hits.append({
            "line": text.count("\n", 0, position) + 1,
            "col": position - text.rfind("\n", 0, position),
            "codepoint": f"U+{codepoint:04X}",
            "kind": kind,
        })
    return hits


def is_health_file(relative: str) -> bool:
    """An instruction file whose paths and commands are the repository's own: not a skill folder, whose paths are the skill's, nor the ledger."""
    lowered = relative.lower()
    return lowered != LEDGER_RULES and not any(f"/{directory}" in f"/{lowered}" for directory in SKILL_DIRS)


def scan_instruction_files(root: str, paths: List[str], file_class: Dict[str, str]) -> Dict[str, list]:
    files, flagged = [], []
    for path in paths:
        if file_class[path] == "sensitive":
            continue
        data = read_file(root, path)
        entry = {"path": path, "scanned": data is not None}
        files.append(entry)
        hits = hidden_characters(data.decode("utf-8", "replace")) if data is not None else []
        if hits:
            flagged.append({
                "file": path,
                "count": len(hits),
                "kinds": sorted({hit["kind"] for hit in hits}),
                "first": hits[:3],
            })
    return {"files": files, "flagged": flagged}


def capped(items: list) -> dict:
    return {"total": len(items), "items": items[:LIST_CAP]}


def scope_path(root: str, scope: str) -> str:
    """`scope` as a `/` path relative to the repository root with no `.`, `..` or trailing slash; "" for the root itself."""
    base = os.path.realpath(root)
    relative = os.path.relpath(os.path.realpath(os.path.join(base, scope)), base).replace(os.sep, "/")
    return "" if relative == "." else relative


def collect(root: str, max_files: int = 4000, scope: Optional[str] = None) -> dict:
    """Inventory `root`. `scope` (a directory or one file) limits class and language counts to that path."""
    files = list_files(root)
    path_class = path_classes(root, files)

    place = scope_path(root, scope) if scope else ""
    counted = [path for path in files if not place or path == place or path.startswith(place + "/")]
    undecided = [path for path in counted if path_class[path] is None]
    full = len(undecided) <= max_files

    file_class = {path: path_class[path] or "source" for path in files}
    languages: Dict[str, Dict[str, Optional[int]]] = {}
    for path in undecided:
        language = LANGUAGES.get(os.path.splitext(path)[1].lower())
        data = read_file(root, path) if full and language else b""
        if data is None:
            file_class[path] = "skipped"
        elif language and GENERATED_HEADER.search(data[:HEADER_BYTES]):
            file_class[path] = "generated"
        elif language:
            entry = languages.setdefault(language, {"files": 0, "lines": 0})
            entry["files"] += 1
            entry["lines"] = entry["lines"] + line_count(data) if full else None

    def usable(path: str) -> bool:
        return path_class[path] is None

    def read_text(path: str) -> Optional[str]:
        data = read_file(root, path)
        return None if data is None else data.decode("utf-8", "replace")

    test_paths = [p for p in files if path_class[p] in (None, "test")]
    roots, commands = _packages.analyze(files, usable, read_text, test_paths)
    instruction_paths = [p for p in files if is_instruction_file(p)]
    instruction = scan_instruction_files(root, instruction_paths, file_class)
    own_health = [p for p in instruction_paths if file_class[p] != "sensitive" and is_health_file(p)]
    foreign = [p for p in own_health if file_class[p] in FOREIGN_CLASSES]
    health = _instrhealth.check(root, [p for p in own_health if p not in foreign], files, read_file, usable, read_text, classify_path)
    counts = Counter(file_class[path] for path in counted)
    examples = {}
    for path in counted:
        if file_class[path] != "source":
            bucket = examples.setdefault(file_class[path], [])
            if len(bucket) < EXAMPLES:
                bucket.append(path)
    return {
        "plan": "full" if full else "scope",
        "files": len(counted),
        "classes": {name: counts.get(name, 0) for name in
                    ("source", "test", "fixture", "generated", "vendored", "sensitive", "skipped")},
        "examples": dict(sorted(examples.items())),
        "languages": dict(sorted(languages.items())),
        "package_roots": capped(roots),
        "test_commands": capped(commands),
        "ci_files": capped([p for p in files if CI_FILES.match(p)]),
        "instruction_files": capped(instruction["files"]),
        "hidden_unicode": capped(instruction["flagged"]),
        "instruction_health": {**{key: health[key] for key in ("status", "reasons", "notes", "files_checked")}, "skipped_files": len(foreign),
                               "findings": capped(health["items"])},
    }


def scope_problem(root: str, scope: str) -> Optional[str]:
    """Why `scope` cannot name a place in the repository at `root`, or None when it can."""
    base = os.path.realpath(root)
    target = os.path.realpath(os.path.join(base, scope))
    if target != base and not target.startswith(base + os.sep):
        return "--scope must be a path inside the repository"
    if not os.path.exists(target):
        return f"--scope {scope} does not exist in the repository; check the spelling"
    return None


def positive_int(value: str) -> int:
    """An argparse type: a whole number of at least 1."""
    try:
        number = int(value)
    except ValueError:
        number = 0
    if number < 1:
        raise argparse.ArgumentTypeError(f"{value!r} is not a positive whole number")
    return number


def main(argv: List[str]) -> int:
    parser = argparse.ArgumentParser(description="Inventory a git repository (read-only, no network).")
    parser.add_argument("root", nargs="?", default=".")
    parser.add_argument("--max-files", type=positive_int, default=4000,
                        help="above this many unclassified files, skip reading them and report plan=scope")
    parser.add_argument("--scope", help="count only files under this directory, or this one file; `.` is the whole repository; manifests and instruction files stay repo-wide")
    args = parser.parse_args(argv)
    problem = scope_problem(args.root, args.scope) if args.scope else None
    if problem:
        parser.error(problem)
    print(json.dumps(collect(args.root, args.max_files, args.scope), indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
