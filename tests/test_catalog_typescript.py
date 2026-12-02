"""The TypeScript/JavaScript catalog: every entry is a valid ledger rule, and its
check hits exactly the lines marked HIT in its must-match fixtures and nothing
in its must-not-match fixtures. typescript.yaml is what detect.py reads, knip entries included.

The tool runs need ast-grep, eslint and knip. They are found on PATH, or in the
directory named by the CATALOG_TOOLS environment variable (for example a
node_modules/.bin). A missing tool skips its runs; it never fails them.
"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from helpers import SKILL
import toolskip

import detect
import ledger
import miniyaml

CATALOG = SKILL / "assets" / "catalog"
CATALOG_FILES = (CATALOG / "typescript.yaml",)
MARKER = re.compile(r"(//|/\*).*\bHIT\b")
AST_GREP_LANGUAGE = detect.AST_GREP_LANGUAGE  # the table detect.py itself uses, so the two cannot drift


def entries() -> list:
    return [entry for path in CATALOG_FILES for entry in miniyaml.loads(path.read_text(encoding="utf-8"))]


def find_tool(*names):
    extra = os.environ.get("CATALOG_TOOLS")
    for name in names:
        found = shutil.which(name, path=extra) if extra else None
        found = found or shutil.which(name)
        if found:
            return found
    return None


def fixtures(entry: dict, kind: str) -> list:
    folder = CATALOG / entry["detection"]["tests"]
    return sorted(path for path in folder.iterdir() if path.name.split(".")[0] == kind)


def marked_lines(path: Path) -> set:
    files = sorted(path.rglob("*")) if path.is_dir() else [path]
    return {
        (file.relative_to(path).as_posix() if path.is_dir() else "", number)
        for file in files if file.is_file()
        for number, line in enumerate(file.read_text(encoding="utf-8").splitlines(), 1)
        if MARKER.search(line)
    }


def run_json(command: list, cwd: Path):
    result = subprocess.run(command, cwd=cwd, capture_output=True, text=True, timeout=120)
    if not result.stdout.strip():
        raise AssertionError(f"{command[0]} printed nothing; stderr: {result.stderr[-500:]}")
    return json.loads(result.stdout)


# Assisted-by: Claude Code (agent worker), approved by the project owner
def ast_grep_hits(tool: str, entry: dict, path: Path) -> set:
    # the same run detect.py makes: the rule file as shipped, once per ast-grep language of the entry's scope.languages
    found = detect.ast_grep_scan(tool, str(path.parent), str(CATALOG / entry["detection"]["ref"]), path.name, 120,
                                 detect.parse_scope(entry, entry["id"]))
    return {("", line) for _, line, rule_id in found if rule_id == entry["id"]}


def eslint_hits(tool: str, entry: dict, path: Path) -> set:
    names = detect.split_refs(entry["detection"]["ref"])
    command = [tool, "--no-config-lookup", "--format", "json", path.name]
    for name in names:
        command[2:2] = ["--rule", f"{name}: error"]
    reports = run_json(command, path.parent)
    hits = set()
    for message in reports[0]["messages"]:
        if message.get("ruleId") not in names:
            raise AssertionError(f"{path.name}: eslint: {message['message']}")
        hits.add(("", message["line"]))
    return hits


def knip_hits(tool: str, entry: dict, path: Path) -> set:
    with tempfile.TemporaryDirectory() as scratch:
        project = Path(scratch) / "project"
        shutil.copytree(path, project)
        command = [tool, "--no-progress", "--no-gitignore", "--reporter", "json", *entry["detection"]["ref"].split()]
        report = run_json(command, project)
    hits = set()
    for issue in report["issues"]:
        for issue_type in entry["detection"]["ref"].split()[-1].split(","):
            for item in issue.get(issue_type, []):
                hits.add((issue["file"], item.get("line", 1)))  # an unused file has no line
    return hits


# Assisted-by: Claude Code (agent worker), approved by the project owner
def script_hits(tool: str, entry: dict, path: Path) -> set:
    # a project-written Node check, run as a plain `node` command on the fixture: the contract's own report, findings only
    script = CATALOG / entry["detection"]["ref"]
    done = subprocess.run([tool, str(script), "--json", path.name], cwd=path.parent, capture_output=True, text=True, timeout=120)
    if done.returncode not in (0, 1):  # 2 is inconclusive: the fixture was not fully checked
        raise AssertionError(f"{script.name} exited {done.returncode}: {done.stderr[-500:]}")
    return {("", item["line"]) for item in json.loads(done.stdout)["findings"]}


RUNNERS = {
    "ast-grep": (("ast-grep", "sg"), ast_grep_hits),
    "eslint": (("eslint",), eslint_hits),
    "knip": (("knip",), knip_hits),
    "script": (("node",), script_hits),
}


class CatalogData(unittest.TestCase):
    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_entries_are_valid_proposed_rules(self):
        data = ledger.empty_ledger()
        data["rules"] = entries()
        self.assertEqual(ledger.validate(data), [])
        self.assertTrue(10 <= len(data["rules"]) <= 25)
        for entry in data["rules"]:
            with self.subTest(entry["id"]):
                self.assertTrue(entry["id"].startswith("ts-"))
                self.assertEqual(entry["status"], "proposed")
                self.assertEqual(entry["origin"], "built-in")
                self.assertNotIn("decision", entry)
                self.assertIn(entry["detection"]["method"], RUNNERS)
                self.assertTrue(any("url" in source for source in entry["sources"]))

    def test_detect_accepts_the_main_catalog(self):
        checks = detect.load_checks([str(CATALOG_FILES[0])])
        self.assertEqual([check["id"] for check in checks], [entry["id"] for entry in entries()])
        self.assertIn("knip", detect.TOOLS)  # every entry, the knip ones too, is one detect.py runs

    def test_every_entry_has_marked_match_and_nomatch_fixtures(self):
        for entry in entries():
            with self.subTest(entry["id"]):
                matches, clean = fixtures(entry, "match"), fixtures(entry, "nomatch")
                self.assertTrue(matches and clean)
                for path in matches:
                    self.assertTrue(marked_lines(path), f"{path.name} marks no HIT line")
                for path in clean:
                    self.assertFalse(marked_lines(path), f"{path.name} must not mark HIT lines")

    def test_ast_grep_rule_files_match_their_entry(self):
        for entry in entries():
            if entry["detection"]["method"] != "ast-grep":
                continue
            with self.subTest(entry["id"]):
                rule = miniyaml.loads((CATALOG / entry["detection"]["ref"]).read_text(encoding="utf-8"))
                self.assertEqual(rule["id"], entry["id"])
                self.assertIn(rule["language"], AST_GREP_LANGUAGE.values())


class CatalogChecks(unittest.TestCase):
    """Runs each check on its fixtures; hits must equal the HIT-marked lines."""

    def test_checks_hit_exactly_the_marked_lines(self):
        missing = set()
        for entry in entries():
            method = entry["detection"]["method"]
            names, runner = RUNNERS[method]
            tool = find_tool(*names)
            if tool is None:
                missing.add(names[0])  # the tool's own name: a script entry is run by node
                continue
            for path in fixtures(entry, "match") + fixtures(entry, "nomatch"):
                with self.subTest(entry["id"], fixture=path.name):
                    self.assertEqual(runner(tool, entry, path), marked_lines(path))
        if missing:  # the checks that had a tool ran above; the rest did not, and this run says so
            self.skipTest(toolskip.reason(*sorted(missing)))


# Assisted-by: Claude Code (agent worker), approved by the project owner
def tsx_pair_entries() -> list:
    """Entries a Tsx run can report on: an ast-grep rule that declares typescript and whose paths reach .tsx."""
    return [e for e in entries() if e["detection"]["method"] == "ast-grep"
            and "typescript" in e["scope"]["languages"] and "**/*.tsx" in e["scope"]["paths"]]


def ast_grep_matches(tool: str, folder: Path, name: str, language: str, pattern: str) -> list:
    """The matches of `pattern` in a fixture read as `language`. The text goes in on stdin: given a path, `--lang ts` skips a
    `.tsx` file by its extension and reports nothing, which would make a "the TypeScript grammar finds none" check vacuous."""
    done = subprocess.run([tool, "run", "--lang", language, "--pattern", pattern, "--json=compact", "--stdin"],
                          input=(folder / name).read_text(encoding="utf-8"), capture_output=True, text=True, timeout=120)
    done.check_returncode()
    return json.loads(done.stdout or "[]")


# Assisted-by: Claude Code (agent worker), approved by the project owner
class TsxFixtures(unittest.TestCase):
    """Agent-written: an ast-grep entry that reaches .tsx is checked on a .tsx pair, run in the Tsx grammar."""

    def test_a_typescript_entry_reaching_tsx_has_a_tsx_pair_with_jsx_in_it(self):
        tool = find_tool("ast-grep", "sg")
        if tool is None:
            self.skipTest(toolskip.reason("ast-grep"))
        pairs = [e for e in tsx_pair_entries() if (CATALOG / e["detection"]["tests"] / "match.tsx").is_file()]
        self.assertTrue(pairs, "no entry that reaches .tsx has a match.tsx fixture")
        for entry in pairs:
            folder = CATALOG / entry["detection"]["tests"]
            for kind in ("match", "nomatch"):
                with self.subTest(entry["id"], fixture=f"{kind}.tsx"):
                    self.assertTrue((folder / f"{kind}.tsx").is_file())
                    # independent of the rule under test: the file holds a JSX element only the Tsx grammar reads
                    element = "<$T>$$$</$T>"
                    self.assertTrue(ast_grep_matches(tool, folder, f"{kind}.tsx", "tsx", element), "the Tsx grammar finds no JSX element")
                    self.assertTrue(ast_grep_matches(tool, folder, f"{kind}.tsx", "ts", "$A"), "the TypeScript run did not read the file")
                    self.assertEqual(ast_grep_matches(tool, folder, f"{kind}.tsx", "ts", element), [], "the TypeScript grammar reads an element")


if __name__ == "__main__":
    unittest.main()
