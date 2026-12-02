"""Generate docs/TESTING.md from the recorded results in docs/results/.

    gen_testing.py [--root DIR] [--stdout | --check]

Reads DIR/docs/results/results.json (written by record_testing.py from real command runs),
audit.json (the citation audit, recorded by hand because it needs a reader and the network) and
defects.json (the defects found by running the skill on its own repository, one row each, with
the change that closed it or a marked pending row). The default writes DIR/docs/TESTING.md.
--stdout prints the page and writes nothing. --check prints nothing and exits 1 when the committed
page differs from what this script generates, which is what the regeneration test runs.

Exit 2 when an input is missing, malformed, inconsistent or carries an absolute path.
Python standard library only; no network.
"""
from __future__ import annotations

import argparse
import difflib
import json
import os
import re
import sys
import tempfile
from pathlib import Path

ABSOLUTE_PATH = re.compile(
    r"(?<![\w.:/~])/(?:Users|home|private|tmp|var|root|mnt|Volumes|Library|opt|etc|usr|bin|sbin|Applications|System|srv|nix|snap"
    r"|proc|dev|run|media|Network|builds|workspace|github|app|data)\b(?:/\S*)?"
    r"|(?<![\w])~/\S+|[A-Za-z]:\\Users\\|file:///|\\\\[\w.$-]+\\")
OUTCOMES = ("killed", "survived", "not-applied")
SEVERITIES = ("high", "medium", "low")
# The one public sentence about the development measurement; the owner may change it here and nowhere else.
DEVELOPMENT_MEASUREMENT = "A detector-only development measurement exists and is not a finding."


class Refuse(Exception):
    pass


def load(root: Path, name: str):
    path = root / "docs" / "results" / name
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except OSError:
        raise Refuse(f"docs/results/{name}: cannot read it; run record_testing.py (results.json) or restore the file")
    except ValueError as error:
        raise Refuse(f"docs/results/{name}: not valid JSON: {error}")


def strings(value):
    if isinstance(value, str):
        yield value
    elif isinstance(value, dict):
        for item in value.values():
            yield from strings(item)
    elif isinstance(value, list):
        for item in value:
            yield from strings(item)


def need(condition: bool, message: str) -> None:
    if not condition:
        raise Refuse(message)


def check_results(results: dict) -> None:
    need(results.get("schema") == 1, "results.json: schema must be 1")
    for key in ("recorded", "tools", "make_check", "floor", "fixtures", "mutation"):
        need(key in results, f"results.json: missing {key!r}")
    for mutant in results["mutation"].get("mutants", []):
        need(mutant.get("outcome") in OUTCOMES, f"results.json: mutant {mutant.get('id')}: outcome must be one of {OUTCOMES}")
        need(bool(mutant.get("description")), f"results.json: mutant {mutant.get('id')} has no description")
    for fixture in results["fixtures"]:
        if fixture["status"] == "run":
            need(bool(fixture["files"]), f"results.json: fixture row {fixture['id']} says run but lists no files")
        else:
            need(fixture["status"] == "not run" and bool(fixture.get("reason")),
                 f"results.json: fixture row {fixture['id']} must say run, or 'not run' with a reason")
    for key, run in results["make_check"].items():
        check_shards(run, f"make_check.{key}")
    need(results["floor"].get("status") in ("run", "not run"), "results.json: floor.status must be run or not run")
    for run in results["floor"].get("runs", []):
        check_shards(run, f"floor run {run.get('label')}")
    if results["floor"]["status"] == "not run":
        need(bool(results["floor"].get("reason")), "results.json: a floor run that was not run needs a reason")


def check_shards(run, where: str) -> None:
    """A run that was sharded says how many shards, as a whole number above one; a run that was not says nothing."""
    if isinstance(run, dict) and "shards" in run:
        need(type(run["shards"]) is int and run["shards"] > 1, f"results.json: {where}: shards must be a whole number above 1")


def check_closed(row: dict, where: str) -> None:
    if row.get("status") == "closed":
        for field in ("commit", "change"):
            need(bool(row.get(field)), f"{where}: a closed row needs {field}")
    else:
        need(row.get("status") == "pending", f"{where}: status must be pending or closed")


