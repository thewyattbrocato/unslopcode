"""Commands that an instruction file names, and the targets the repository's own manifests define for them.

Only these runners are recognised: `make <target>`, `npm run <script>` (also `run-script`), `pnpm run <script>` and
`just <recipe>`. A command that starts with any other word is not a command of ours and is never judged: not
`python -m <module>` (only manifests are looked up, never modules), not a bare `pnpm <name>`, and not any `yarn`
command (with no script of that name they run a program from node_modules/.bin, so a name that is in no package.json
can still work). A target is looked up only in the manifests of its own runner: a Makefile for make, any package.json
for npm and pnpm, a justfile for just. A Makefile or justfile that this module cannot
read the targets of (an `include`, an `import`, a target named with a variable) leaves that runner unjudged, and so does a
repository with no manifest of that kind at all. Nothing here runs a command or opens anything but the manifests it is
given; the text comes from the caller.
"""
from __future__ import annotations

import fnmatch
import json
import re
import shlex
from typing import Callable, Dict, List, Optional, Set, Tuple

MAKEFILES = frozenset({"makefile", "gnumakefile"})
JUSTFILES = frozenset({"justfile", ".justfile"})
TARGET_WORD = re.compile(r"[A-Za-z0-9_][A-Za-z0-9_./+-]*")
SCRIPT_WORD = re.compile(r"[A-Za-z0-9_][A-Za-z0-9_:.-]*")
MAX_LINE = 500  # a manifest line longer than this is not read: the runner is left unjudged
MAX_NAMES = 20000
MAX_PATTERNS = 1000
ENV_ASSIGNMENT = re.compile(r"[A-Za-z_][A-Za-z0-9_]*=\S*")
MAKE_VALUE_LETTERS = "CfIoWElj"
MAKE_LONG_VALUES = frozenset({
    "--directory", "--file", "--makefile", "--include-dir", "--jobs", "--old-file", "--assume-old", "--what-if",
    "--new-file", "--assume-new", "--eval", "--load-average", "--max-load",
})


class Kind:
    """What the manifests of one runner define: `names`, `patterns` (make's `%` rules), and why it may not be judged."""

    def __init__(self) -> None:
        self.present = False
        self.names: Set[str] = set()
        self.patterns: List["re.Pattern"] = []
        self.open = False  # a manifest names targets this module cannot list
        self.unreadable: List[str] = []

    def add_name(self, name: str) -> None:
        if len(self.names) < MAX_NAMES:
            self.names.add(name)
        else:
            self.open = True

    def add_pattern(self, pattern: "re.Pattern") -> None:
        if len(self.patterns) < MAX_PATTERNS:
            self.patterns.append(pattern)
        else:
            self.open = True

    def verdict(self, target: str) -> str:
        """"known", "missing", or "unjudged" (no manifest of this kind, one unreadable or open)."""
        if target in self.names or any(pattern.match(target) for pattern in self.patterns):
            return "known"
        if not self.present or self.open or self.unreadable:
            return "unjudged"
        return "missing"


def make_targets(text: str, kind: Kind) -> None:
    if re.search(r"^-?s?include\b", text, re.MULTILINE):
        kind.open = True
    for line in text.split("\n"):
        if len(line) > MAX_LINE:
            kind.open = True
            continue
        phony = re.match(r"\.PHONY\s*:(.*)", line)
        match = None if phony else re.match(r"([^\s#.\t][^:=\n]*):(?!=)", line)
        words = phony.group(1).split() if phony else match.group(1).split() if match else []
        for word in words:
            if "$" in word:
                kind.open = True
            elif "%" in word:
                kind.add_pattern(re.compile(fnmatch.translate(word.replace("%", "*"))))
            else:
                kind.add_name(word)


def just_recipes(text: str, kind: Kind) -> None:
    if re.search(r"^(import|mod)\b", text, re.MULTILINE):
        kind.open = True
    for line in text.split("\n"):
        if len(line) > MAX_LINE:
            kind.open = True
            continue
        alias = re.match(r"alias\s+([A-Za-z_][\w-]*)\s*:=", line)
        recipe = re.match(r"@?([A-Za-z_][\w-]*)\b[^\n]*?:(?!=)", line)
        if alias:
            kind.add_name(alias.group(1))
        elif recipe:
            kind.add_name(recipe.group(1))


def package_scripts(text: str, kind: Kind, path: str) -> None:
    try:
        data = json.loads(text)
    except ValueError:
        data = None
    if not isinstance(data, dict):
        kind.unreadable.append(path)
        return
    scripts = data.get("scripts")
    if isinstance(scripts, dict):
        kind.names.update(name for name in scripts if isinstance(name, str))


def load(files: List[str], usable: Callable[[str], bool], read_text: Callable[[str], Optional[str]]) -> Dict[str, Kind]:
    """The kinds "make", "npm" and "just", from every tracked manifest of the repository that `usable` accepts."""
    kinds = {"make": Kind(), "npm": Kind(), "just": Kind()}
    for path in files:
        name = path.rpartition("/")[2]
        lowered = name.lower()
        kind = "make" if lowered in MAKEFILES else "just" if lowered in JUSTFILES else "npm" if name == "package.json" else None
        if kind is None or not usable(path):
            continue
        kinds[kind].present = True
        text = read_text(path)
        if text is None:
            kinds[kind].unreadable.append(path)
        elif kind == "make":
            make_targets(text, kinds[kind])
        elif kind == "just":
            just_recipes(text, kinds[kind])
        else:
            package_scripts(text, kinds[kind], path)
    return kinds


def split_commands(line: str) -> List[List[str]]:
    """The words of each command in a shell line, split at `&&`, `||`, `;` and `|`. A line that does not parse gives none."""
    commands = []
    for part in re.split(r"&&|;|\|", line):
        try:
            words = shlex.split(part, comments=True)
        except ValueError:
            continue
        while words and ENV_ASSIGNMENT.fullmatch(words[0]):
            words.pop(0)
        if words:
            commands.append(words)
    return commands


def make_lookups(args: List[str]) -> List[Tuple[str, str]]:
    targets = []
    for word in args:
        if word.startswith("-"):
            if word in MAKE_LONG_VALUES:
                return []
            if re.fullmatch(r"-[A-Za-z]+", word) and word[-1] in MAKE_VALUE_LETTERS:
                return []
        elif "=" in word:
            continue
        elif TARGET_WORD.fullmatch(word):
            targets.append(("make", word))
        else:
            return []
    return targets


def script_lookups(args: List[str]) -> List[Tuple[str, str]]:
    if len(args) < 2 or args[0] not in ("run", "run-script"):
        return []
    return [("npm", args[1])] if SCRIPT_WORD.fullmatch(args[1]) else []


def lookups(words: List[str]) -> List[Tuple[str, str]]:
    """What a command asks the manifests for: [(kind, target)], or [] when it is not a command of a recognised runner."""
    runner = words[0].rpartition("/")[2]
    args = words[1:]
    if runner == "make":
        return make_lookups(args)
    if runner in ("npm", "pnpm"):
        return script_lookups(args)
    if runner == "just":
        return [("just", args[0])] if args and re.fullmatch(r"[A-Za-z_][\w-]*", args[0]) else []
    return []
