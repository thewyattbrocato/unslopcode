"""Repository checks run by `make check`.

Name literal: the product name may appear only in the NAME constant, in the
places listed in rename.TARGETS, in the public pages listed in rename.PUBLIC_FILES
(the landing page, the brand pages and images, anywhere in them) and as the skill
directory name. The name of a sibling project that starts with a
guarded name (RELATED_PROJECTS: `<name>-eval`, the evaluation project, and
`<name>-skill`, this repository) is not a use of that name.
File size: no code file may exceed LINE_LIMIT lines.
No network: no Python file under the skill's scripts/ or the repository's scripts/ may import a network module.
SKILL.md budget: at most SKILL_MAX_LINES lines and SKILL_MAX_TOKENS tokens, where
the token count is the estimate ceil(characters / 4).
Skill references: every file in the skill's references/ folder is named in SKILL.md.
Catalog completeness: every entry under assets/catalog/ has at least one source, each with
a ref, a kind from the short list in _evidence.py and a verified_on (a real day, or the word
unverified). An entry also has one source with a URL, an
evidence grade, a check (detection.method and detection.ref) and a fixture
directory holding both a match and a nomatch fixture. An entry whose method is
script also names a check script that exists and stands alone: it imports only
the standard library, no network module and no sibling file, so a project can
copy it and run it without the skill. An entry with a deterministic detector (any
method but llm-review) also carries `keep_when`, a list of short plain statements,
at least one, that say when a finding is kept. It may carry `drop_when` too, the same
kind of list for when a finding is dropped; a rule whose findings are never dropped
has none. A site that meets any `keep_when` statement stays, and no statement
appears in both lists.
No book text: committed prose and data under the skill directory, docs/ and the
root *.md files may not carry a quoted span longer than QUOTE_MAX_WORDS words (a
block quote counts the same), a page locator (a page abbreviation or the word
"page" followed by a number) or a book export file. Title-level and chapter-level
citations pass, which is a limit of the guard and not a citation policy.
Directories named in PRIVATE_DIRS are the owner's private store and are never
read. Only double quotes (straight or curly) and block quotes are measured;
single quotes are apostrophes.
Prose hygiene: SKILL.md and references/*.md may not use a phrase from
FILLER_PHRASES or start a sentence with an entry of PADDED_OPENERS. Fenced code
blocks and inline code are not checked.
Open-source files: LICENSE must be the Apache License 2.0 text (standard header and
appendix) without the word placeholder; VISION.md and CONTRIBUTING.md must exist and not be empty.
Spot checks: every Python catalog entry whose tier is enforced must be listed in
docs/results/spotcheck.json. Without one it is instructed.
Adoption: a repository that runs the skill on itself holds the ledger directory
(`.<name>/` at the top level) and, in AGENTS.md or CLAUDE.md at the top level, one
managed block between the current markers. Those two places are the user's own
output, so the name literal check skips them; the name anywhere else still fails.
"""
from __future__ import annotations

import argparse
import ast
import hashlib
import json
import os
import re
import subprocess
import sys
from pathlib import Path

import _config
import _evidence
import _grades
import _nodecheck
import miniyaml
from rename import TARGETS, is_public

LINE_LIMIT = 1000
NAME_LINE = re.compile(r'^(NAME = ")([^"]+)(")$', re.MULTILINE)
RELATED_PROJECTS = ("eval", "skill")
NETWORK_MODULES = frozenset(
    {
        "socket", "ssl", "urllib", "urllib2", "urllib3", "http", "httplib", "ftplib",
        "smtplib", "smtpd", "poplib", "imaplib", "nntplib", "telnetlib", "xmlrpc",
        "socketserver", "requests", "httpx", "aiohttp", "websocket", "websockets",
        "paramiko", "pycurl",
    }
)
CODE_SUFFIXES = frozenset(
    {".py", ".sh", ".bash", ".js", ".mjs", ".cjs", ".ts", ".tsx", ".jsx", ".go", ".rs", ".java", ".rb"}
)
CODE_NAMES = frozenset({"Makefile"})
GENERATED_MARKERS = ("@generated", "DO NOT EDIT", "Code generated")
# .claude holds a coding assistant's local settings, which carry machine paths. It is skipped unless git tracks a
# file in it (a tracked one is committed content and is scanned like any other).
CLAUDE_DIR = ".claude"
NEVER_SCAN = frozenset({".git", "__pycache__", ".claude"})
NOT_OURS = NEVER_SCAN | {"node_modules", "vendor", "vendored", "dist", "build", ".venv"}

