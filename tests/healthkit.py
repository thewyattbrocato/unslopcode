"""Shared setup for the instruction-health tests: the real inventory command and oracles that share no code with it.

The oracles ask the operating system and the standard library, not the project: `test -e` for a path, `json` for
the scripts of a package.json, `grep` for the targets of a Makefile and a justfile.
"""
# Assisted-by: Claude Code (agent worker), approved by the project owner
from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path
from typing import Dict, List, Set, Tuple

from helpers import SCRIPTS

MISSING_PATH = "missing_path"
UNKNOWN_COMMAND = "unknown_command"
COPIED_SECTION = "copied_section"
HIDDEN_DIRECTIVE = "hidden_directive"

SAMPLE_MAKEFILE = ".PHONY: test lint\ntest:\n\tpython3 -m unittest\nlint:\n\truff check .\n"
SAMPLE_PACKAGE = json.dumps({"name": "sample", "scripts": {"build": "tsc", "dev": "vite"}}, indent=2) + "\n"
SAMPLE_JUSTFILE = "fmt:\n    ruff format .\n\nship version:\n    echo {{version}}\n"


def run_inventory(root: str, *args: str) -> Tuple[int, dict, str]:
    """The real command line: its exit code, its parsed output and what it wrote to standard error."""
    done = subprocess.run([sys.executable, "-B", str(SCRIPTS / "inventory.py"), root, *args], capture_output=True, text=True)
    return done.returncode, (json.loads(done.stdout) if done.stdout else {}), done.stderr


def health(root: str) -> dict:
    code, out, err = run_inventory(root)
    assert code == 0, err
    return out["instruction_health"]


def items(report: dict) -> List[dict]:
    return report["findings"]["items"]


def found(report: dict) -> Set[Tuple[str, int, str]]:
    return {(item["file"], item["line"], item["check"]) for item in items(report)}


def lines_of(text: str, needle: str) -> List[int]:
    """The 1-based numbers of the lines that hold `needle`, counted by the test itself."""
    return [number for number, line in enumerate(text.split("\n"), 1) if needle in line]


# --- oracles -------------------------------------------------------------------------------------------------------

def os_says_missing(root: str, relative: str) -> bool:
    return subprocess.run(["test", "-e", relative], cwd=root).returncode != 0


def package_scripts(root: str) -> Set[str]:
    with open(Path(root) / "package.json", encoding="utf-8") as handle:
        return set(json.load(handle)["scripts"])


def grep_targets(root: str, name: str) -> Set[str]:
    """Names that start a line and end in a colon, as grep prints them (a Makefile target, a justfile recipe)."""
    done = subprocess.run(["grep", "-E", "-o", "-h", r"^[A-Za-z][A-Za-z0-9_-]*( [^:=]*)?:($|[^=])", name], cwd=root, capture_output=True, text=True)
    return {line.split()[0].rstrip(":") for line in done.stdout.splitlines()}


def mention_is_missing(root: str, kind: str, token: str) -> bool:
    if kind == "path":
        return os_says_missing(root, token)
    if kind == "make":
        return token not in grep_targets(root, "Makefile")
    if kind == "just":
        return token not in grep_targets(root, "justfile")
    return token not in package_scripts(root)


def sample_files(extra: Dict[str, str] = None) -> Dict[str, str]:
    files = {
        "Makefile": SAMPLE_MAKEFILE,
        "package.json": SAMPLE_PACKAGE,
        "justfile": SAMPLE_JUSTFILE,
        "src/app/main.py": "x = 1\n",
        "docs/guide.md": "guide\n",
    }
    files.update(extra or {})
    return files