def check_audit(audit: dict) -> None:
    verdicts = audit["verdicts"]
    need(audit["pairs"] > 0, "audit.json: pairs must be more than zero")
    need(sum(verdicts.values()) == audit["pairs"], "audit.json: the verdicts do not add up to the pairs")
    again = audit.get("reaudit")
    if again:
        total = sum(again[key] for key in ("supports_own_rule", "supports_side_fact", "partial", "does_not_support", "unreachable"))
        need(total == again["pairs"], "audit.json: the reaudit counts do not add up to its pairs")
    wrong = verdicts["partial"] + verdicts["does_not_support"] + verdicts["unreachable"]
    need(len(audit["misses"]) == wrong, "audit.json: misses must list every pair that is not a clean support")
    for row in audit["misses"] + audit["unsourced"]:
        check_closed(row, f"audit.json: {row['entry']}")


def check_defects(defects: list) -> None:
    ids = [row["id"] for row in defects]
    need(len(ids) == len(set(ids)), "defects.json: ids must be unique")
    for row in defects:
        need(row.get("severity") in SEVERITIES, f"defects.json: {row['id']}: severity must be one of {SEVERITIES}")
        check_closed(row, f"defects.json: {row['id']}")


def check_survivors(results: dict, defects: list) -> None:
    """Every surviving mutant is a test gap, so it must have a row that names it."""
    named = {row.get("mutant") for row in defects}
    for mutant in results["mutation"].get("mutants", []):
        need(mutant["outcome"] != "survived" or mutant["id"] in named,
             f"defects.json: the surviving mutant {mutant['id']} has no test-gap row naming it (field mutant)")


def refuse_paths(*documents) -> None:
    for document in documents:
        for text in strings(document):
            found = ABSOLUTE_PATH.search(text)
            need(found is None, f"an absolute path in the recorded data ({found.group()[:40]}...); record relative names only"
                 if found else "")


def cell(text) -> str:
    return str(text).replace("|", "\\|").replace("\n", " ")


def table(header: list, rows: list) -> list:
    lines = ["| " + " | ".join(header) + " |", "|" + "|".join("---" for _ in header) + "|"]
    return lines + ["| " + " | ".join(cell(item) for item in row) + " |" for row in rows]


def count_text(tests: dict) -> list:
    return [tests["ran"], tests["skipped"], tests["failures"], tests["errors"]]


def lines_text(lines: list) -> str:
    def natural(line):  # 6 before 11, and "12:3" before "12:10"
        return [int(part) if part.isdigit() else 0 for part in re.split(r"(\d+)", str(line))] + [str(line)]

    return ", ".join(str(line) for line in sorted(lines, key=natural)) or "none"


def result_text(run: dict) -> str:
    return "passed" if run["exit_code"] == 0 else f"FAILED (exit {run['exit_code']})"


def shards_text(run: dict) -> str:
    """The Result cell: passed or FAILED, and in plain words how the run was split when it was split into shards."""
    text = result_text(run)
    return f"{text} (run in {run['shards']} parallel shards, separate temporary folders)" if "shards" in run else text


def intro(results: dict) -> list:
    return [
        "# Testing",
        "",
        "Reproduce the test, fixture, mutation and Python 3.10 results with one command: `python3 scripts/record_testing.py`.",
        "The citation audit and the defect rows are recorded by hand and are not part of that command.",
        "",
        "This page is generated. Do not edit it by hand. `python3 scripts/gen_testing.py` rebuilds it from the",
        "recorded results in `docs/results/`, and a test fails when the committed page differs from what the",
        "generator prints. The numbers below are what the commands printed on the date in the first",
        "table, on one machine. They are evidence that those commands passed there, nothing more.",
        "The recorder refuses a tree with uncommitted changes, so the results describe a tree that matched a commit; the page names no commit, so a reader is never sent to one that this history does not hold.",
        "",
        "## How the one command works",
        "",
        "`record_testing.py` runs the real commands: `make check` without and with the analysis tools on `PATH`,",
        "each fixture of every rule that has a runnable check, a planted-mutant run, and the unit tests under an",
        "interpreter of the lowest supported Python. It writes `docs/results/results.json` and then regenerates",
        "this page. It needs Python 3.10 or newer, `make` and `git`. `--tools-dir DIR` names a folder holding the",
        "`ruff`, `ast-grep`, `eslint`, `vulture` and `knip` executables, which go on `PATH` for the run only; nothing is installed and",
        "nothing uses the network. `--floor-python PATH` names a Python 3.10 interpreter for the floor run. Without a tool",
        "or an interpreter, its rows say `not run` instead of passing. The slow part is the test suite, which runs many",
        "times over; expect an hour or more. `--jobs 1` runs one mutant at a time, for a busy machine.",
        "",
        "To check this page against the record without running anything: `python3 scripts/gen_testing.py --check`.",
        "",
        "## What was recorded",
        "",
    ] + table(["Item", "Value"], [
        ["Date (UTC)", results["recorded"]["date"]],
        ["Tree", "a tree with no uncommitted change (the recorder refuses any other)"],
        ["Python for the main runs", results["recorded"]["interpreter"]],
        ["System", results["recorded"]["system"]],
    ] + [[name, ("version " + version) if version else "not installed"] for name, version in sorted(results["tools"].items())]) + [""]