# What a project-written check script may import, the same on every Python version: a short list of
# standard modules that read and parse text. It is a lint for standalone, standard-library-only scripts, not a
# sandbox: os is on it, so passing here does not guarantee that a script starts no process.
CHECK_STDLIB = frozenset(
    {"__future__", "argparse", "ast", "builtins", "collections", "csv", "dataclasses", "difflib", "enum", "fnmatch",
     "functools", "glob", "hashlib", "io", "itertools", "json", "keyword", "math", "os", "pathlib", "re", "shlex",
     "stat", "string", "sys", "textwrap", "tokenize", "typing", "warnings"}
)

# Calls that load a module by name or run code held in a string. A call through an attribute is caught by its
# name (builtins.__import__(...)), except compile, which is also re.compile.
DYNAMIC_NAMES = frozenset({"__import__", "exec", "eval", "compile"})
DYNAMIC_ATTRIBUTES = frozenset({"__import__", "import_module", "exec", "eval"})

# What a project-written Node check may import: Node's built-in modules that read and parse text. Every one is written with the
# node: prefix. A lint for standalone checks, not a sandbox (detect runs the script under node --permission, which is the
# enforcement): the list leaves out every module that opens a socket, starts a program or a thread, or runs text as code.
NODE_CHECK_MODULES = frozenset(
    {"node:buffer", "node:fs", "node:os", "node:path", "node:process", "node:string_decoder", "node:url", "node:util"}
)
NODE_IMPORT = re.compile(r"""^[ \t]*import\b(?:[^;"'`\n]*?\bfrom)?[ \t]*["']([^"']+)["']""", re.M)
NODE_DYNAMIC = re.compile(
    r"\b(?:import|require|eval|fetch|Function)\s*\(|\bnew\s+Function\b|\bprocess\s*\.\s*(?:binding|dlopen)\b"
    r"|\b(?:WebSocket|XMLHttpRequest|EventSource)\b"
)

SKILL_MAX_LINES = 150
SKILL_MAX_TOKENS = 2000
EVIDENCE_GRADES = frozenset(_grades.CATALOG_GRADES)  # RC is for a rule from a repository's own practice, never a catalog entry
SOURCE_URL = re.compile(r"^https?://\S+$")

QUOTE_MAX_WORDS = 12
PRIVATE_DIRS = frozenset({"notes", "books"})
PROSE_SUFFIXES = frozenset({".md", ".txt", ".rst"})
DATA_SUFFIXES = frozenset({".yaml", ".yml", ".json"})
BOOK_SUFFIXES = frozenset({".epub", ".mobi", ".azw", ".azw3", ".kfx", ".djvu", ".fb2", ".pdf", ".cbz", ".cbr"})
QUOTED_SPAN = re.compile(r'"([^"]+)"|\u201c([^\u201d]+)\u201d')
PAGE_NUMBERS = r"\d+(?:\s*[-\u2013\u2014]\s*\d+)?"
PAGE_LOCATOR = re.compile(
    rf"(?<![\w.])(?:pp?|pgs?)\.\s*{PAGE_NUMBERS}|(?<![\w.])pages?\s+{PAGE_NUMBERS}", re.IGNORECASE
)

# Phrases that add length and no information. Matched case-insensitively on word boundaries.
FILLER_PHRASES = (
    "it is important to note", "it's important to note", "it is worth noting", "it's worth noting",
    "it should be noted", "please note that", "needless to say", "in order to", "at the end of the day",
    "feel free to", "a wide range of", "delve", "leverage", "seamless", "game-changer",
)
# Sentence starters that announce an answer instead of giving it. Matched case-insensitively at the
# start of a line (after a list or heading marker) and after sentence-ending punctuation.
PADDED_OPENERS = (
    "certainly", "sure", "of course", "absolutely", "great question", "i'd be happy to", "i will now",
    "let's", "let us", "in this section", "in this document", "this document", "welcome to",
    "first and foremost", "it goes without saying", "in conclusion", "in summary", "to summarize",
)


