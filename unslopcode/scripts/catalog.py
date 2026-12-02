"""The built-in rule catalog: check each entry's shape and run its check on its fixtures.

    catalog.py verify [LANGUAGE ...]

assets/catalog/<language>.yaml holds `language`, `tested_with` (the tool
versions the fixtures last passed with) and `entries`: rules in the ledger's
rule shape (assets/rules.schema.json), with status proposed and origin
built-in. Every source of an entry has a `kind` from the short list in
_evidence.py and a `verified_on` (a day, or the word unverified); an entry with
no source, or a source that is incomplete, fails and is named. An entry's
detection.tests names a fixture directory under assets/catalog/ holding one
match.* and one nomatch.* file. A check passes when
the lines it reports in match.* are exactly the lines ending in a `# hit`
marker and it reports nothing in nomatch.*. A script entry (detection.method
script) names a standard-library check script that declares CHECK_ID = "<id>";
verify runs it as `python -I -B SCRIPT --json FILE` and needs no installed tool. A vulture entry's
detection.ref is its confidence floor and kinds (see _deadcode.py); verify runs vulture on the fixture alone.

verify runs only tools already installed and skips the rest; it installs
nothing. It exits 1 when an entry is malformed or a check fails. With no
LANGUAGE it checks every catalog file that has a `language` key, so the
TypeScript sequences and llm-review.yaml are left to their own tests. Naming
one of those files says `no verifier` and exits 3 when nothing else failed,
so it is never mistaken for a pass.
"""
from __future__ import annotations

import json
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Optional

import _deadcode
import _evidence
import ledger
import miniyaml
from _toolrun import ToolFailure

CATALOG_DIR = Path(__file__).resolve().parents[1] / "assets" / "catalog"
MARKER = re.compile(r"# hit$")
TOP_KEYS = {"language", "tested_with", "entries"}
NAME = re.compile(r"[a-z0-9][a-z0-9-]*")  # a catalog file's name: never a flag, a path or a file name with a dot


class ToolMissing(Exception):
    pass


def _ruff_lines(entry: dict, path: Path, root: Path) -> set:
    command = ["check", "--isolated", "--no-cache", "--exit-zero", "--output-format", "json"]
    found = _run("ruff", [*command, "--select", entry["detection"]["ref"], str(path)])
    return {item["location"]["row"] for item in found}


def _ast_grep_lines(entry: dict, path: Path, root: Path) -> set:
    # ast-grep exits 1 when a rule of severity error has a match; the JSON on stdout is still the full report.
    found = _run("ast-grep", ["scan", "--rule", str(root / entry["detection"]["ref"]), "--json=compact", str(path)], ok=(0, 1))
    return {item["range"]["start"]["line"] + 1 for item in found}


def _script_lines(entry: dict, path: Path, root: Path) -> set:
    script = root / entry["detection"]["ref"]
    done = subprocess.run([sys.executable, "-I", "-B", str(script), "--json", str(path)], capture_output=True, text=True)
    if done.returncode not in (0, 1):  # 0 clean, 1 findings; 2 is inconclusive, so the fixture was not fully checked
        raise RuntimeError(f"{script.name} exited {done.returncode}: {done.stderr.strip()}")
    try:
        return {item["line"] for item in json.loads(done.stdout)["findings"]}
    except (ValueError, KeyError, TypeError):
        raise RuntimeError(f"{script.name} printed output that is not a findings report") from None


def _vulture_lines(entry: dict, path: Path, root: Path) -> set:
    # the same filter detect applies: the entry's confidence floor and kinds, on vulture's own text output
    floor, kinds = _deadcode.parse_vulture_ref([part.strip() for part in entry["detection"]["ref"].split(",")])
    executable = shutil.which("vulture")
    if executable is None:
        raise ToolMissing("vulture")
    with tempfile.TemporaryDirectory() as clean:  # vulture reads pyproject.toml from the working directory; a repo's [tool.vulture] must not change a fixture
        done = subprocess.run([executable, "--min-confidence", str(floor), str(path.resolve())], cwd=clean, capture_output=True, text=True)
    if done.returncode not in (0, 3):  # 0 nothing found, 3 something found
        raise RuntimeError(f"vulture exited {done.returncode}: {done.stderr.strip()}")
    try:
        found = _deadcode.vulture_lines(done.stdout)
    except ToolFailure as error:
        raise RuntimeError(str(error)) from None
    return {line for _, line, message, confidence in found
            if confidence >= floor and (kinds is None or _deadcode.unused_kind(message) in kinds)}


