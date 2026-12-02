"""Read the commands SKILL.md and the references tell an agent to run, and ask each script whether it accepts them.

The oracle is the script's own parser: a script's `--help` (and each subcommand's) lists the options it takes.
Not a test module: test_docs_flags.py and test_help.py use it.
"""
from __future__ import annotations

import re
import subprocess
import sys
from pathlib import Path
from typing import Dict, Iterator, List, Optional, Set, Tuple

FOREIGN_COMMANDS = frozenset({"git", "ruff", "ast-grep", "eslint", "make", "python", "python3"})
SPAN = re.compile(r"`([^`\n]+)`")
FLAG = re.compile(r"(?<![\w-])(--[A-Za-z][\w-]*)")
OPTION_LINE = re.compile(r"^ {1,8}(-.*?)(?: {2,}|$)")  # argparse indents an option spec; its description goes after two spaces
SCRIPT = re.compile(r"\b([A-Za-z_][\w]*)\.py\b")
SUBCOMMANDS = re.compile(r"\{([\w,-]+)\}")


def doc_files(skill: Path) -> List[Path]:
    return [skill / "SKILL.md", *sorted((skill / "references").glob("*.md"))]


def spans(text: str) -> Iterator[Tuple[int, str]]:
    """(1-based line, text) of each inline code span, and of each line inside a fenced block."""
    fenced = False
    for number, line in enumerate(text.splitlines(), 1):
        if line.lstrip().startswith("```"):
            fenced = not fenced
        elif fenced:
            yield number, line.strip()
        else:
            for found in SPAN.finditer(line):
                yield number, found.group(1)


def script_names(skill: Path) -> List[str]:
    """Scripts in skill/scripts that the docs name (`detect.py`), as bare names."""
    present = {path.stem for path in (skill / "scripts").glob("*.py")}
    named = {name for path in doc_files(skill) for _, span in spans(path.read_text(encoding="utf-8"))
             for name in SCRIPT.findall(span)}
    return sorted(named & present)


def run_help(skill: Path, script: str, *words: str) -> subprocess.CompletedProcess:
    return subprocess.run([sys.executable, "-B", str(skill / "scripts" / f"{script}.py"), *words, "--help"],
                          capture_output=True, text=True)


def options_of(output: str) -> Set[str]:
    """The options a `--help` text lists in its option lines (`  --repo REPO   text`), not a flag its prose names."""
    found: Set[str] = set()
    for line in output.splitlines():
        listed = OPTION_LINE.match(line)
        if listed:
            found.update(FLAG.findall(listed.group(1)))
    return found


def subcommands_of(output: str) -> List[str]:
    found = SUBCOMMANDS.search(output)
    return found.group(1).split(",") if found else []


def script_options(skill: Path, script: str) -> Tuple[Set[str], Dict[str, Set[str]]]:
    """(options of the script itself, options of each of its subcommands); raises when --help does not work."""
    base = run_help(skill, script)
    if base.returncode != 0:
        raise AssertionError(f"{script}.py --help exited {base.returncode}: {base.stderr.strip()[:200]}")
    subs = {}
    for name in subcommands_of(base.stdout):
        done = run_help(skill, script, name)
        if done.returncode != 0:
            raise AssertionError(f"{script}.py {name} --help exited {done.returncode}: {done.stderr.strip()[:200]}")
        subs[name] = options_of(done.stdout)
    return options_of(base.stdout), subs


def shipped_check_options(skill: Path) -> Set[str]:
    """Options of the project-written check scripts the skill ships (assets/catalog/**/check.py), from their own --help."""
    found: Set[str] = set()
    for path in sorted((skill / "assets" / "catalog").glob("*/*/check.py")):
        done = subprocess.run([sys.executable, "-B", str(path), "--help"], capture_output=True, text=True)
        if done.returncode != 0:
            raise AssertionError(f"{path.name} --help exited {done.returncode}: {done.stderr.strip()[:200]}")
        found |= options_of(done.stdout)
    return found


def unknown_flags(skill: Path) -> List[str]:
    """One line for each `--flag` in a code span of the docs that the script it belongs to does not accept.

    A span that names scripts is held to them (and to the subcommand it names, when it names one). A span
    that starts with a flag is held to the scripts and the shipped check scripts together. A span for git, ruff and the like is skipped.
    """
    options = {name: script_options(skill, name) for name in script_names(skill)}
    everything = {flag for base, subs in options.values() for flag in base | set().union(*subs.values(), set())}
    everything |= shipped_check_options(skill)  # a span that starts with a flag may be about a copied check script
    problems = []
    for path in doc_files(skill):
        for number, span in spans(path.read_text(encoding="utf-8")):
            flags = FLAG.findall(span)
            if not flags:
                continue
            named = [name for name in SCRIPT.findall(span) if name in options]
            words = set(span.replace("`", " ").split())
            first: Optional[str] = span.split()[0] if span.split() else None
            if named:
                accepted: Set[str] = set()
                for name in named:
                    base, subs = options[name]
                    chosen = [flags_ for sub, flags_ in subs.items() if sub in words]
                    accepted |= base | (set().union(*chosen) if chosen else set().union(*subs.values(), set()))
            elif first in FOREIGN_COMMANDS:
                continue
            elif first is not None and first.startswith("--"):
                accepted = everything
            else:
                continue
            problems += [f"{path.name}:{number}: {flag} is not accepted ({span[:60]})" for flag in flags if flag not in accepted]
    return problems