def _tracks_files(directory: Path) -> bool:
    """True when git tracks at least one file under `directory`. False when it tracks none, is not in a repository or cannot run."""
    env = {name: value for name, value in os.environ.items() if not name.startswith("GIT_")}
    try:
        done = subprocess.run(["git", "-C", str(directory), "ls-files", "--", "."], capture_output=True, env=env, timeout=60)
    except (OSError, subprocess.SubprocessError):
        return False
    return done.returncode == 0 and bool(done.stdout.strip())


def iter_files(root: Path, skip_dirs: frozenset):
    """Every file under root, in order, except in a skipped directory or named as one (a worktree's `.git` file).

    A directory named `.claude` is skipped only while git tracks nothing in it."""
    for base, dirs, files in os.walk(root):
        dirs[:] = sorted(d for d in dirs if d not in skip_dirs or (d == CLAUDE_DIR and _tracks_files(Path(base) / d)))
        for name in sorted(files):
            if name not in skip_dirs:
                yield Path(base) / name


def find_skill_dir(root: Path) -> Path:
    found = sorted(path.parent for path in root.glob("*/SKILL.md"))
    if len(found) != 1:
        raise SystemExit(f"expected exactly one <skill>/SKILL.md under {root}, found {len(found)}")
    return found[0]


def _find_literal(root: Path, name: str, allowed: dict, directories: tuple, outside: str, in_path: str) -> list:
    """Errors for each use of `name` (any case) outside the spans `allowed` gives per file.

    `directories` are the top-level directories that may carry the name in their own name.
    """
    needle = re.compile(re.escape(name), re.IGNORECASE)
    related = re.compile(re.escape(name) + "-(?:" + "|".join(RELATED_PROJECTS) + r")(?![\w-])", re.IGNORECASE)
    errors = []
    for path in iter_files(root, NEVER_SCAN):
        relative = path.relative_to(root)
        for index, part in enumerate(relative.parts):
            if needle.search(part) and not (index == 0 and part in directories):
                errors.append(f"{relative}: path contains {in_path}")
        try:
            text = path.read_text(encoding="utf-8")
        except UnicodeDecodeError:
            continue
        spans = allowed(path, text) if callable(allowed) else allowed.get(path, [])
        text = related.sub(lambda found: "\0" * len(found.group()), text)
        for match in needle.finditer(text):
            if not any(start <= match.start() and match.end() <= end for start, end in spans):
                line = text.count("\n", 0, match.start()) + 1
                errors.append(f"{relative}:{line}: {outside}")
    return errors


def _managed_block(text: str, begin: str, end: str) -> list:
    """The span of the first managed block (begin marker through end marker), or none when it is not closed."""
    start = text.find(begin)
    stop = text.find(end, start + len(begin)) if start >= 0 else -1
    return [(start, stop + len(end))] if stop >= 0 else []


def check_name_literal(root: Path) -> list:
    skill = find_skill_dir(root)
    config = skill / "scripts" / "_config.py"
    config_text = config.read_text(encoding="utf-8")
    declared = NAME_LINE.search(config_text)
    if declared is None:
        return [f"{config.relative_to(root)}: no NAME constant found"]
    name = declared.group(2)
    allowed = {config: [declared.span(2)]}
    for relative, pattern in TARGETS:
        path = skill / relative
        match = pattern.search(path.read_text(encoding="utf-8"))
        allowed.setdefault(path, []).extend([match.span(2)] if match else [])
    errors = []
    if skill.name != name:
        errors.append(f"{skill.name}: directory does not match NAME; run rename.py")
    ledger_dir = _config.LEDGER_DIR.replace(_config.NAME, name)
    begin, end = (marker.replace(_config.NAME, name) for marker in (_config.BLOCK_BEGIN, _config.BLOCK_END))

    def current(path, text):
        parts = path.relative_to(root).parts
        if parts[0] == ledger_dir:
            return [(0, len(text))]  # the user's ledger and checks: their data, not ours
        if parts in (("AGENTS.md",), ("CLAUDE.md",)):
            return allowed.get(path, []) + _managed_block(text, begin, end)
        if is_public(Path(*parts)):
            return [(0, len(text))]  # the landing page and the brand pages say the name on purpose
        return allowed.get(path, [])

    errors += _find_literal(
        root, name, current, (skill.name, ledger_dir),
        "product name outside the constant and rename table", "the product name",
    )
    return errors


