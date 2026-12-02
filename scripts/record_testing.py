"""Run the real commands that test this repository and record what they printed.

    record_testing.py [--root DIR] [--tools-dir DIR] [--floor-python PATH] [--no-page]
    record_testing.py run-tests --root DIR [--python PATH] [--pattern GLOB] [--require-tools]
    record_testing.py mutation --root DIR --mutants FILE [--tools-dir DIR] [--full-suite-on-survivors]
    record_testing.py find-floor [--python PATH]

With no command it records everything: `make check` without and with the analysis tools on PATH, the
fixture run of every rule that has a runnable check, the planted-mutant run (scripts/mutants.json), and the
unit tests under a Python 3.10 interpreter when one exists. It writes docs/results/results.json and then
regenerates docs/TESTING.md with gen_testing.py. Nothing is installed and nothing uses the network.

The unit tests run through tests/run_suite.py. With SUITE_SHARDS=N in the environment (N above 1) that runner splits the test
modules into up to N parallel child processes, each with its own temporary folder; a recorded unit-test run carries "shards": M
(M the number of parallel shards the runner says it used) only when its output says it really split, and docs/TESTING.md then says so. The planted-change runs ignore it. A run that records a pass with the tools on PATH (`make check` with
them, the Python 3.10 run) asks for `--require-tools`, so a test that skipped for a missing tool is an exit status 3
and is recorded as that, never as a pass. The run without tools and the mutation runs do not ask: the first records
what a missing tool costs, and in the second an exit status 3 would be read as a kill.

--tools-dir names a folder that holds the ruff, ast-grep, eslint, vulture and knip executables; it goes on PATH for the
commands that need it, in front of a PATH from which every directory holding such a tool was removed, so
the runs "without tools" really have none. A tool that is missing is recorded as not installed.
Python standard library only.
"""
from __future__ import annotations

import argparse
import atexit
import json
import os
import platform
import re
import shutil
import subprocess
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

HERE = Path(__file__).resolve().parent
RUN_SUITE = HERE.parent / "tests" / "run_suite.py"  # every unit-test run goes through it, so a skipped tool is counted
TOOL_NAMES = ("ruff", "ast-grep", "sg", "eslint", "vulture", "knip")
SUMMARY = re.compile(r"^Ran (\d+) tests? in ([\d.]+)s", re.MULTILINE)
OUTCOME = re.compile(r"^(OK|FAILED)(?: \(([^)]*)\))?$", re.MULTILINE)
SHARDED = re.compile(r"^sharded run: \d+ modules in up to (\d+) parallel shards", re.MULTILINE)
FIRST_FAILURE = re.compile(r"^(?:FAIL|ERROR): \S+ \((?:__main__\.)?(\w+)[.)]", re.MULTILINE)
SKILL_MARK = "{skill}"
SKILL_SHOWN = "<skill>"
FLOOR_PROBE = "import sys; print('%d.%d.%d' % sys.version_info[:3])"


class Refuse(Exception):
    pass


def skill_dir(root: Path) -> Path:
    found = sorted(path.parent for path in root.glob("*/SKILL.md"))
    if len(found) != 1:
        raise Refuse(f"expected exactly one <skill>/SKILL.md under the root, found {len(found)}")
    return found[0]


_FARM = {}


def _farm_of(directory: str) -> str:
    """A scratch directory that links to everything in `directory` except the analysis tools."""
    if "root" not in _FARM:
        _FARM["root"] = tempfile.mkdtemp(prefix="record-path-")
        atexit.register(shutil.rmtree, _FARM["root"], True)
    if directory not in _FARM:
        farm = Path(_FARM["root"]) / str(len(_FARM))
        farm.mkdir()
        for name in os.listdir(directory):
            if name not in TOOL_NAMES:
                os.symlink(os.path.join(directory, name), farm / name)
        _FARM[directory] = str(farm)
    return _FARM[directory]


