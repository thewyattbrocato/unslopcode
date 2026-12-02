"""Which of a repository's own automation files run `ruff check`, read from the files and never by running them.

    scan(root, files) -> Scan(runs, altered, unreadable, files_read)

`files` is the list of the repository's paths (relative, `/`-separated). Only the files that are automation are
opened, and through inventory.read_file, which refuses a link, a folder, a file over its size cap and a sensitive
path: such a file is `unreadable`, never taken as clean. The kinds read:

  github-actions   .github/workflows/*.yml, *.yaml: the value of a `run:` key, and `uses: astral-sh/ruff-action`
  gitlab-ci        .gitlab-ci.yml: list items and `script:` values
  makefile         Makefile, makefile, GNUmakefile at the root: recipe lines
  pre-commit       .pre-commit-config.yaml or .yml: hook `id: ruff` or `id: ruff-check`, and `entry:` commands
  tox              tox.ini: the values of `commands`, `commands_pre` and `commands_post`
  nox              noxfile.py: a call that names ruff and check

A step that only has `ruff check` in its name, a comment, an `echo`, `ruff format` and `ruff checker` are not a
run. A command that changes what `ruff check` checks or whether its failure counts (`--select`, `--ignore`,
`--isolated`, `--config`, `--exit-zero`, `|| true`, `|| echo failed`, `; true`, a pipe, a leading `-` that ignores the
error, and the like, also in a pre-commit hook's `args:`) is `altered`. A `ruff check` is a plain run only when every
option it passes is `--no-cache`, `--output-format`, `--fix`, `--unsafe-fixes`, `--show-fixes`, `--exit-non-zero-on-fix`,
`--quiet`, `--verbose`, `--preview`, `--force-exclude`, `-q` or `-v` (with a `=value`); any other option makes it
`altered`. A pre-commit hook `id: ruff` that has its own `entry:` is judged by that entry alone. `altered` means the
repository does run ruff, but not with its own configuration, and a file cannot say whether the rule is checked. A command continued with a trailing backslash is judged with its next line; a continuation that cannot be
read leaves it `altered`. Each result is
`{file, line, kind, command}`. Standard library only.
"""
from __future__ import annotations

import re
from typing import Dict, List, NamedTuple, Optional, Tuple

import inventory

RUFF_CHECK = re.compile(r"(?:^|[\s/])ruff\s+check(?![\w-])")
HARMLESS_OPTION = re.compile(
    r"^(?:--(?:no-cache|output-format|fix|unsafe-fixes|show-fixes|quiet|verbose|preview|force-exclude|exit-non-zero-on-fix)|-q|-v)"
    r"(?:=.*)?$")
NOT_A_RUN = ("echo", "printf")
CONTINUES = ("||", ";", "|")
MARKS = re.compile(r"^[@+\s-]*")
MAKEFILES = ("Makefile", "makefile", "GNUmakefile")
WORKFLOW = re.compile(r"^\.github/workflows/[^/]+\.ya?ml$")
RUN_KEY = re.compile(r"^(\s*)(?:-\s+)?run:\s*(.*?)\s*$")
USES_RUFF = re.compile(r"^(\s*)(?:-\s+)?uses:\s*['\"]?astral-sh/ruff-action(?:@\S*)?['\"]?\s*$")
ARGS_KEY = re.compile(r"^\s*args:\s*(.*?)\s*$")
BLOCK_HEADER = re.compile(r"^[|>][+-]?\d*$")
LIST_ITEM = re.compile(r"^\s*-\s+(.*?)\s*$")
HOOK_ID = re.compile(r"^\s*(?:-\s+)?id:\s*['\"]?(ruff|ruff-check)['\"]?\s*$")
ENTRY = re.compile(r"^\s*entry:\s*(.*?)\s*$")
TOX_KEY = re.compile(r"^\s*commands(?:_pre|_post)?\s*=\s*(.*?)\s*$")
NOX_CALL = re.compile(r"""["']ruff["']\s*,\s*["']check["']|\.run\w*\(\s*["'](?:[^"']*\s)?ruff\s+check(?![\w-])""")
GITLAB_PAIR = re.compile(r"^[\w.-]+:(?:\s|$)")