def _is_measured(path: Path) -> bool:
    if path.suffix not in CODE_SUFFIXES and path.name not in CODE_NAMES:
        return False
    if ".min." in path.name:
        return False
    with path.open(encoding="utf-8", errors="replace") as handle:
        head = [handle.readline() for _ in range(5)]
    return not any(marker in line for line in head for marker in GENERATED_MARKERS)


def check_line_limit(root: Path) -> list:
    errors = []
    for path in iter_files(root, NOT_OURS):
        if _is_measured(path):
            count = len(path.read_text(encoding="utf-8", errors="replace").splitlines())
            if count > LINE_LIMIT:
                errors.append(f"{path.relative_to(root)}: {count} lines, limit is {LINE_LIMIT}")
    return errors


def is_dynamic(node: ast.AST) -> bool:
    """A call that loads a module by name or runs code held in a string, or an import of such a function by
    name (`from builtins import exec as run`). A lint of the obvious forms: code can still hide it."""
    if isinstance(node, ast.ImportFrom):
        return node.level == 0 and node.module == "builtins" and any(alias.name in DYNAMIC_NAMES for alias in node.names)
    if not isinstance(node, ast.Call):
        return False
    func = node.func
    return (isinstance(func, ast.Name) and func.id in DYNAMIC_NAMES) or (
        isinstance(func, ast.Attribute) and func.attr in DYNAMIC_ATTRIBUTES)


def check_no_network(root: Path) -> list:
    errors = []
    for scripts in (find_skill_dir(root) / "scripts", root / "scripts"):
        errors += _no_network_in(root, scripts)
    return errors


def _no_network_in(root: Path, scripts: Path) -> list:
    errors = []
    for path in iter_files(scripts, NEVER_SCAN):
        if path.suffix != ".py":
            continue
        relative = path.relative_to(root)
        try:
            tree = ast.parse(path.read_text(encoding="utf-8"))
        except SyntaxError as error:
            errors.append(f"{relative}:{error.lineno}: cannot parse")
            continue
        for node in ast.walk(tree):
            modules = []
            if isinstance(node, ast.Import):
                modules = [alias.name for alias in node.names]
            elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
                modules = [node.module]
            for module in modules:
                if module.split(".")[0] in NETWORK_MODULES:
                    errors.append(f"{relative}:{node.lineno}: imports network module {module}")
            if is_dynamic(node):
                errors.append(f"{relative}:{node.lineno}: dynamic import hides the module")
    return errors