def clean_path(extra: str = "") -> str:
    """PATH without the analysis tools, with `extra` in front when given.

    A directory that holds a tool is replaced, in the same place, by a copy of its links without the tool,
    so the other programs in it (python3, make, git) are still found, and still in the same order.
    """
    kept = []
    for directory in filter(None, os.environ.get("PATH", "").split(os.pathsep)):
        holds_tool = any(os.access(os.path.join(directory, name), os.X_OK) for name in TOOL_NAMES)
        kept.append(_farm_of(directory) if holds_tool and os.path.isdir(directory) else directory)
    return os.pathsep.join(([extra] if extra else []) + kept)


def env_with(path: str) -> dict:
    env = dict(os.environ, PATH=path, PYTHONDONTWRITEBYTECODE="1")
    env.pop("CATALOG_TOOLS", None)
    env.pop("REQUIRE_TOOLS", None)  # whether a run is strict is decided by the recorder, not by the caller's shell
    # Under `make check REQUIRE_TOOLS=1` make carries that variable down to every command it runs in these two variables,
    # and a nested make reads it back from them; so they go too, or a "lenient" nested run would be strict.
    env.pop("MAKEFLAGS", None)
    env.pop("MFLAGS", None)
    return env


def with_shards(record: dict, text: str) -> dict:
    """`record` with a "shards" field when the output `text` says the run really split into parallel shards; unchanged otherwise."""
    said = SHARDED.search(text)
    return dict(record, shards=int(said.group(1))) if said else record


def parse_unittest(text: str) -> dict:
    ran = SUMMARY.search(text)
    outcome = OUTCOME.search(text)
    fields = {}
    for part in (outcome.group(2) or "").split(",") if outcome else []:
        name, _, number = part.strip().partition("=")
        if number.isdigit():
            fields[name] = int(number)
    return {"ran": int(ran.group(1)) if ran else 0, "skipped": fields.get("skipped", 0),
            "failures": fields.get("failures", 0), "errors": fields.get("errors", 0)}


def run_unittest(root: Path, python: str, env: dict, pattern: str = "", require_tools: bool = False) -> dict:
    flags = (["--require-tools"] if require_tools else []) + (["-p", pattern] if pattern else [])
    command = [python, "-B", str(RUN_SUITE), *flags, str(root / "tests")]
    started = time.time()
    done = subprocess.run(command, cwd=root, env=env, capture_output=True, text=True)
    text = done.stderr + done.stdout
    return with_shards({"command": " ".join(["python3", "tests/run_suite.py", *flags, "tests"]), "exit_code": done.returncode,
                        "seconds": round(time.time() - started, 1), "tests": parse_unittest(text),
                        "first_failure": (FIRST_FAILURE.search(text) or [None, None])[1]}, text)


def version_of(python: str):
    try:
        done = subprocess.run([python, "-c", FLOOR_PROBE], capture_output=True, text=True, timeout=30)
    except (OSError, subprocess.SubprocessError):
        return None
    return done.stdout.strip() if done.returncode == 0 else None


def find_floor(explicit: str = "") -> dict:
    """A Python 3.10 interpreter that is already on this machine; never installs one."""
    candidates = [explicit] if explicit else [shutil.which("python3.10"), "/usr/bin/python3"]
    uv = shutil.which("uv")
    if uv and not explicit:
        done = subprocess.run([uv, "python", "find", "3.10"], capture_output=True, text=True)
        if done.returncode == 0 and done.stdout.strip():
            candidates.append(done.stdout.strip())
    tried = []
    for candidate in filter(None, candidates):
        version = version_of(candidate)
        tried.append(f"{Path(candidate).name} is {version or 'not usable'}")
        if version and version.startswith("3.10."):
            source = ("the operating system's python3" if candidate == "/usr/bin/python3" else
                      "a Python 3.10 interpreter already on this machine")
            return {"status": "found", "path": candidate, "version": version, "source": source}
    return {"status": "not found", "reason": "no Python 3.10 interpreter was available (" + ("; ".join(tried) or "none tried") + ")"}


# ---- mutation -------------------------------------------------------------------------------------------

MUTANT_FIELDS = ("id", "file", "old", "new", "description", "tests")


