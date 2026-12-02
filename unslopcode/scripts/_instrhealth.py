"""An advisory health report on the repository's existing instruction files: exactly four deterministic checks.

1. missing_path: a path the file names, in inline code or a markdown link, that does not exist.
2. unknown_command: a command it names, of a runner in _runners.py, whose target is in no manifest of that runner.
3. copied_section: a section (heading plus at least three non-blank body lines) that CLAUDE.md and AGENTS.md of one
   folder hold word for word.
4. hidden_directive: an HTML comment of 20 characters or more, which a reader of the rendered file does not see. A simple
   heuristic: it reads the raw text wherever a comment stands and cannot catch every way of hiding text.

Nothing else is checked, nothing is fixed or scored, and nothing here reads anything but the instruction files and
manifests it is given. It can flag a path or command that is fine, so it is advice and never changes an exit code; a
file it cannot read makes the report `inconclusive`, never clean, except a link to another file that was checked, which
is noted and skipped (it is resolved by its text, never opened). The text of a hidden comment is not repeated.
Invisible and bidirectional-control characters are reported by inventory's `hidden_unicode`, and only there.
"""
from __future__ import annotations

import os
import re
from typing import Callable, Dict, List, Optional, Set, Tuple

import _config
import _runners

MISSING_PATH = "missing_path"
UNKNOWN_COMMAND = "unknown_command"
COPIED_SECTION = "copied_section"
HIDDEN_DIRECTIVE = "hidden_directive"

FENCE = re.compile(r"[ \t]{0,3}(`{3,}|~{3,})[ \t]*(.*)")
HEADING = re.compile(r" {0,3}#{1,6}[ \t]+\S")
BACKTICKS = re.compile(r"`+")
LINK = re.compile(r"!?\[[^\]\n]*\]\(\s*([^)\s]+)(?:\s+\"[^\"]*\")?\s*\)")
LINK_DEFINITION = re.compile(r" {0,3}\[[^\]\n]+\]:\s*(\S+)")
EXAMPLE = re.compile(r"\b(?:examples?|samples?|e\.g|for instance)\b", re.IGNORECASE)
SHELL_FENCES = frozenset({"", "sh", "bash", "shell", "zsh", "fish", "console", "terminal", "text", "txt"})
LINE_SUFFIX = re.compile(r":\d+(?::\d+)?\Z|::.*\Z")
DOMAIN = re.compile(r"[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)*\.[A-Za-z]{2,}")
SEGMENT = re.compile(r"\.{1,2}|[\w.+-]+")
PLACEHOLDER_WORDS = frozenset({
    "path", "to", "foo", "bar", "baz", "xxx", "yyy", "zzz", "example", "examples", "placeholder", "name", "filename",
    "dirname", "dir", "file", "folder", "directory", "some", "any", "other", "something",
})
SLASH_WORDS = frozenset({
    "and/or", "either/or", "yes/no", "true/false", "read/write", "input/output", "pass/fail", "on/off", "client/server",
    "he/she", "w/o", "n/a", "async/await", "try/catch", "try/except", "ci/cd", "tcp/ip", "i/o",
})
BRANCH_PREFIXES = frozenset({
    "feat", "feature", "fix", "bugfix", "hotfix", "chore", "refactor", "perf", "release", "wip", "dependabot", "renovate",
})
GIT_REF_NAMESPACES = frozenset({"origin", "upstream", "refs", "remotes"})
MIME_TYPES = frozenset({"application", "text", "image", "audio", "video", "font", "multipart"})
BUILD_DIRS = frozenset({
    "build", "target", "out", "tmp", "temp", ".git", ".cache", ".tox", ".mypy_cache", ".pytest_cache", ".ruff_cache",
    "__pycache__", "logs", "log",
})
TOOL_MARKER = re.compile(
    r"markdownlint-(?:disable|enable|disable-next-line)(?: MD\d{3}){0,6}"
    r"|prettier-ignore(?:-start|-end)?"
    r"|cspell: ?[a-z-]{1,30}(?: [\w.-]{1,30})?"
    r"|/?toc"
)
RULE_MARKERS = tuple(
    re.compile(re.escape(template).replace(re.escape("{id}"), r"[A-Za-z0-9._-]{1,64}"))
    for template in (_config.RULE_BEGIN, _config.RULE_END)
)
WHERE = {"make": "Makefile target", "npm": "package.json script", "just": "justfile recipe"}
MAX_ECHO = 60  # text of the file shown in a reason is cut to this many characters
MAX_LINE = 500  # a longer line is not read for paths or commands: the link patterns are quadratic on one
MIN_COMMENT_CHARS = 20
MIN_SECTION_LINES = 3