class Scan(NamedTuple):
    runs: List[dict]
    altered: List[dict]
    unreadable: List[str]
    files_read: List[str]


def kind_of(path: str) -> Optional[str]:
    if WORKFLOW.match(path):
        return "github-actions"
    return {".gitlab-ci.yml": "gitlab-ci", ".pre-commit-config.yaml": "pre-commit", ".pre-commit-config.yml": "pre-commit",
            "tox.ini": "tox", "noxfile.py": "nox"}.get(path) or ("makefile" if path in MAKEFILES else None)


def split_command(line: str) -> List[Tuple[str, str]]:
    """The commands of one shell line as (command, separator that follows it), splitting outside quotes only."""
    found, current, quote, index = [], [], "", 0
    while index < len(line):
        char = line[index]
        if quote:
            quote = "" if char == quote else quote
        elif char in "'\"":
            quote = char
        elif line.startswith(("&&", "||"), index) or char in ";|":
            width = 2 if line.startswith(("&&", "||"), index) else 1
            found.append(("".join(current).strip(), line[index:index + width]))
            current, index = [], index + width
            continue
        current.append(char)
        index += 1
    found.append(("".join(current).strip(), ""))
    return found


def changes_check(command: str) -> bool:
    """True when `command` (which holds `ruff check`) passes any option outside the short list of harmless ones."""
    after = command[RUFF_CHECK.search(command).end():]
    return any(word.startswith("-") and len(word) > 1 and not HARMLESS_OPTION.match(word) for word in after.split())


def judge(line: str) -> Optional[str]:
    """`run` when a shell line runs ruff check as the repository's own check, `altered` when it runs it changed, else None."""
    verdict = None
    for command, separator in split_command(line):
        marks = MARKS.match(command).group()
        command = command[len(marks):]
        words = command.split()
        if not words or words[0] in NOT_A_RUN or words[0].startswith("#") or not RUFF_CHECK.search(command):
            continue
        if changes_check(command) or "-" in marks or separator in CONTINUES or command.endswith("\\"):
            verdict = verdict or "altered"
        else:
            verdict = "run"
    return verdict


def join_continued(entries: List[Tuple[int, str]], lines: List[str]) -> List[Tuple[int, str]]:
    """The entries with each command that ends in a backslash joined to the entry on the very next line, if there is one
    and that line does not begin a YAML item of its own."""
    joined: List[List] = []
    for number, command in entries:
        if joined and joined[-1][1].endswith("\\") and joined[-1][2] + 1 == number \
                and not (LIST_ITEM.match(lines[number - 1]) or RUN_KEY.match(lines[number - 1])):
            joined[-1][1] = f"{joined[-1][1][:-1].rstrip()} {command.strip()}"
            joined[-1][2] = number
        else:
            joined.append([number, command, number])
    return [(first, command) for first, command, _ in joined]


def unquote(value: str) -> str:
    return value[1:-1] if len(value) >= 2 and value[0] == value[-1] and value[0] in "'\"" else value


def indent_of(line: str) -> int:
    return len(line) - len(line.lstrip(" "))


def block_after(lines: List[str], start: int, column: int) -> List[Tuple[int, str]]:
    """The (line number, text) of the block scalar that follows lines[start]: every line indented past `column`."""
    found = []
    for number in range(start + 1, len(lines)):
        text = lines[number]
        if text.strip() and indent_of(text) <= column:
            break
        found.append((number + 1, text))
    return found


def workflow_commands(lines: List[str]) -> List[Tuple[int, str]]:
    """(line, shell text) of each `run:` value, and a line for each ruff-action step that checks."""
    found: List[Tuple[int, str]] = []
    for number, text in enumerate(lines):
        match = RUN_KEY.match(text)
        if match and not text.lstrip().startswith("#"):
            value = match.group(2)
            if value == "" or BLOCK_HEADER.match(value):
                found += block_after(lines, number, text.index("run:"))
            elif not value.startswith("#"):
                found.append((number + 1, unquote(value)))
            continue
        uses = USES_RUFF.match(text)
        if uses:
            step = block_after(lines, number, text.index("uses:") - 1)
            args = next((ARGS_KEY.match(line) for _, line in step if ARGS_KEY.match(line)), None)
            value = unquote(args.group(1)) if args else "check"
            found.append((number + 1, f"ruff {value}" if re.search(r"(?<![\w-])check(?![\w-])", value) else "ruff action"))
    return found