def load_mutants(path: Path, root: Path) -> list:
    try:
        mutants = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as error:
        raise Refuse(f"{path.name}: {error}")
    if not isinstance(mutants, list) or not all(isinstance(m, dict) for m in mutants):
        raise Refuse(f"{path.name}: must be a list of mutants, each an object")
    seen = set()
    for mutant in mutants:
        missing = [field for field in MUTANT_FIELDS if field not in mutant]
        if missing:
            raise Refuse(f"{path.name}: a mutant lacks {', '.join(missing)}")
        if not isinstance(mutant["id"], str):
            raise Refuse(f"{path.name}: a mutant id must be text, not {mutant['id']!r}")
        if mutant["id"] in seen:
            raise Refuse(f"mutant id {mutant['id']} is listed twice")
        seen.add(mutant["id"])
        if mutant["old"] == mutant["new"]:
            raise Refuse(f"mutant {mutant['id']} changes nothing")
        if not isinstance(mutant["file"], str) or not isinstance(mutant["tests"], list):
            raise Refuse(f"{path.name}: mutant {mutant['id']} has a file that is not text or tests that are not a list")
        if not mutant["tests"]:
            raise Refuse(f"{path.name}: mutant {mutant['id']} names no test module, so it could not be killed")
        named = mutant["file"].replace(SKILL_MARK, "skill")
        if os.path.isabs(named) or ".." in Path(named).parts:
            raise Refuse(f"mutant {mutant['id']}: the file {mutant['file']!r} is outside the copy it is planted in")
        for module in mutant["tests"]:
            if not (root / "tests" / f"{module}.py").is_file():
                raise Refuse(f"mutant {mutant['id']} names the test module {module}, which does not exist")
    return mutants


def inside(work: Path, name: str) -> Path:
    """The file a mutant names, inside the copy; refuses a name that leads outside it."""
    target = (work / name).resolve()
    if not target.is_relative_to(work.resolve()):
        raise Refuse(f"mutant file {name!r} is outside the copy it is planted in")
    return target


def copy_tree(root: Path, target: Path) -> None:
    try:
        shutil.copytree(root, target, ignore=shutil.ignore_patterns(".git", "__pycache__", "node_modules"),
                        ignore_dangling_symlinks=True)
    except (shutil.Error, OSError) as error:
        raise Refuse(f"cannot copy the tree to plant a mutant in it: {str(error)[:200]}")


def run_one(root: Path, skill: str, mutant: dict, env: dict, modules: list) -> tuple:
    """Plant one mutant in a fresh copy and run the test modules, in order, against it. Returns (outcome, killed_by).

    A module of None means the whole suite.

    A red run is confirmed by running the same module again on the same copy, so a test that fails once
    under load does not count as a kill.
    """
    with tempfile.TemporaryDirectory() as scratch:
        work = Path(scratch) / "copy"
        copy_tree(root, work)
        target = inside(work, mutant["file"].replace(SKILL_MARK, skill))
        try:
            original = target.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            return "not-applied", None
        if original.count(mutant["old"]) != 1:
            return "not-applied", None
        target.write_text(original.replace(mutant["old"], mutant["new"]), encoding="utf-8")
        if mutant.get("regenerate"):  # a maintainer who edits the generator regenerates the page: drift is then no kill
            page = subprocess.run([sys.executable, "-B", str(work / "scripts" / "gen_testing.py"), "--root", str(work)],
                                  capture_output=True, text=True)
            if page.returncode != 0:
                return "not-applied", None
        for module in modules:
            first = run_unittest(work, sys.executable, env, "" if module is None else f"{module}.py")
            if first["exit_code"] == 0:
                continue
            named = module or first["first_failure"]
            if named and run_unittest(work, sys.executable, env, f"{named}.py")["exit_code"] != 0:
                return "killed", named
        return "survived", None