LABELS = {"without_tools": "no analysis tool on PATH", "with_tools": "analysis tools on PATH"}


def tests_section(results: dict) -> list:
    rows = []
    for key, label in LABELS.items():
        run = results["make_check"][key]
        if run.get("status") == "not run":
            rows.append([label, "`make check`", f"not run: {run['reason']}", "-", "-", "-", "-", "-", "-"])
            continue
        rows.append([run["label"], f"`{run['command']}`", shards_text(run), *count_text(run["tests"]),
                     run.get("selfcheck", "-"), run["seconds"]])
    out = [
        "## Unit and behavioural tests",
        "",
        "`make check` runs the Agent Skills validator, the unit tests, the repository's own check",
        "(`selfcheck.py`: name, file size, no-network imports, the budget of `SKILL.md`, catalog completeness, the",
        "book-text guard and prose hygiene) and the site check (the generated `site/` is byte for byte what the",
        "build writes). Most tests run a script as a command, on temporary copies of the",
        "repository or on small repositories built for the test; the others import a script and call its functions",
        "directly. Each compares what comes out with an expected value that does not come from the code under test.",
        "The rule in [CONTRIBUTING.md](../CONTRIBUTING.md#write-tests-that-can-fail) is that a test which only reads",
        "source text is not accepted. A skipped test is not a pass: tests that need an analysis tool skip when it is not on `PATH`, which is",
        "why the two rows differ.",
        "",
    ] + table(["Run", "Command", "Result", "Ran", "Skipped", "Failures", "Errors", "Self-check", "Seconds"], rows)
    return out + [""]


def fixtures_section(results: dict) -> list:
    if not results["fixtures"]:
        return ["## Real-tool fixture reproduction", "", "Not run: no fixture run is recorded.", ""]
    rows, ran, missing, mismatched = [], 0, 0, 0
    for fixture in results["fixtures"]:
        if fixture["status"] != "run":
            missing += 1
            rows.append([fixture["id"], "-", fixture["tool"], "-", "-", f"not run: {fixture['reason']}"])
            continue
        ran += 1
        for file in fixture["files"]:
            same = sorted(map(str, file["marked"])) == sorted(map(str, file["reported"]))
            mismatched += 0 if same else 1
            rows.append([fixture["id"], file["name"], fixture["tool"], lines_text(file["marked"]),
                         lines_text(file["reported"]), "ok" if same else "MISMATCH"])
    notes = [f"- {name}: not installed, so its rules were not run" for name, version in sorted(results["tools"].items())
             if not version]
    versions = ", ".join(f"{name} {version}" for name, version in sorted(results["tools"].items()) if version)
    return [
        "## Real-tool fixture reproduction",
        "",
        "Each rule with a runnable check has a must-match fixture, where every line marked as a hit must be",
        "reported, and a must-not-match fixture, where nothing may be reported. The table lists the lines marked",
        "in the fixture against the lines the real tool reported when run on it. It ran with " + (versions or "no tool") + ".",
        f"{ran} rules ran, {missing} did not run, {mismatched} fixture files did not match.",
        "",
        *notes,
        *([""] if notes else []),
        "The model-judged entries have no tool to run, so nothing in this section shows that a model judges them",
        "correctly.",
        "",
    ] + table(["Rule", "Fixture", "Tool", "Marked lines", "Reported lines", "Result"], rows) + [""]