def gitlab_commands(lines: List[str]) -> List[Tuple[int, str]]:
    found = []
    for number, text in enumerate(lines):
        item = LIST_ITEM.match(text)
        if item and not GITLAB_PAIR.match(item.group(1)) and not text.lstrip().startswith("#"):
            found.append((number + 1, unquote(item.group(1))))
        elif re.match(r"^\s*script:\s*\S", text):
            found.append((number + 1, unquote(text.split("script:", 1)[1].strip())))
    return found


def makefile_commands(lines: List[str]) -> List[Tuple[int, str]]:
    return [(number + 1, text.lstrip("\t")) for number, text in enumerate(lines) if text.startswith("\t")]


def hook_block(lines: List[str], number: int) -> List[str]:
    """The lines of the pre-commit hook item that lines[number] is a key of."""
    key = len(lines[number]) - len(lines[number].lstrip(" -"))
    start = number
    while start > 0 and not (lines[start].lstrip().startswith("-") and indent_of(lines[start]) < key):
        start -= 1
    return [lines[start]] + [text for _, text in block_after(lines, start, indent_of(lines[start]))]


def hook_args(block: List[str]) -> str:
    """The `args:` of a pre-commit hook item, flattened to words (empty when it has none)."""
    for position, text in enumerate(block):
        match = ARGS_KEY.match(text)
        if match:
            items = []
            for following in block[position + 1:]:
                item = LIST_ITEM.match(following)
                if not item:
                    break
                items.append(item.group(1))
            return re.sub(r"""[\[\],'"]""", " ", " ".join([match.group(1)] + items))
    return ""


def precommit_commands(lines: List[str]) -> List[Tuple[int, str]]:
    found = []
    for number, text in enumerate(lines):
        if text.lstrip().startswith("#"):
            continue
        hook, entry = HOOK_ID.match(text), ENTRY.match(text)
        if not (hook or entry):
            continue
        block = hook_block(lines, number)
        if hook and any(ENTRY.match(line) for line in block):
            continue
        command = "ruff check" if hook else unquote(entry.group(1))
        found.append((number + 1, f"{command} {hook_args(block)}".strip()))
    return found


def tox_commands(lines: List[str]) -> List[Tuple[int, str]]:
    found, inside = [], False
    for number, text in enumerate(lines):
        key = TOX_KEY.match(text)
        if key:
            inside = True
            if key.group(1):
                found.append((number + 1, key.group(1)))
        elif inside and text.strip() and text[0] not in " \t":
            inside = False
        elif inside and text.strip() and not text.lstrip().startswith("#"):
            found.append((number + 1, text.strip()))
    return found


def nox_commands(lines: List[str]) -> List[Tuple[int, str]]:
    return [(number + 1, " ".join(re.findall(r"""["']([^"']*)["']""", text)))
            for number, text in enumerate(lines) if NOX_CALL.search(text) and not text.lstrip().startswith("#")]


READERS = {"github-actions": workflow_commands, "gitlab-ci": gitlab_commands, "makefile": makefile_commands,
           "pre-commit": precommit_commands, "tox": tox_commands, "nox": nox_commands}


def scan(root: str, files: List[str]) -> Scan:
    runs: List[dict] = []
    altered: List[dict] = []
    unreadable: List[str] = []
    read: List[str] = []
    for path in sorted(files):
        kind = kind_of(path)
        if kind is None:
            continue
        data = inventory.read_file(root, path)
        if data is None:
            unreadable.append(path)
            continue
        read.append(path)
        lines = data.decode("utf-8", "replace").splitlines()
        for number, command in join_continued(READERS[kind](lines), lines):
            verdict = judge(command)
            if verdict:
                record: Dict[str, object] = {"file": path, "line": number, "kind": kind, "command": command.strip()[:120]}
                (runs if verdict == "run" else altered).append(record)
    return Scan(runs, altered, unreadable, read)