def mutation_run(root: Path, mutants_file: Path, tools_dir: str, full_suite: bool, jobs: int = 3) -> dict:
    mutants = load_mutants(mutants_file, root)
    env = env_with(clean_path(tools_dir))
    env.pop("SUITE_SHARDS", None)  # planted-change runs and their full-suite survivor reruns stay serial on purpose: mutants already run in parallel through --jobs
    skill = skill_dir(root).name if list(root.glob("*/SKILL.md")) else ""
    with tempfile.TemporaryDirectory() as scratch, ThreadPoolExecutor(max_workers=jobs) as pool:
        base = Path(scratch) / "baseline"
        copy_tree(root, base)
        modules = sorted({module for mutant in mutants for module in mutant["tests"]})
        for module, result in zip(modules, pool.map(lambda m: run_unittest(base, sys.executable, env, f"{m}.py"), modules)):
            if result["exit_code"] != 0:
                raise Refuse(f"the baseline is red: {module} fails on the unchanged copy, so no kill could be trusted")
        first = list(pool.map(lambda m: run_one(root, skill, m, env, m["tests"]), mutants))
        report = [{"id": m["id"], "file": m["file"].replace(SKILL_MARK, SKILL_SHOWN), "description": m["description"],
                   "outcome": outcome, "killed_by": by} for m, (outcome, by) in zip(mutants, first)]
        survivors = [(entry, m) for entry, m in zip(report, mutants) if entry["outcome"] == "survived"]
        if full_suite and survivors:
            if run_unittest(base, sys.executable, env)["exit_code"] != 0:
                raise Refuse("the baseline is red: the whole suite fails on the unchanged copy")
            whole = pool.map(lambda pair: run_one(root, skill, pair[1], env, [None]), survivors)
            for (entry, _), (outcome, by) in zip(survivors, whole):
                if outcome == "killed":
                    entry.update(outcome="killed", killed_by=by)
    return {"baseline_ok": True, "full_suite_on_survivors": full_suite, "mutants": report}


# ---- fixtures -------------------------------------------------------------------------------------------

def tool_versions(env: dict) -> dict:
    found = {}
    for name in ("ruff", "ast-grep", "eslint", "vulture", "knip"):
        exe = shutil.which(name, path=env["PATH"])
        if exe is None:
            found[name] = None
            continue
        done = subprocess.run([exe, "--version"], capture_output=True, text=True, env=env)
        words = (done.stdout.strip() or done.stderr.strip()).split()
        found[name] = words[-1].lstrip("v") if words else "unknown"
    return found


def shown(hits) -> list:
    return sorted((f"{name}:{line}" if name else line) for name, line in hits) if hits and isinstance(next(iter(hits)), tuple) \
        else sorted(hits)


def fixture_rows(root: Path, env: dict) -> list:
    os.environ["PATH"] = env["PATH"]
    skill = skill_dir(root)
    sys.path[:0] = [str(skill / "scripts"), str(root / "tests")]
    import catalog
    import test_catalog_typescript as typescript
    rows = []
    for language in catalog.languages():
        for entry in catalog.load(language)["entries"]:
            method = entry["detection"]["method"]
            match, nomatch = catalog.fixtures(entry, catalog.CATALOG_DIR)
            row = {"id": entry["id"], "language": language, "tool": method, "status": "run", "files": []}
            try:
                for kind, path in (("match", match), ("nomatch", nomatch)):
                    reported = sorted(catalog.RUNNERS[method](entry, path, catalog.CATALOG_DIR))
                    row["files"].append({"name": path.name, "kind": kind, "marked": sorted(catalog.marked_lines(path)),
                                         "reported": reported})
            except catalog.ToolMissing as missing:
                row = {"id": entry["id"], "language": language, "tool": method, "status": "not run",
                       "reason": f"{missing} is not installed", "files": []}
            rows.append(row)
    for entry in typescript.entries():
        method = entry["detection"]["method"]
        names, runner = typescript.RUNNERS[method]
        tool = typescript.find_tool(*names)
        row = {"id": entry["id"], "language": "typescript", "tool": method, "status": "run", "files": []}
        if tool is None:
            row.update(status="not run", reason=f"{method} is not installed")
        else:
            for kind in ("match", "nomatch"):
                for path in typescript.fixtures(entry, kind):
                    try:
                        reported = shown(runner(tool, entry, path))
                    except (AssertionError, ValueError, OSError, subprocess.SubprocessError) as error:
                        reported = [f"error: {str(error)[:60]}"]
                    row["files"].append({"name": path.name, "kind": kind, "marked": shown(typescript.marked_lines(path)),
                                         "reported": reported})
        rows.append(row)
    return sorted(rows, key=lambda row: row["id"])