RUNNERS = {"ruff": _ruff_lines, "ast-grep": _ast_grep_lines, "script": _script_lines, "vulture": _vulture_lines}


def _run(tool: str, args: list, ok: tuple = (0,)) -> list:
    executable = shutil.which(tool)
    if executable is None:
        raise ToolMissing(tool)
    result = subprocess.run([executable, *args], capture_output=True, text=True)
    if result.returncode not in ok:
        raise RuntimeError(f"{tool} exited {result.returncode}: {result.stderr.strip()}")
    return json.loads(result.stdout or "[]")


def catalog_path(language: str, root: Path = CATALOG_DIR) -> Path:
    if not NAME.fullmatch(language):
        raise ValueError(f"{language!r} is not a catalog name")
    return root / f"{language}.yaml"


def load(language: str, root: Path = CATALOG_DIR) -> dict:
    return miniyaml.loads(catalog_path(language, root).read_text(encoding="utf-8"))


def marked_lines(path: Path) -> set:
    lines = path.read_text(encoding="utf-8").splitlines()
    return {number for number, line in enumerate(lines, start=1) if MARKER.search(line)}


def fixtures(entry: dict, root: Path) -> tuple:
    """Return (match file, nomatch file) of an entry, or raise ValueError saying what is wrong."""
    folder = root / entry["detection"].get("tests", "")
    if "tests" not in entry["detection"] or not folder.is_dir():
        raise ValueError("detection.tests does not name a fixture directory")
    pair = []
    for stem in ("match", "nomatch"):
        found = sorted(folder.glob(f"{stem}.*"))
        if len(found) != 1:
            raise ValueError(f"{folder.relative_to(root)}: expected one {stem}.* file, found {len(found)}")
        pair.append(found[0])
    return tuple(pair)


def _read(path: Path) -> Optional[str]:
    """The file's text, "" when it is not a file, None when it is not valid UTF-8."""
    try:
        return path.read_text(encoding="utf-8") if path.is_file() else ""
    except UnicodeDecodeError:
        return None


def _entry_problems(entry: dict, language: str, root: Path) -> list:
    problems = []
    if entry["status"] != "proposed" or entry["origin"] != "built-in":
        problems.append("a catalog entry has status proposed and origin built-in")
    if language not in entry["scope"].get("languages", []):
        problems.append(f"scope.languages does not include {language}")
    if not any("url" in source for source in entry["sources"]):
        problems.append("no source has a url")
    problems += _evidence.catalog_source_problems(entry)
    method = entry["detection"]["method"]
    if method not in RUNNERS:
        problems.append(f"detection.method {method!r} has no fixture runner; use one of {sorted(RUNNERS)}")
    if "ref" not in entry["detection"]:
        problems.append("detection.ref is missing")
    elif method == "ast-grep":
        rule_file = root / entry["detection"]["ref"]
        text = _read(rule_file)
        if text is None:
            problems.append(f"detection.ref: {entry['detection']['ref']} is not valid UTF-8")
        elif f"id: {entry['id']}\n" not in text:
            problems.append(f"detection.ref: {rule_file.name} is missing or does not declare id {entry['id']}")
    elif method == "script":
        script = root / entry["detection"]["ref"]
        text = _read(script)
        if text is None:
            problems.append(f"detection.ref: {entry['detection']['ref']} is not valid UTF-8")
        elif f'CHECK_ID = "{entry["id"]}"\n' not in text:
            problems.append(f"detection.ref: {entry['detection']['ref']} is missing or does not declare "
                            f'CHECK_ID = "{entry["id"]}"')
    try:
        match, nomatch = fixtures(entry, root)
    except ValueError as error:
        return problems + [str(error)]
    if not marked_lines(match):
        problems.append(f"{match.name}: no line ends with a `# hit` marker")
    if marked_lines(nomatch):
        problems.append(f"{nomatch.name}: a must-not-match file cannot carry `# hit` markers")
    return problems