def group_text(name: str, mutants: list) -> str:
    count = {outcome: sum(1 for m in mutants if m["outcome"] == outcome) for outcome in OUTCOMES}
    text = f"{name}: {len(mutants)} planted, {count['killed']} killed, {count['survived']} survived"
    return text + (f", {count['not-applied']} not applied" if count["not-applied"] else "") + "."


def mutation_section(results: dict) -> list:
    if results["mutation"].get("status") == "not run":
        return ["## Mutation run", "", f"Not run: {results['mutation']['reason']}.", "", "## Surviving mutants", "",
                "None recorded: no mutation run is recorded, so this is not a claim that none survive.", ""]
    mutants = results["mutation"]["mutants"]
    skill = [m for m in mutants if m["file"].startswith("<skill>/")]
    repository = [m for m in mutants if not m["file"].startswith("<skill>/")]
    rows = [[m["id"], f"`{m['file']}`", m["description"], m["outcome"].replace("-", " "), m["killed_by"] or "-"]
            for m in mutants]
    whole = results["mutation"]["full_suite_on_survivors"]
    out = [
        "## Mutation run",
        "",
        "A mutant is one small change planted in a copy of the repository, such as a limit changed or a",
        "comparison reversed. It is killed when a test that passes on the unchanged copy fails on the changed one.",
        "Each mutant names the test modules asked first" + ("; a survivor is then run against the whole suite." if whole else "."),
        "The mutants were written by the authors, so this measures how well the tests notice the changes the authors thought of, not every change.",
        "Mutants in the skill's own scripts and mutants in the scripts that record and generate this page (`scripts/`) are counted",
        "apart: the second kind were written with the tests that kill them, which says less.",
        "",
        group_text("Skill scripts", skill) if skill else "Skill scripts: none planted.",
        "",
        group_text("Repository scripts", repository) if repository else "Repository scripts: none planted.",
        "",
    ] + table(["Id", "File", "Change", "Outcome", "Killed by"], rows) + [""]
    for again in results["mutation"].get("rerun", []):
        out += [f"After this record, planted change {again['id']} was repaired (its planted text had gone stale, so it did not apply) and run alone "
                f"with the same command: {again['outcome']}" + (f" by {again['killed_by']}" if again.get("killed_by") else "")
                + ". The table above shows the full pass as it was run; that pass was not repeated.", ""]
    left = [m for m in mutants if m["outcome"] != "killed"]
    out += ["## Surviving mutants", ""]
    if not left:
        out += ["None survived."]
    else:
        out += ["Each of these changes left every test green, or could not be applied, so a test is missing or the change",
                "makes no difference to behaviour. A mutant that survived has a test-gap row in the defects table below; one that",
                "could not be applied needs none:", ""]
        out += [f"- {m['id']} (`{m['file']}`): {m['description']}"
                + (" Not applied: the text to change was not found exactly once." if m["outcome"] == "not-applied" else "")
                for m in left]
    return out + [""]


def floor_section(results: dict) -> list:
    floor = results["floor"]
    out = ["## Python 3.10 floor run", ""]
    if floor["status"] == "run" and not floor["version"].startswith("3.10."):
        # a run on another version says nothing about the floor, whatever it was called when it was recorded
        floor = {"status": "not run", "reason": f"the recorded run used Python {floor['version']}, which is not Python 3.10; record it again"}
    if floor["status"] != "run":
        return out + [f"Not run: {floor['reason']}.", "",
                      "The README says Python 3.10 or newer. Until this section shows a run, that is a claim without a run behind it.", ""]
    rows = [[run["label"], f"`{run['command']}`", shards_text(run), *(count_text(run["tests"]) if "tests" in run else ["-"] * 4)]
            for run in floor["runs"]]
    return out + [
        f"Python {floor['version']} ({floor['source']}) ran the same commands:", "",
    ] + table(["Run", "Command", "Result", "Ran", "Skipped", "Failures", "Errors"], rows) + [""]


def status_text(row: dict) -> str:
    if row["status"] == "closed":
        return f"closed: {row['change']}"
    return "**pending** (generated row: no closing change recorded yet)"


def plural(count: int, many: str, one: str) -> str:
    return one if count == 1 else many