def catalog_counts(root: Path) -> dict:
    """How many rules the catalog holds and how many (rule, source URL) pairs they cite, read with the skill's own parser."""
    sys.path.insert(0, str(skill_dir(root) / "scripts"))
    import miniyaml
    entries = pairs = 0
    for path in sorted((skill_dir(root) / "assets" / "catalog").glob("*.yaml")):
        try:
            data = miniyaml.loads(path.read_text(encoding="utf-8"))
        except (OSError, UnicodeDecodeError) as error:
            raise Refuse(f"cannot read the catalog file {path.name} as text ({error.__class__.__name__})")
        for entry in (data["entries"] if isinstance(data, dict) else data):
            entries += 1
            pairs += sum(1 for source in entry["sources"] if "url" in source)
    return {"entries": entries, "source_pairs": pairs}


# ---- everything -----------------------------------------------------------------------------------------

def make_check(root: Path, env: dict, label: str, strict: bool = False) -> dict:
    command = ["make", "check"] + (["REQUIRE_TOOLS=1"] if strict else [])
    started = time.time()
    done = subprocess.run(command, cwd=root, env=env, capture_output=True, text=True)
    text = done.stderr + done.stdout
    return with_shards({"label": label, "command": " ".join(command), "exit_code": done.returncode,
                        "seconds": round(time.time() - started, 1), "tests": parse_unittest(text),
                        "selfcheck": "ok" if "selfcheck: ok" in text else "failed"}, text)


def floor_runs(root: Path, python: str, env: dict) -> list:
    skill = skill_dir(root).name
    runs = []
    for label, command in (("validator", [python, "-B", f"{skill}/scripts/validate_skill.py", skill]),
                           ("self-check", [python, "-B", f"{skill}/scripts/selfcheck.py"])):
        started = time.time()
        done = subprocess.run(command, cwd=root, env=env, capture_output=True, text=True)
        runs.append({"label": label, "command": "python3.10 " + " ".join(command[2:]).replace(skill, SKILL_SHOWN),
                     "exit_code": done.returncode, "seconds": round(time.time() - started, 1)})
    tests = run_unittest(root, python, env, require_tools=True)
    runs.insert(1, {"label": "unit tests", "command": "python3.10 " + tests["command"].partition(" ")[2], "exit_code": tests["exit_code"],
                    "seconds": tests["seconds"], "tests": tests["tests"], **({"shards": tests["shards"]} if "shards" in tests else {})})
    return runs


def clean_commit(root: Path) -> str:
    """The short commit of a tree with no uncommitted change; refuses a tree that would be recorded under the wrong name."""
    status = subprocess.run(["git", "status", "--porcelain"], cwd=root, capture_output=True, text=True)
    if status.returncode != 0:
        raise Refuse("the root is not a git checkout, so the commit under test cannot be named")
    if status.stdout.strip():
        raise Refuse("the tree has uncommitted changes, so the results would carry the name of a commit that was not "
                     "tested; commit them first:\n" + status.stdout.rstrip())
    return subprocess.run(["git", "rev-parse", "--short", "HEAD"], cwd=root, capture_output=True, text=True).stdout.strip()