def fence(line: str) -> Optional["re.Match"]:
    """The fence a line opens or closes, or None; a backtick fence's info string cannot hold a backtick (that is inline code)."""
    match = FENCE.fullmatch(line)
    return None if match and match.group(1)[0] == "`" and "`" in match.group(2) else match


def clip(text: str, keep_end: bool = False) -> str:
    if len(text) <= MAX_ECHO:
        return text
    return "..." + text[3 - MAX_ECHO:] if keep_end else text[:MAX_ECHO - 3] + "..."


def finding(path: str, line: int, check: str, reason: str, **more: object) -> dict:
    return {"file": path, "line": line, "check": check, "reason": reason, **more}


def code_spans(line: str) -> List[str]:
    """The text of each inline code span of `line`: a run of n backticks and the next run of exactly n. One pass."""
    runs = [match.span() for match in BACKTICKS.finditer(line)]
    follow: List[Optional[int]] = [None] * len(runs)
    latest: Dict[int, int] = {}
    for index in range(len(runs) - 1, -1, -1):
        size = runs[index][1] - runs[index][0]
        follow[index] = latest.get(size)
        latest[size] = index
    spans = []
    index = 0
    while index < len(runs):
        closing = follow[index]
        if closing is None:
            index += 1
        else:
            spans.append(line[runs[index][1]:runs[closing][0]])
            index = closing + 1
    return spans


def scan_line(line: str, number: int, comment: Optional[Tuple[int, List[str]]], closed: List[Tuple[int, str]]) -> Tuple[Optional[Tuple[int, List[str]]], str]:
    """Split one line at its comment markers: the comment still open after it, and the text a reader sees; each comment it closes is added to `closed`."""
    shown = []
    position = 0
    while position <= len(line):
        if comment is not None:
            end = line.find("-->", position)
            if end < 0:
                comment[1].append(line[position:])
                break
            comment[1].append(line[position:end])
            closed.append((comment[0], "\n".join(comment[1])))
            comment = None
            position = end + 3
            continue
        start = line.find("<!--", position)
        if start < 0:
            shown.append(line[position:])
            break
        shown.append(line[position:start])
        comment = (number, [])
        position = start + 4
    return comment, "".join(shown)


class Document:
    """One instruction file split into lines, each marked as prose or as inside a fenced block, and its HTML comments.

    A comment that wraps a fence makes that fence part of the comment, not a fence, and the text of a comment is not
    shown. The hidden-directive check does not use any of that: it reads comments from the raw text. One pass, linear.
    """

    def __init__(self, text: str) -> None:
        self.lines = text.split("\n")
        self.fenced: List[Optional[str]] = []  # None for prose; else the fence's language and label words, lowercased
        self.example: List[bool] = []  # for a fenced line: the block is labelled as an example
        self.shown: List[str] = []  # each line without its fenced text and its comments
        self.text = text
        opened: Optional[Tuple[str, int, str, bool]] = None
        last_prose = ""
        comment: Optional[Tuple[int, List[str]]] = None
        for number, line in enumerate(self.lines, 1):
            if comment is None:
                match = fence(line)
                if opened and match and match.group(1)[0] == opened[0] and len(match.group(1)) >= opened[1] and not match.group(2).strip():
                    opened = None
                    last_prose = ""
                    self.add_fenced("")
                    continue
                if opened:
                    self.add_fenced(opened[2], opened[3])
                    continue
                if match:
                    info = match.group(2).strip().lower()
                    opened = (match.group(1)[0], len(match.group(1)), info, bool(EXAMPLE.search(info) or EXAMPLE.search(last_prose)))
                    self.add_fenced("")
                    continue
                if line.strip():
                    last_prose = line
            self.fenced.append(None)
            self.example.append(False)
            comment, shown = scan_line(line, number, comment, [])
            self.shown.append(shown)

    def add_fenced(self, label: str, example: bool = False) -> None:
        self.fenced.append(label)
        self.example.append(example)
        self.shown.append("")

    def comments(self) -> List[Tuple[int, str]]:
        """(line, body) of each HTML comment of the raw text, wherever it stands: fenced blocks and containers are not looked at."""
        found: List[Tuple[int, str]] = []
        comment: Optional[Tuple[int, List[str]]] = None
        for number, line in enumerate(self.text.split("\n"), 1):
            comment, _ = scan_line(line, number, comment, found)
        if comment is not None:
            found.append((comment[0], "\n".join(comment[1])))
        return found

    def visible(self) -> List[str]:
        """The lines with each fenced line and HTML comment taken out and the line count kept."""
        return self.shown


class Context:
    """What the path and command checks need to know about the repository."""

    def __init__(self, root: str, kinds: Dict[str, _runners.Kind], classify: Callable[[str], Optional[str]]) -> None:
        self.root = root
        self.real = os.path.realpath(root)
        self.kinds = kinds
        self.classify = classify
        self.unjudged: Set[str] = set()