def audit_section(audit: dict, catalog: dict) -> list:
    verdicts, pairs = audit["verdicts"], audit["pairs"]
    again = audit.get("reaudit")
    out = [
        "## Citation audit",
        "",
        "Every rule in the catalog cites public sources. Each (rule, source URL) pair was opened and read, and judged",
        "on whether the page backs what the rule attributes to it. This was done once, "
        f"{audit['audited']}, on the catalog as it stood then, by agents reading the page text.",
        "A person did not repeat it. It needs a reader and the network, so it is recorded data and no command here re-runs it.",
        "",
        f"All {pairs} pairs across {audit['entries']} rules were read, not a sample. {verdicts['supports']} of {pairs} pairs support their claim "
        f"({100 * verdicts['supports'] / pairs:.1f}%), "
        f"{verdicts['partial']} support it only in part, {verdicts['does_not_support']} "
        f"{plural(verdicts['does_not_support'], 'do not support it', 'does not support it')}, "
        f"{verdicts['unreachable']} could not be opened. The figure is the readers' judgement of every pair, so a different reader may differ.",
        "",
    ]
    if catalog:
        out += [f"The catalog when these results were recorded held {catalog['entries']} rules and {catalog['source_pairs']} (rule, source) pairs; "
                "the audit above read the pairs of the catalog as it stood on the dates it names.", ""]
    if again:
        out += [
            f"After a later change to the catalog, {again['pairs']} pairs across {again['entries']} rules were read "
            f"again, by an agent and not by a person: {again['supports_own_rule']} back the rule itself and {again['supports_side_fact']} back a side fact, a premise or an analogue, "
            f"each labelled as such in its entry, {again['partial']} support in part, {again['does_not_support']} do not support, "
            f"{again['unreachable']} could not be opened. Scope: {again['scope']}.",
            "",
        ]
    out += [
        "Some of the supporting pairs carry a qualifier: the page backs a side fact, or the rule says more than the page.",
        "The two halves of the audit counted those differently, so no combined figure is given:",
        "",
    ] + table(["Half", "Supporting pairs", "With no qualifier", "What counted as a qualifier"],
              [[q["half"], q["supports"], q["without_qualifier"], q["definition"]] for q in audit["qualified"]]) + [
        "",
        "### Every miss, by rule",
        "",
    ] + table(["Rule", "Verdict", "What is wrong", "Status"],
              [[m["entry"], m["verdict"], m["what"], status_text(m)] for m in audit["misses"]]) + [
        "",
        "### Rules that state a figure no cited page carries",
        "",
    ] + table(["Rule", "What is wrong", "Status"], [[m["entry"], m["what"], status_text(m)] for m in audit["unsourced"]]) + [
        "",
        "### Rules whose core instruction no cited source states",
        "",
        "Every cited page was checked for what it says, and the pair verdicts above stand. These rules also give",
        "an instruction that is the rule's own advice and not a claim any page makes:",
        "",
    ] + table(["Rule", "What is not on any page"], [[m["entry"], m["what"]] for m in audit["instruction_unsourced"]]) + [""]
    return out


def defects_section(defects: list) -> list:
    rows = [[d["id"], d["class"], d["severity"], d["title"], d["reproduction"], status_text(d)] for d in defects]
    return [
        "## Self-run defects",
        "",
        "The skill was run on its own repository, and each defect or test gap found in this repository is one row, with how to",
        "see it fail and the change that closed it. A row without a closing change is marked pending and is generated",
        "that way: closing a defect is an edit of its row in `docs/results/defects.json` followed by",
        "`python3 scripts/gen_testing.py`. The classes are detection (what the tool reports or hides), workflow",
        "(what the skill tells the agent to run), gates (checks that pass when they should not), command line",
        "(rough edges when a command is misused), adoption (the skill on a repository that uses it) and test gap",
        "(a planted change no test noticed).",
        "",
    ] + table(["Id", "Class", "Severity", "Defect", "How it fails", "Status"], rows) + [""]