def approx_tokens(text: str) -> int:
    return -(-len(text) // 4)


def check_skill_budget(root: Path) -> list:
    path = find_skill_dir(root) / "SKILL.md"
    text = path.read_text(encoding="utf-8")
    relative = path.relative_to(root)
    errors = []
    lines = len(text.splitlines())
    if lines > SKILL_MAX_LINES:
        errors.append(f"{relative}: {lines} lines, budget is {SKILL_MAX_LINES}")
    tokens = approx_tokens(text)
    if tokens > SKILL_MAX_TOKENS:
        errors.append(f"{relative}: about {tokens} tokens, budget is {SKILL_MAX_TOKENS}")
    return errors


def check_skill_references(root: Path) -> list:
    """Every file in the skill's references/ folder is named in SKILL.md, so the agent is told it exists."""
    skill = find_skill_dir(root)
    text = (skill / "SKILL.md").read_text(encoding="utf-8")
    folder = skill / "references"
    if not folder.is_dir():
        return []
    return [f"{skill.name}/SKILL.md: does not name references/{path.name}"
            for path in sorted(folder.iterdir()) if path.is_file() and f"references/{path.name}" not in text]


def _entries_of(path: Path) -> list:
    data = miniyaml.loads(path.read_text(encoding="utf-8"))
    if isinstance(data, dict) and isinstance(data.get("entries"), list):
        data = data["entries"]
    if not isinstance(data, list) or not data:
        raise ValueError("expected a non-empty sequence of entries")
    return data


def _has_fixture(folder: Path, stem: str) -> bool:
    """True when folder holds `<stem>.*` as a non-empty file or `<stem>/` as a directory with a non-empty file."""
    for child in folder.iterdir():
        if child.is_file() and child.name.startswith(stem + ".") and child.stat().st_size > 0:
            return True
        if child.is_dir() and child.name == stem and any(f.is_file() and f.stat().st_size > 0 for f in child.rglob("*")):
            return True
    return False


def _node_script_gaps(path: Path) -> list:
    """Why a Node check cannot stand alone: it imports more than the built-in modules on NODE_CHECK_MODULES, a sibling file,
    or loads a module by name, runs text as code or names a network API. A lint of the obvious forms, not a sandbox."""
    try:
        text = path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as error:
        return [f"check script cannot be read: {error}"]
    code = re.sub(r"/\*.*?\*/", "", text, flags=re.S)
    code = "\n".join(line for line in code.splitlines() if not line.lstrip().startswith("//"))
    gaps = []
    for module in NODE_IMPORT.findall(code):
        if module.startswith((".", "/")):
            gaps.append("check script imports a sibling module; it must stand alone")
        elif module not in NODE_CHECK_MODULES:
            gaps.append(f"check script imports {module}, which is not on the list of built-in Node modules a check script may "
                        "import, written with the node: prefix (the list keeps a script standalone; it is a lint, not a sandbox)")
    if NODE_DYNAMIC.search(code):
        gaps.append("check script uses a dynamic import, require, eval, Function or a network API")
    return sorted(set(gaps))


def _script_gaps(path: Path) -> list:
    """Why a check script cannot stand alone: not parseable, or it imports more than the standard library."""
    if path.suffix == _nodecheck.SUFFIX:
        return _node_script_gaps(path)
    try:
        tree = ast.parse(path.read_text(encoding="utf-8"))
    except (OSError, SyntaxError, UnicodeDecodeError) as error:
        return [f"check script cannot be parsed: {error}"]
    gaps = []
    for node in ast.walk(tree):
        modules = [alias.name for alias in node.names] if isinstance(node, ast.Import) else []
        if isinstance(node, ast.ImportFrom):
            modules = [node.module or ""] if node.level == 0 else [""]
        for module in modules:
            top = module.split(".")[0]
            if not top:
                gaps.append("check script imports a sibling module; it must stand alone")
            elif top not in CHECK_STDLIB:
                gaps.append(f"check script imports {top}, which is not on the list of standard modules a check "
                            "script may import (the list keeps a script standalone and standard-library-only; it is a lint, not a sandbox)")
        if is_dynamic(node):
            gaps.append("check script uses a dynamic import or runs code from text")
    return sorted(set(gaps))


CRITERIA_KEYS = {"keep_when": "kept", "drop_when": "dropped"}
CRITERION_MAX_CHARS = 200


def _criteria_gaps(entry: dict) -> list:
    """What keeps keep_when (required) and drop_when (optional, but a plain list when present) from being plain lists."""
    gaps = []
    for key in CRITERIA_KEYS:
        if key == "drop_when" and key not in entry:
            continue
        statements = entry.get(key)
        if not isinstance(statements, list) or not statements:
            gaps.append(f"{key} is missing or empty: a rule with a deterministic detector lists, in plain statements, "
                        f"when a finding is {CRITERIA_KEYS[key]}")
        elif not all(isinstance(text, str) and text.strip() and "\n" not in text and len(text) <= CRITERION_MAX_CHARS
                     for text in statements):
            gaps.append(f"{key} must hold one-line statements of {CRITERION_MAX_CHARS} characters at most, none blank")
        elif len(set(statements)) != len(statements):
            gaps.append(f"{key} repeats a statement")
    keep, drop = entry.get("keep_when"), entry.get("drop_when")
    if isinstance(keep, list) and isinstance(drop, list) and set(map(str, keep)) & set(map(str, drop)):
        gaps.append("keep_when and drop_when share a statement, so they do not say apart what is kept and what is dropped")
    return gaps


def _entry_gaps(entry: object, catalog_dir: Path) -> list:
    if not isinstance(entry, dict):
        return ["entry is not a mapping"]
    gaps = []
    sources = entry.get("sources")
    if not isinstance(sources, list) or not any(
        isinstance(s, dict) and isinstance(s.get("url"), str) and SOURCE_URL.match(s["url"]) for s in sources
    ):
        gaps.append("no source with an http(s) url")
    gaps += _evidence.catalog_source_problems(entry)
    if entry.get("evidence_grade") not in EVIDENCE_GRADES:
        gaps.append(f"evidence_grade is not one of {sorted(EVIDENCE_GRADES)}")
    detection = entry.get("detection")
    if not isinstance(detection, dict):
        return gaps + ["no detection block (check, fixtures)"]
    method, ref = detection.get("method"), detection.get("ref")
    if not isinstance(method, str) or not method or not isinstance(ref, str) or not ref.strip():
        gaps.append("no check: detection.method and detection.ref are both required")
    elif method == "ast-grep" and not (catalog_dir / ref).is_file():
        gaps.append(f"check rule file {ref} does not exist")
    elif method == "script":
        gaps += _script_gaps(catalog_dir / ref) if (catalog_dir / ref).is_file() else [f"check script {ref} does not exist"]
    if method != "llm-review":
        gaps += _criteria_gaps(entry)
    tests = detection.get("tests")
    folder = catalog_dir / tests if isinstance(tests, str) and tests else None
    if folder is None or not folder.is_dir():
        gaps.append("detection.tests does not name a fixture directory")
    else:
        for stem, label in (("match", "must-match"), ("nomatch", "must-not-match")):
            if not _has_fixture(folder, stem):
                gaps.append(f"{tests}: no non-empty {label} fixture ({stem}.* or {stem}/)")
    return gaps


def check_catalog_completeness(root: Path) -> list:
    catalog_dir = find_skill_dir(root) / "assets" / "catalog"
    files = sorted(catalog_dir.glob("*.yaml"))
    if not files:
        return [f"{catalog_dir.relative_to(root)}: no catalog files"]
    errors, seen = [], set()
    for path in files:
        relative = path.relative_to(root)
        try:
            entries = _entries_of(path)
        except (OSError, ValueError, miniyaml.YamlError) as error:
            errors.append(f"{relative}: {error}")
            continue
        for number, entry in enumerate(entries, 1):
            label = entry.get("id") if isinstance(entry, dict) and isinstance(entry.get("id"), str) else f"item {number}"
            if label in seen:
                errors.append(f"{relative}: {label}: id appears twice across catalogs")
            seen.add(label)
            errors += [f"{relative}: {label}: {gap}" for gap in _entry_gaps(entry, catalog_dir)]
    return errors


def _scan_files(root: Path):
    """Yield (path, kind) for committed prose and data: skill directory, docs/ and root-level *.md."""
    skill = find_skill_dir(root)
    seen = set()
    sources = [skill, root / "docs"]
    for base in sources:
        if not base.is_dir():
            continue
        for path in iter_files(base, NEVER_SCAN | PRIVATE_DIRS):
            seen.add(path)
            if path.suffix in PROSE_SUFFIXES:
                yield path, "prose"
            elif path.suffix in DATA_SUFFIXES:
                yield path, "data"
    for path in sorted(root.glob("*.md")):
        if path not in seen:
            yield path, "prose"


def _read(path: Path):
    try:
        return path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return None


def long_quotes(text: str, limit: int = QUOTE_MAX_WORDS) -> list:
    """Return (1-based line, word count, kind, snippet) for each quoted span or block quote over the limit."""
    found = []
    for paragraph in re.finditer(r"(?:[^\n]+(?:\n|$))+", text):
        block, first = paragraph.group(), text.count("\n", 0, paragraph.start()) + 1
        for match in QUOTED_SPAN.finditer(block):
            span = match.group(1) or match.group(2)
            words = len(span.split())
            if words > limit:
                line = first + block.count("\n", 0, match.start())
                found.append((line, words, "quoted span", span.strip()[:50]))
        quoted = [(n, l.lstrip()[1:].strip()) for n, l in enumerate(block.splitlines()) if l.lstrip().startswith(">")]
        words = sum(len(line.split()) for _, line in quoted)
        if words > limit:
            found.append((first + quoted[0][0], words, "block quote", quoted[0][1][:50]))
    return found


def _strings(value: object, path: str = ""):
    if isinstance(value, str):
        yield path, value
    elif isinstance(value, dict):
        for key, item in value.items():
            yield from _strings(item, f"{path}.{key}" if path else str(key))
    elif isinstance(value, list):
        for index, item in enumerate(value):
            yield from _strings(item, f"{path}[{index}]")


def _parse_data(path: Path, text: str):
    try:
        return json.loads(text) if path.suffix == ".json" else miniyaml.loads(text)
    except (ValueError, miniyaml.YamlError):
        return None


def check_no_book_text(root: Path) -> list:
    errors = []
    for path in iter_files(root, NEVER_SCAN):
        if path.suffix.lower() in BOOK_SUFFIXES:
            errors.append(f"{path.relative_to(root)}: looks like a book export; keep books out of the repository")
    for path, kind in _scan_files(root):
        text = _read(path)
        if text is None:
            continue
        relative = path.relative_to(root)
        for number, line in enumerate(text.splitlines(), 1):
            for match in PAGE_LOCATOR.finditer(line):
                errors.append(f"{relative}:{number}: page locator {match.group().strip()!r}; drop the page number")
        parsed = _parse_data(path, text) if kind == "data" else None
        if parsed is None:
            units = [("", text)]
        else:
            units = [(f" ({key})", value) for key, value in _strings(parsed)]
        for suffix, unit in units:
            for line, words, what, snippet in long_quotes(unit):
                if suffix:
                    at = text.find(snippet[:30])
                    line = text.count("\n", 0, at) + 1 if at >= 0 else 0
                where = f"{relative}:{line}" if line else str(relative)
                errors.append(f"{where}:{suffix} {what} of {words} words (limit {QUOTE_MAX_WORDS}): {snippet!r}...; paraphrase it")
    return errors


def _prose_lines(text: str) -> list:
    """Return (1-based line, text) outside fenced code blocks, with inline code blanked."""
    lines, fenced = [], False
    for number, line in enumerate(text.splitlines(), 1):
        if line.lstrip().startswith(("```", "~~~")):
            fenced = not fenced
        elif not fenced:
            lines.append((number, re.sub(r"`[^`\n]*`", lambda m: "_" * len(m.group()), line)))
    return lines


def _compile_words(words: tuple) -> "re.Pattern":
    return re.compile(r"(?<![\w'])(?:" + "|".join(re.escape(w) for w in words) + r")(?![\w'])", re.IGNORECASE)


FILLER_RE = _compile_words(FILLER_PHRASES)
OPENER_RE = _compile_words(PADDED_OPENERS)
LINE_MARKER = re.compile(r"^\s*(?:#+\s+|[-*+]\s+|\d+[.)]\s+|>\s*|\|\s*)*")
SENTENCE_BREAK = re.compile(r"[.!?]\s+")


def check_prose_hygiene(root: Path) -> list:
    skill = find_skill_dir(root)
    files = [skill / "SKILL.md"] + sorted((skill / "references").rglob("*.md"))
    errors = []
    for path in files:
        text = _read(path)
        if text is None:
            continue
        relative = path.relative_to(root)
        for number, line in _prose_lines(text):
            for match in FILLER_RE.finditer(line):
                errors.append(f"{relative}:{number}: filler phrase {match.group().lower()!r}; cut it")
            starts = [LINE_MARKER.match(line).end()] + [m.end() for m in SENTENCE_BREAK.finditer(line)]
            for start in starts:
                opener = OPENER_RE.match(line, start)
                if opener:
                    errors.append(f"{relative}:{number}: padded opener {opener.group()!r}; start with the content")
    return errors


# sha256 of the official text at https://www.apache.org/licenses/LICENSE-2.0.txt,
# fetched 2026-11-08. Line endings are normalised to LF before hashing.
LICENSE_SHA256 = "cfc7749b96f63bd31c3c42b5c471bf756814053e847c10f3eb003417bc523d30"
LICENSE_HEADER = re.compile(r"\A\s*Apache License\s+Version 2\.0, January 2004")
LICENSE_APPENDIX = "APPENDIX: How to apply the Apache License to your work."
REQUIRED_DOCS = ("VISION.md", "CONTRIBUTING.md")


def check_open_source_files(root: Path) -> list:
    errors = []
    text = _read(root / "LICENSE")
    if text is None:
        errors.append("LICENSE: missing or unreadable")
    else:
        if not LICENSE_HEADER.match(text):
            errors.append("LICENSE: does not begin with the Apache License, Version 2.0, January 2004 header")
        if LICENSE_APPENDIX not in text:
            errors.append("LICENSE: Apache-2.0 appendix is missing")
        if re.search("placeholder", text, re.IGNORECASE):
            errors.append("LICENSE: still contains the word placeholder")
        if hashlib.sha256(text.replace("\r\n", "\n").encode("utf-8")).hexdigest() != LICENSE_SHA256:
            errors.append("LICENSE: not byte-identical to the Apache License 2.0 text (sha256 mismatch)")
    for name in REQUIRED_DOCS:
        path = root / name
        if not path.is_file():
            errors.append(f"{name}: missing")
        elif path.stat().st_size == 0:
            errors.append(f"{name}: empty")
    return errors


SPOTCHECK_DOC = Path("docs") / "results" / "spotcheck.json"  # {"spot_checked": [rule ids]}


def check_enforced_spot_checks(root: Path) -> list:
    """An enforced Python entry needs a row in the spot-check results table; prose that names it does not count."""
    path = find_skill_dir(root) / "assets" / "catalog" / "python.yaml"
    try:
        enforced = [e["id"] for e in _entries_of(path) if isinstance(e, dict) and e.get("tier") == "enforced"]
    except (OSError, ValueError, miniyaml.YamlError):
        return []  # check_catalog_completeness reports an unreadable catalog
    if not enforced:
        return []
    doc = _read(root / SPOTCHECK_DOC)
    try:
        checked = set(json.loads(doc)["spot_checked"]) if doc is not None else None
    except (ValueError, KeyError, TypeError):
        checked = None
    if checked is None:
        return [f"{SPOTCHECK_DOC}: missing or unreadable, but {len(enforced)} Python entries are enforced"]
    return [f"{path.relative_to(root)}: {rule_id} is enforced but is not listed in {SPOTCHECK_DOC}; run a spot check or make it instructed"
            for rule_id in enforced if rule_id not in checked]


CHECKS = (
    check_name_literal, check_line_limit, check_no_network, check_skill_budget, check_skill_references,
    check_catalog_completeness, check_no_book_text, check_prose_hygiene, check_open_source_files,
    check_enforced_spot_checks,
)


def run_all(root: Path) -> list:
    return [error for check in CHECKS for error in check(root)]


def main(argv: list) -> int:
    parser = argparse.ArgumentParser(
        prog="selfcheck.py", description="Check this repository against its own rules (see the module docstring)."
    )
    parser.add_argument("root", nargs="?", help="repository root (default: the repository this script is in)")
    args = parser.parse_args(argv)
    root = Path(args.root) if args.root else Path(__file__).resolve().parents[2]
    errors = run_all(root)
    for error in errors:
        print(error, file=sys.stderr)
    if errors:
        return 1
    print("selfcheck: ok")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