def record_all(root: Path, tools_dir: str, floor_python: str, write_page: bool, jobs: int = 3) -> None:
    commit = clean_commit(root)
    without, with_tools = env_with(clean_path()), env_with(clean_path(tools_dir))
    tools = tool_versions(with_tools) if tools_dir else tool_versions(without)
    results = {
        "schema": 1,
        "recorded": {"date": time.strftime("%Y-%m-%d", time.gmtime()), "commit": commit,
                     "interpreter": platform.python_version(), "system": f"{platform.system()} {platform.machine()}"},
        "tools": tools,
        "catalog": catalog_counts(root),
        "make_check": {"without_tools": make_check(root, without, "no analysis tool on PATH")},
    }
    results["make_check"]["with_tools"] = (make_check(root, with_tools, "analysis tools on PATH", strict=True) if tools_dir else
                                           {"status": "not run", "reason": "no --tools-dir was given"})
    results["fixtures"] = fixture_rows(root, with_tools)
    floor = find_floor(floor_python)
    if floor["status"] == "found":
        results["floor"] = {"status": "run", "version": floor["version"], "source": floor["source"],
                            "runs": floor_runs(root, floor["path"], with_tools)}
    else:
        results["floor"] = {"status": "not run", "reason": floor["reason"]}
    mutants = HERE / "mutants.json"
    results["mutation"] = mutation_run(root, mutants, tools_dir, full_suite=True, jobs=jobs)
    target = root / "docs" / "results" / "results.json"
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(results, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    if write_page:
        sys.path.insert(0, str(HERE))
        import gen_testing
        if gen_testing.main(["--root", str(root)]) != 0:
            raise Refuse("the page could not be generated from the new results")


def main(argv: list) -> int:
    parser = argparse.ArgumentParser(description="Run the real commands that test this repository and record the results.")
    parser.add_argument("--root", default=str(HERE.parent))
    parser.add_argument("--tools-dir", default="")
    parser.add_argument("--floor-python", default="")
    parser.add_argument("--no-page", action="store_true", help="record only; do not regenerate docs/TESTING.md")
    parser.add_argument("--jobs", type=int, default=3, help="mutants run at once (default 3; use 1 on a busy machine)")
    commands = parser.add_subparsers(dest="command")
    tests = commands.add_parser("run-tests")
    tests.add_argument("--root", dest="sub_root", default="")
    tests.add_argument("--python", default=sys.executable)
    tests.add_argument("--pattern", default="")
    tests.add_argument("--require-tools", action="store_true", help="exit 3 when a test skipped for a missing tool")
    mutation = commands.add_parser("mutation")
    mutation.add_argument("--root", dest="sub_root", default="")
    mutation.add_argument("--mutants", required=True)
    mutation.add_argument("--tools-dir", dest="sub_tools", default="")
    mutation.add_argument("--full-suite-on-survivors", action="store_true")
    mutation.add_argument("--jobs", type=int, default=3, help="mutants run at once (default 3)")
    path = commands.add_parser("show-path", help="print the PATH of a run without the analysis tools")
    path.add_argument("--tools-dir", dest="sub_tools", default="")
    path.add_argument("--probe", nargs="*", default=[], help="names to look up on that PATH")
    counts = commands.add_parser("catalog-counts", help="print how many rules and source pairs the catalog holds")
    counts.add_argument("--root", dest="sub_root", default="")
    floor = commands.add_parser("find-floor")
    floor.add_argument("--python", default="")
    args = parser.parse_args(argv)
    root = Path(getattr(args, "sub_root", "") or args.root)
    if args.jobs < 1:
        print("record_testing: --jobs must be 1 or more", file=sys.stderr)
        return 2
    try:
        if args.command == "find-floor":
            print(json.dumps(find_floor(args.python)))
        elif args.command == "catalog-counts":
            print(json.dumps(catalog_counts(root)))
        elif args.command == "show-path":
            shown = clean_path(args.sub_tools or args.tools_dir)
            found = {name: (os.path.realpath(hit) if (hit := shutil.which(name, path=shown)) else None) for name in args.probe}
            print(json.dumps({"path": shown, "found": found}))
        elif args.command == "run-tests":
            if not root.is_dir():
                raise Refuse(f"the root {root} is not a directory")
            if shutil.which(args.python) is None and not Path(args.python).exists():
                print(json.dumps({"status": "not run", "reason": f"the interpreter {args.python} does not exist"}))
                return 0
            print(json.dumps(run_unittest(root, args.python, env_with(os.environ.get("PATH", "")), args.pattern,
                                      args.require_tools)))
        elif args.command == "mutation":
            if not root.is_dir():
                raise Refuse(f"the root {root} is not a directory")
            report = mutation_run(root, Path(args.mutants), args.sub_tools or args.tools_dir, args.full_suite_on_survivors,
                                  args.jobs)
            print(json.dumps(report, indent=2))
            return 1 if any(m["outcome"] == "not-applied" for m in report["mutants"]) else 0
        else:
            record_all(root, args.tools_dir, args.floor_python, not args.no_page, args.jobs)
    except Refuse as error:
        print(f"record_testing: {error}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