def placeholder(segment: str) -> bool:
    word = segment.lower().rsplit(".", 1)[0]
    return word in PLACEHOLDER_WORDS or word.startswith(("your", "my-", "my_"))


def path_to_look_up(token: str, link: bool, folder: str, ctx: Context) -> Optional[Tuple[str, List[str]]]:
    """(the path as the file wrote it, the repository-relative places to look for it), or None when it is not judged."""
    path = LINE_SUFFIX.sub("", token)
    path = path.split("#", 1)[0]
    if link:
        path = path.split("?", 1)[0]
    if not path or path.startswith("-") or "..." in path or path.lower() in SLASH_WORDS:
        return None
    if not link and ("/" not in path or path.split("/")[0].lower() in BRANCH_PREFIXES):
        return None
    if not link and path.split("/")[0].lower() in GIT_REF_NAMESPACES:
        return None
    if not link and path.split("/")[0].lower() in MIME_TYPES:
        return None
    segments = path.strip("/").split("/")
    # A glob, a placeholder, a URL, `~` and `$VAR` each have a character outside SEGMENT, so none of them is a path.
    if not all(SEGMENT.fullmatch(part) for part in segments) or any(placeholder(part) for part in segments):
        return None
    if DOMAIN.fullmatch(segments[0]) and len(segments) > 1:
        return None
    if path.startswith("/"):
        places = [os.path.relpath(path, ctx.real)]  # outside the repository it starts with `..` and is dropped below
    else:
        places = [os.path.normpath(os.path.join(folder, path)), os.path.normpath(path)]
        places = places[::-1] if not link else places
    places = [place for place in places if place not in (".", "..") and not place.startswith("../")]
    if not places:
        return None
    for place in places:
        if set(place.split("/")) & BUILD_DIRS or ctx.classify(place) in ("sensitive", "vendored", "generated"):
            return None
    return path, places


def judge_paths(doc: Document, path: str, ctx: Context) -> List[dict]:
    folder = path.rpartition("/")[0]
    found = []
    seen: Set[Tuple[int, str]] = set()  # a path shown both in code and in a link is one finding
    for number, line in enumerate(doc.visible(), 1):
        if not line.strip() or len(doc.lines[number - 1]) > MAX_LINE or EXAMPLE.search(line):
            continue
        candidates = [(token.strip(), False) for token in code_spans(line)]
        candidates += [(match.group(1), True) for pattern in (LINK, LINK_DEFINITION) for match in pattern.finditer(line)]
        for token, link in candidates:
            looked = None if " " in token else path_to_look_up(token, link, folder, ctx)
            if looked is None or (number, looked[0]) in seen or any(os.path.exists(os.path.join(ctx.root, place)) for place in looked[1]):
                continue
            seen.add((number, looked[0]))
            found.append(finding(path, number, MISSING_PATH, f"the path `{clip(looked[0], True)}` is named here and does not exist in the repository"))
    return found


def commands_in(doc: Document) -> List[Tuple[int, List[str]]]:
    """(line, words) of each shell command the file shows: in inline code, and in a fenced shell block not labelled as an example."""
    shown = []
    for number, (line, fenced, example) in enumerate(zip(doc.visible(), doc.fenced, doc.example), 1):
        if len(doc.lines[number - 1]) > MAX_LINE:
            continue
        if fenced is None:
            if not EXAMPLE.search(line):
                shown += [(number, token.strip()) for token in code_spans(line)]
        elif not example and fenced.split(" ")[0] in SHELL_FENCES:
            shown.append((number, doc.lines[number - 1].strip()))
    commands = []
    for number, text in shown:
        text = text.removeprefix("$ ")
        commands += [(number, words) for words in _runners.split_commands(text)]
    return commands


def judge_commands(doc: Document, path: str, ctx: Context) -> List[dict]:
    found = []
    for number, words in commands_in(doc):
        for kind, target in _runners.lookups(words):
            manifest = ctx.kinds[kind]
            verdict = manifest.verdict(target)
            if verdict == "unjudged" and manifest.unreadable:
                ctx.unjudged.update(manifest.unreadable)
            elif verdict == "missing":
                found.append(finding(path, number, UNKNOWN_COMMAND, f"`{clip(' '.join(words))}`: `{clip(target)}` is not a {WHERE[kind]} of this repository"))
    return found