def not_proven_section() -> list:
    return [
        "## Not proven",
        "",
        "No effectiveness evaluation has been run on any model. Nothing on this page, or anywhere in this",
        "repository, shows that the skill makes a coding agent produce better, cleaner or faster work. The",
        "evaluation that could show it is a separate project and has not been run, and no pilot result exists yet to link here.",
        "",
        DEVELOPMENT_MEASUREMENT,
        "",
        "Also not proven:",
        "",
        "- That a rule is a good idea. The fixture runs show a check reports what its fixture marks and nothing in the",
        "  clean fixture. The citation audit shows what pages say. The evidence grades are the project's own labels.",
        "  The false-positive spot check covers only some Python rules and no TypeScript rule.",
        "- That the mutation run finds every gap. Its mutants are the authors' own, in the skill's scripts and in the repository's own `scripts/`, and the two kinds are counted apart.",
        "- That every rule has a check that runs. The model-judged rules have fixtures that no tool runs, and a rule whose tool is not installed",
        "  is recorded as not run.",
        "- That the recorder as a whole is tested: its pieces have tests, but which command runs when, and what it writes, is exercised only",
        "  by recording.",
        "- That the checks work on code unlike the fixtures, or that the no-network rule holds at run time: it is",
        "  enforced by scanning imports, not by watching the process.",
        "- That the skill runs on any other machine, system or Python than the ones recorded above.",
        "",
    ]


def maintaining_section() -> list:
    return [
        "## Changing this page",
        "",
        "- New results: run `python3 scripts/record_testing.py`; it rewrites `docs/results/results.json` and this page.",
        "- A defect closed or found: edit its row in `docs/results/defects.json`, then run `python3 scripts/gen_testing.py`.",
        "- A citation miss closed: edit its row in `docs/results/audit.json`, then run the same command.",
        "- The mutants are listed in `scripts/mutants.json`; a new one is a new entry there and a new recording.",
        "",
    ]


def render(root: Path) -> str:
    results, audit, defects = load(root, "results.json"), load(root, "audit.json"), load(root, "defects.json")
    refuse_paths(results, audit, defects)
    try:
        need(isinstance(results, dict) and isinstance(audit, dict) and isinstance(defects, list),
             "results.json and audit.json must be objects and defects.json a list")
        check_results(results)
        check_audit(audit)
        check_defects(defects)
        check_survivors(results, defects)
        sections = [intro(results), tests_section(results), fixtures_section(results), mutation_section(results),
                    floor_section(results), audit_section(audit, results.get("catalog")), defects_section(defects), not_proven_section(),
                    maintaining_section()]
    except (KeyError, TypeError, AttributeError, ValueError, IndexError) as error:
        raise Refuse(f"a recorded file is missing a field or has the wrong shape ({error!r})")
    return "\n".join(line for section in sections for line in section).rstrip("\n") + "\n"


def main(argv: list) -> int:
    parser = argparse.ArgumentParser(description="Generate docs/TESTING.md from docs/results/.")
    parser.add_argument("--root", default=str(Path(__file__).resolve().parents[1]))
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--stdout", action="store_true", help="print the page, write nothing")
    mode.add_argument("--check", action="store_true", help="exit 1 when the committed page differs")
    args = parser.parse_args(argv)
    root = Path(args.root)
    try:
        page = render(root)
    except Refuse as error:
        print(f"gen_testing: {error}", file=sys.stderr)
        return 2
    target = root / "docs" / "TESTING.md"
    if args.stdout:
        sys.stdout.write(page)
        return 0
    if args.check:
        try:
            current = target.read_text(encoding="utf-8") if target.is_file() else ""
        except (OSError, UnicodeDecodeError):
            current = ""  # a page that cannot be read as text is not the generated one
        if current == page:
            return 0
        print("gen_testing: docs/TESTING.md is out of date; run python3 scripts/gen_testing.py", file=sys.stderr)
        diff = difflib.unified_diff(current.splitlines(), page.splitlines(), "committed", "generated", lineterm="", n=0)
        print("\n".join(list(diff)[:20]), file=sys.stderr)
        return 1
    if target.is_dir():
        print(f"gen_testing: {target.name} is a directory; remove it", file=sys.stderr)
        return 2
    target.parent.mkdir(parents=True, exist_ok=True)
    handle, name = tempfile.mkstemp(prefix=f".{target.name}.", suffix=".part", dir=target.parent)  # one name per writer
    try:
        with open(handle, "w", encoding="utf-8", newline="\n") as out:  # Path.write_text has no newline before 3.10
            out.write(page)
        os.replace(name, target)  # a reader sees the old page or the new one, never half of one
    except BaseException:
        if os.path.exists(name):
            os.unlink(name)
        raise
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