def no_verifier(language: str, root: Path = CATALOG_DIR) -> bool:
    """True for a catalog file that is a bare list of entries (the TypeScript and llm-review ones)."""
    try:
        return isinstance(miniyaml.loads(catalog_path(language, root).read_text(encoding="utf-8")), list)
    except (OSError, ValueError, miniyaml.YamlError):  # ValueError: not UTF-8
        return False


def problems(language: str, root: Path = CATALOG_DIR) -> list:
    """Every structural problem in one language's catalog; empty means well formed."""
    path = catalog_path(language, root)
    try:
        text = path.read_text(encoding="utf-8")
        data = miniyaml.loads(text)
    except (OSError, ValueError, miniyaml.YamlError) as error:
        return [f"{path.name}: {error}"]
    if not isinstance(data, dict) or set(data) != TOP_KEYS:
        return [f"{path.name}: top level must have exactly the keys {sorted(TOP_KEYS)}"]
    if data["language"] != language:
        return [f"{path.name}: language is {data['language']!r}, expected {language!r}"]
    if not isinstance(data["entries"], list) or not data["entries"]:
        return [f"{path.name}: entries must be a non-empty list"]
    found = [f"{path.name}: {error}" for error in ledger.validate({**ledger.empty_ledger(), "rules": data["entries"]})]
    if found:
        return found
    if miniyaml.dumps(data) != text:
        found.append(f"{path.name}: not in canonical form; rewrite it with miniyaml.dumps")
    for entry in data["entries"]:
        found += [f"{entry['id']}: {problem}" for problem in _entry_problems(entry, language, root)]
    return found


def verify_entry(entry: dict, root: Path = CATALOG_DIR) -> tuple:
    """Run one entry's check on its fixtures; return (outcome, detail), outcome ok, fail or skip."""
    match, nomatch = fixtures(entry, root)
    runner = RUNNERS[entry["detection"]["method"]]
    try:
        reported = runner(entry, match, root)
        stray = runner(entry, nomatch, root)
    except ToolMissing as missing:
        return "skip", f"{missing} is not installed"
    except (RuntimeError, ValueError) as error:
        return "fail", str(error)
    expected = marked_lines(match)
    if reported != expected:
        return "fail", f"{match.name}: expected lines {sorted(expected)}, reported {sorted(reported)}"
    if stray:
        return "fail", f"{nomatch.name}: reported lines {sorted(stray)}, expected none"
    return "ok", f"{len(expected)} must-match lines reported, nomatch clean"


def verify(language: str, root: Path = CATALOG_DIR) -> list:
    """Return (entry id, outcome, detail) for every entry; malformed catalogs fail as a whole."""
    found = problems(language, root)
    if found:
        return [(language, "fail", problem) for problem in found]
    return [(entry["id"], *verify_entry(entry, root)) for entry in load(language, root)["entries"]]


def languages(root: Path = CATALOG_DIR) -> list:
    """The catalog files verify checks by default: those whose top level has a `language` key."""
    found = []
    for path in sorted(root.glob("*.yaml")):
        try:
            data = miniyaml.loads(path.read_text(encoding="utf-8"))
        except (OSError, miniyaml.YamlError):
            found.append(path.stem)  # unreadable: keep it, so verify reports the error
            continue
        if isinstance(data, dict) and "language" in data:
            found.append(path.stem)
    return found


def main(argv: list) -> int:
    if argv and argv[0] in ("-h", "--help"):
        print("usage: " + __doc__.split("\n\n")[1].strip() + "\n\n" + __doc__.split("\n\n")[2].strip())
        return 0
    if not argv or argv[0] != "verify":
        print("usage: " + __doc__.split("\n\n")[1].strip(), file=sys.stderr)
        return 2
    languages_to_check = argv[1:] or languages()
    for language in languages_to_check:
        if not NAME.fullmatch(language):
            print(f"catalog.py: {language!r} is not a catalog name: lowercase letters, digits and hyphens, "
                  "starting with a letter or a digit", file=sys.stderr)
            return 2
    failed = unverified = False
    for language in languages_to_check:
        if no_verifier(language):
            print(f"{language}: no verifier (an entry list, not a language catalog; its own tests in tests/ cover it)")
            unverified = True
            continue
        for rule_id, outcome, detail in verify(language):
            print(f"{outcome:<4} {rule_id}: {detail}")
            failed = failed or outcome == "fail"
    return 1 if failed else 3 if unverified else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