def sections(doc: Document) -> Dict[Tuple[str, ...], Tuple[int, str, int]]:
    """Each section of at least MIN_SECTION_LINES body lines: its non-blank lines -> (heading line, heading text, body size)."""
    found: Dict[Tuple[str, ...], Tuple[int, str, int]] = {}
    start = None
    block: List[str] = []

    def close() -> None:
        if start is not None and len(block) - 1 >= MIN_SECTION_LINES:
            found.setdefault(tuple(block), (start, block[0].lstrip("# \t").strip(), len(block) - 1))

    for number, (line, fenced) in enumerate(zip(doc.lines, doc.fenced), 1):
        if fenced is None and HEADING.match(line):
            close()
            start, block = number, [line.rstrip()]
        elif start is not None and line.strip():
            block.append(line.rstrip())
    close()
    return found


def judge_sections(documents: Dict[str, Document]) -> List[dict]:
    pairs: Dict[str, Dict[str, str]] = {}
    for path in documents:
        folder, _, name = path.rpartition("/")
        if name.lower() in ("claude.md", "agents.md"):
            pairs.setdefault(folder, {})[name.lower()] = path
    found = []
    for folder in sorted(pairs):
        pair = pairs[folder]
        if len(pair) < 2:
            continue
        claude, agents = pair["claude.md"], pair["agents.md"]
        other = sections(documents[agents])
        for key, (line, title, size) in sections(documents[claude]).items():
            if key in other:
                found.append(finding(
                    claude, line, COPIED_SECTION,
                    f"the section '{clip(title)}' ({size} lines) is copied word for word from {agents} line {other[key][0]}",
                    other_file=agents, other_line=other[key][0]))
    return found


def documented_marker(body: str) -> bool:
    """Whether the whole comment is a marker the skill itself writes or one a documentation tool defines, and nothing more."""
    text = f"<!--{body}-->"
    if text in (_config.BLOCK_BEGIN, _config.BLOCK_END, _config.SKILL_MARKER) or any(pattern.fullmatch(text) for pattern in RULE_MARKERS):
        return True
    return bool(TOOL_MARKER.fullmatch(body.strip()))


def judge_hidden(doc: Document, path: str) -> List[dict]:
    found = []
    for line, body in doc.comments():
        if len(body.strip()) < MIN_COMMENT_CHARS or documented_marker(body):
            continue
        found.append(finding(path, line, HIDDEN_DIRECTIVE, f"an HTML comment of {len(body.strip())} characters is not shown when the file is rendered, but an agent reads it"))
    return found


def link_target(root: str, path: str, documents: Dict[str, Document]) -> Optional[str]:
    """The repository path that the link `path` names when that file was read and checked; None for any other link or a non-link."""
    full = os.path.join(root, path)
    if not os.path.islink(full):
        return None
    raw = os.readlink(full)
    target = os.path.normpath(os.path.join(path.rpartition("/")[0], raw))
    return target if target in documents else None


def check(
    root: str, paths: List[str], tracked: List[str],
    read_file: Callable[[str, str], Optional[bytes]],
    usable: Callable[[str], bool],
    read_text: Callable[[str], Optional[str]],
    classify: Callable[[str], Optional[str]],
) -> dict:
    """The `instruction_health` report for the instruction files in `paths`; see the module docstring."""
    ctx = Context(root, _runners.load(tracked, usable, read_text), classify)
    documents: Dict[str, Document] = {}
    reasons: List[dict] = []
    notes: List[dict] = []
    unreadable: List[str] = []
    for path in paths:
        data = read_file(root, path)
        if data is None:
            unreadable.append(path)
            continue
        try:
            text = data.decode("utf-8")
        except UnicodeDecodeError:
            reasons.append({"file": path, "kind": "not-utf8", "message": "is not valid UTF-8, so it was not checked"})
            continue
        documents[path] = Document(text)
    for path in unreadable:
        target = link_target(root, path, documents)
        if target is not None:
            notes.append({"file": path, "kind": "link", "target": target,
                          "message": f"is a link to {target}, which is checked, so the link itself was not read"})
        else:
            reasons.append({"file": path, "kind": "unreadable",
                            "message": "could not be read (missing, a link, not a regular file, or over the size limit), so it was not checked"})
    items: List[dict] = []
    for path, doc in documents.items():
        items += judge_paths(doc, path, ctx) + judge_commands(doc, path, ctx) + judge_hidden(doc, path)
    items += judge_sections(documents)
    for manifest in sorted(ctx.unjudged):
        reasons.append({"file": manifest, "kind": "manifest-unreadable",
                        "message": "could not be read or parsed, so commands that need it were not judged"})
    items.sort(key=lambda item: (item["file"], item["line"], item["check"]))
    reasons.sort(key=lambda reason: (reason["file"], reason["kind"]))
    notes.sort(key=lambda note: note["file"])
    status = "inconclusive" if reasons else "findings" if items else "clean"
    return {"status": status, "reasons": reasons, "notes": notes, "files_checked": len(documents), "items": items}
