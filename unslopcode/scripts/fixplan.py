"""Plan batches of safe fixes for one accepted rule. Read-only: it changes no file of the repository.

    fixplan.py ROOT --rule ID --checks FILE [FILE ...] --json PLAN.json
               [--scope PATH] [--max-sites N] [--max-lines N] [--allow-dirty] [--allow-unrecorded]
               [--allow-repo-code] [--timeout SECONDS]

Runs the rule's own tool (ruff, eslint, ast-grep or a project-written script check, as detect.py does) with fixing
turned off and prints a plan: which reported sites the tool itself marks safe to fix, how risky each site and batch
is, which sites go in which batch, and the checks the apply step (fixapply.py) runs before it changes a line. The JSON plan goes to --json, which must be
outside the repository; the text goes to stdout. Nothing is applied, committed or reverted here.

A site is batched only when the tool marks its fix safe (ruff on its own defaults, whatever the repository's settings
say), the file is source (not test, generated, vendored, fixture or untracked), a test file imports or names the module
and the one known test command would run that test, the file is clean and writable, and the file's sites fit one batch. Every other site is listed as one-at-a-time or manual with its reason,
and where the tool cannot tell safe from unsafe the fix is unsafe. references/batched-fixes.md has the rules.
"tested" is a hint from file names and imports and nothing more: it does not model a conftest.py's collect_ignore settings or pytest_ignore_collect hooks, the runners' default-excluded folders or skip marks, so the apply round must run the real tests and never treat it as proof.

Refusals (exit 2): a dirty working tree, a rule the ledger does not hold as accepted (or a ledger that is a symlink, a
pipe or too large to read), a --json path inside the repository, a cap outside its limits. --allow-dirty and --allow-unrecorded plan anyway and record the blocker. A tool
that is missing or not allowed to run leaves nothing to plan (exit 3); eslint runs only with --allow-repo-code,
because it loads the repository's own config, and it is taken from the PATH, never from the repository.
"""
from __future__ import annotations

import argparse
import json
import os
import posixpath
import re
import shlex
import sys
from collections import Counter
from pathlib import Path
from typing import Dict, List, Optional, Tuple

import _config
import _fixfilter
import _fixrisk
import _fixsites
import _safegit
import detect
import inventory
import ledger
from _text import whole_number

PLAN_VERSION = 1
DEFAULT_MAX_SITES, DEFAULT_MAX_LINES = 20, 200
LIMIT_MAX_SITES, LIMIT_MAX_LINES = 100, 1000
SHOWN = 8


class Refusal(Exception):
    def __init__(self, message: str, code: int = 2):
        super().__init__(message)
        self.code = code


def plural(count: int, word: str) -> str:
    return f"{count} {word}" + ("" if count == 1 else "s")


def show(text: object) -> str:
    """Text safe to print: control, format and unassigned characters, including escapes a terminal acts on, are spelled out."""
    return "".join(c if c.isprintable() or c == " " else (f"\\x{ord(c):02x}" if ord(c) < 256 else f"\\u{ord(c):04x}")
                   for c in str(text))


def cap(value: str) -> int:
    number = whole_number(value)
    if number is None:
        raise argparse.ArgumentTypeError(f"{value!r} is not a whole number")
    return number


# ---- git state ------------------------------------------------------------------------------------------------------

def git_lines(root: str, *args: str) -> List[str]:
    return [os.fsdecode(part) for part in inventory.git(root, *args).split(b"\0") if part]


FILTER_KEY = re.compile(r"^filter\..+\.(clean|smudge|process)$", re.I)
# The only commands that are git-lfs itself: what `git lfs install` writes, with and without --skip-smudge. A value that
# merely starts with `git-lfs ` can carry more (a command substitution, a pipe), so only these whole values are let by.
LFS_OWN_COMMANDS = {"filter.lfs.clean": ("git-lfs clean -- %f",),
                    "filter.lfs.smudge": ("git-lfs smudge -- %f", "git-lfs smudge --skip -- %f"),
                    "filter.lfs.process": ("git-lfs filter-process", "git-lfs filter-process --skip")}


def config_hazards(root: str) -> List[str]:
    """Keys in the repository's own git config that name a program git would run just to compare files with the index.

    `git status` runs a configured clean filter to see whether a file changed, so a repository whose config defines
    one can make the status check run its command. A filter named lfs is left alone only while its command is exactly
    one of git-lfs's own (LFS_OWN_COMMANDS); any other value under that name is as much a program as any other filter.
    """
    result = _safegit.run(root, "config", "--list", "--includes", "--show-scope", "-z")
    if result.code:
        raise Refusal(f"the repository's git config cannot be read: {show(result.err)}")
    tokens = result.out.decode("utf-8", "replace").split("\0")
    found = []
    for scope, entry in zip(tokens[0::2], tokens[1::2]):
        key, _, value = entry.partition("\n")
        if scope in ("local", "worktree") and FILTER_KEY.match(key):
            if value not in LFS_OWN_COMMANDS.get(key, ()):
                found.append(key)
    return sorted(set(found))


def top_prefix(root: str) -> str:
    """The folder of the repository that `root` is, with its slash ("" when root is the top): `git status` names paths from the top."""
    result = _safegit.run(root, "rev-parse", "--show-prefix")
    return result.out.decode("utf-8", "replace").strip() if not result.code else ""


def from_root(path: str, prefix: str) -> str:
    """A path git gave from the top of the repository, written from `root`; one outside root comes back as ../ something."""
    if not prefix or path.startswith(prefix):
        return path[len(prefix):]
    return posixpath.relpath(path, prefix.rstrip("/"))


def working_tree(root: str, prefix: str = "") -> dict:
    """What would make a fix unsafe to apply or to undo: uncommitted changes to tracked files, and flags that hide them.

    Every path is written from `root`, as the tool's sites and the rest of the plan are, so a root below the top of the
    repository still matches its own files.
    """
    parts = git_lines(root, "status", "--porcelain=v1", "-z", "--untracked-files=no", "--ignore-submodules=all")
    dirty: List[str] = []
    index = 0
    while index < len(parts):
        entry = parts[index]
        dirty.append(from_root(entry[3:], prefix))
        if entry[0] in "RC" or entry[1] in "RC":
            index += 1
            if index < len(parts):
                dirty.append(from_root(parts[index], prefix))
        index += 1
    hidden = [entry[2:] for entry in git_lines(root, "ls-files", "-v", "-z") if entry[0].islower() or entry[0] == "S"]
    untracked = git_lines(root, "ls-files", "--others", "--exclude-standard", "-z")
    return {"clean": not dirty and not hidden, "dirty": sorted(set(dirty)), "hidden": sorted(set(hidden)),
            "untracked": len(untracked)}


def index_entries(root: str) -> Dict[str, Tuple[str, str]]:
    """path -> (mode, blob id) of each tracked file in the index."""
    found: Dict[str, Tuple[str, str]] = {}
    for entry in git_lines(root, "ls-files", "-s", "-z"):
        meta, _, path = entry.partition("\t")
        mode, blob, stage = meta.split(" ")
        if stage == "0":
            found[path] = (mode, blob)
    return found


def head_ids(root: str) -> Tuple[str, str]:
    found = []
    for name in ("HEAD", "HEAD^{tree}"):
        result = _safegit.run(root, "rev-parse", "--verify", "-q", name)
        if result.code or not result.out.strip():
            raise Refusal("the repository has no commit yet; commit first, so every batch has something to be undone to")
        found.append(result.out.decode().strip())
    return found[0], found[1]


def not_accepted(subject: str, status: str) -> str:
    """Why a rule is not accepted, said so that a missing ledger is not read as a status."""
    return f"there is no ledger, so {subject} is not accepted" if status == "no ledger" else f"{subject} is {status}, not accepted"


def ledger_state(root: str, rule_id: str, allow_unrecorded: bool) -> dict:
    path = Path(root) / _config.LEDGER_DIR / "rules.yaml"
    if not path.exists():
        status = "no ledger"
    else:
        try:
            found = ledger.find_rule(ledger.load_valid(path, strict=True), rule_id)
        except ledger.LedgerError as error:
            raise Refusal(f"the ledger cannot be read ({show(error)}); fix it with ledger.py first") from None
        status = found["status"] if found else "not in the ledger"
    if status != "accepted" and not allow_unrecorded:
        raise Refusal(f"{not_accepted(rule_id, status)}; the user decides a rule first. "
                      "--allow-unrecorded plans anyway, and the plan then says the step after it must refuse")
    return {"path": f"{_config.LEDGER_DIR}/rules.yaml", "status": status}


def output_problem(root: str, target: str) -> str:
    """Why the plan file may not be written there, or "" when it may. It must not land in the repository."""
    real = os.path.realpath(target)
    folder = Path(os.path.dirname(real) or ".")
    if not folder.is_dir():
        return f"--json {show(target)}: its folder does not exist"
    if os.path.lexists(real) and not os.path.isfile(real):
        return f"--json {show(target)} exists and is not a regular file"
    for base in (Path(root), Path(detect.repository_top(root))):
        if detect.at_or_below(folder, base):
            return f"--json {show(target)} is inside the repository; the plan never writes there"
    return ""


# ---- the plan -------------------------------------------------------------------------------------------------------

def test_command(root: str, scope: Optional[str]) -> dict:
    found = inventory.collect(root, scope=scope)["test_commands"]
    listed = found.get("items", [])
    items = [i for i in listed if not _fixrisk.is_not_a_test_script(i["command"])]
    if len(items) == 1:
        return {"command": items[0]["command"], "root": items[0]["root"], "from": "inventory", "note": "",
                "runner": _fixrisk.test_runner(root, items[0]["root"], items[0]["command"], detect.repository_top(root))}
    note = (("only lint or typecheck scripts found, which run no tests, so nothing is batched" if listed else
             "no test command found in the repository's manifests") if not items else
            f"{len(items)} test commands found ({'; '.join(show(i['command']) for i in items[:3])}); "
            "the plan needs exactly one, so nothing is batched")
    return {"command": None, "root": None, "from": "inventory", "note": note}


def quoted(argv: List[str]) -> str:
    return " ".join(shlex.quote(part) for part in argv)


def apply_argv(tool: str, check: dict, files: List[str], exe: str) -> Optional[List[str]]:
    """The command the apply step builds for a batch's files, with the very tool the plan ran. fixplan.py never runs it, and
    fixapply.py builds its own copy and never reads this one.

    ruff is told to ignore every settings file (--isolated): the plan marks a fix safe by ruff's own defaults, so the
    command that applies it must not read the repository's settings, which can change what a fix does or what is safe.
    """
    refs = ",".join(sorted(set(check["refs"])))
    if tool == "ruff":
        return [exe, "check", "--isolated", "--select", refs, "--fix", "--no-unsafe-fixes", "--no-cache", "--", *files]
    if tool == "eslint":
        rules = [arg for ref in sorted(set(check["refs"])) for arg in ("--rule", f"{ref}: error")]
        return [exe, "--fix", "--no-cache", *rules, "--", *files]
    if tool == "ast-grep":
        return [exe, "scan", "--config", "<path to an empty sgconfig.yml>", "--rule", check["rule_file"], "--update-all", "--", *files]
    return None


def build_sites(diagnostics: List[dict]) -> List[dict]:
    """One site record per reported file:line, with its disposition and, for a safe fix, its risk."""
    sites = []
    for item in _fixsites.merge(diagnostics):
        site = {"file": item["file"], "line": item["line"], "rule": item["rule"],
                "fix": "safe" if item["safe"] else "manual", "why": item["why"], "disposition": "manual",
                "edits": item["edits"], "changed_lines": _fixsites.changed_lines(item["edits"])}
        sites.append(site)
    return sites


def plan(root: str, check: dict, marks: Dict[str, str], args: argparse.Namespace) -> dict:
    root = os.path.abspath(root)
    problem = inventory.scope_problem(root, args.scope) if args.scope else None
    if problem:
        raise Refusal(problem)
    if _safegit.run(root, "rev-parse", "--git-dir").code:
        raise Refusal(f"{show(root)} is not a git repository")
    head, tree_id = head_ids(root)
    hazards = config_hazards(root)
    if hazards:
        raise Refusal(f"the repository's git config defines {', '.join(show(k) for k in hazards[:SHOWN])}, a program git would "
                      "run to check the working tree; review .git/config first. The plan runs nothing from the repository")
    prefix = top_prefix(root)
    tree = working_tree(root, prefix)
    if not tree["clean"] and not args.allow_dirty:
        listed = ", ".join(show(p) for p in (tree["dirty"] + tree["hidden"])[:SHOWN])
        raise Refusal(f"the working tree is not clean ({listed}); commit or restore it first. "
                      "--allow-dirty plans anyway and the plan then lists the blocker")
    if check["tool"] == "node":
        raise Refusal(f"{check['id']} is a project-written Node check and has no automatic fix: a check reports sites, "
                      "and each one is changed by hand")
    if check["tool"] in ("vulture", "knip"):
        raise Refusal(f"{check['id']} is a {check['tool']} check and has no automatic fix: {check['tool']} can be wrong "
                      "when code is reached by name, by a framework or by an entry file it cannot see, so each finding is "
                      "checked and changed by hand")
    rule_ledger = ledger_state(root, check["id"], args.allow_unrecorded)
    tracked = inventory.list_files(root)
    exe, version, note = _fixsites.locate(check["tool"], root, tracked, args.allow_repo_code)
    if exe is None:
        raise Refusal(f"{check['tool']} cannot run for {check['id']}: {note}", 3)
    try:
        diagnostics = _fixsites.diagnostics_for(check["tool"], exe, root, check, args.scope, args.timeout,
                                                marks.get(check["id"]) == "safe")
    except detect.ToolFailure as error:
        raise Refusal(f"{check['tool']} failed for {check['id']}: {show(error)}", 3) from None

    inside = [d for d in diagnostics if detect.in_scope(check["scope"], d["file"])]
    classes = _fixfilter.refine(root, inventory.classify_paths(root, sorted({d["file"] for d in inside}), tracked))
    evidence = "test" if check["targets_tests"] else "source"
    excluded: Counter = Counter()
    kept = []
    for item in inside:
        if classes[item["file"]] == evidence:
            kept.append(item)
        else:
            excluded[classes[item["file"]]] += 1
    sites = build_sites(kept)
    tests = test_command(root, args.scope)
    entries = index_entries(root)
    dirty = set(tree["dirty"]) | set(tree["hidden"])
    safe_files = {s["file"] for s in sites if s["fix"] == "safe"}
    index = _fixrisk.CoverageIndex(root, tracked, inventory.path_classes(root, tracked)) if safe_files and not check["targets_tests"] else None
    tracked_set = set(tracked)
    texts: Dict[str, Optional[str]] = {}

    for site in sites:
        path = site["file"]
        mode = entries.get(path, ("", ""))[0]
        if check["targets_tests"]:
            site["fix"], site["why"] = "manual", "the skill never edits test files"
        elif site["fix"] == "manual":
            pass
        elif path in dirty:
            site["fix"], site["why"] = "manual", "the file has uncommitted changes"
        elif mode not in ("100644", "100755"):
            site["fix"], site["why"] = "manual", "the file is not a regular tracked file (symlink, submodule or missing)"
        elif not os.access(os.path.join(root, path), os.W_OK):
            site["fix"], site["why"] = "manual", "the file is read-only; the skill never changes permissions"
        elif not site["edits"]:
            site["fix"], site["why"] = "manual", "the tool's fix gave no edit to size or check"
        elif not _fixsites.valid_edits(site["edits"]):
            site["fix"], site["why"] = "manual", "the tool's edit is not a span of lines in the file, so it cannot be sized or checked"
        if site["fix"] == "manual":
            continue
        if path not in texts:
            texts[path] = _fixsites.source_text(root, path)
        tested, how = index.tested(path)
        if tested and tests["command"] is not None:
            tested, how = index.run_by(path, tests)
        public, public_why = _fixrisk.is_public(root, tracked_set, path, texts[path], site["line"])
        score, parts = _fixrisk.site_risk(site["changed_lines"], public, tested)
        site.update(tested=tested, tested_by=how, public_api=public, public_why=public_why, risk=score, risk_parts=parts,
                    blob=entries[path][1])
        if tests["command"] is None:
            site["disposition"], site["why"] = "one-at-a-time", "no test command is known, so no batch can be checked: " + tests["note"]
        elif not tested:
            site["disposition"], site["why"] = "one-at-a-time", how

    max_sites, max_lines = args.max_sites, args.max_lines
    groups: Dict[str, List[dict]] = {}
    for site in sites:
        if site["fix"] == "safe" and site["disposition"] == "manual":
            groups.setdefault(site["file"], []).append(site)
    files = [{"path": path, "sites": len(members), "lines": sum(s["changed_lines"] for s in members),
              "peak": max(s["risk"] for s in members), "total": sum(s["risk"] for s in members), "members": members}
             for path, members in groups.items()]
    packed, oversize = _fixrisk.pack(files, max_sites, max_lines)
    for entry in oversize:
        for site in entry["members"]:
            site["disposition"] = "one-at-a-time"
            site["why"] = (f"the file's {entry['sites']} fixes ({entry['lines']} changed lines) alone pass the batch cap "
                           f"of {max_sites} sites or {max_lines} lines")
    batches = []
    for number, group in enumerate(packed, 1):
        members = sorted((s for entry in group for s in entry["members"]), key=lambda s: (-s["risk"], s["file"], s["line"]))
        names = sorted(entry["path"] for entry in group)
        for site in members:
            site["disposition"], site["why"] = f"batch {number}", site["why"]
        batches.append({
            "number": number, "of": len(packed), "files": names,
            "counts": {"sites": len(members), "files": len(names), "changed_lines": sum(s["changed_lines"] for s in members)},
            "risk": {"peak": max(s["risk"] for s in members), "total": sum(s["risk"] for s in members)},
            "sites": members,
        })
    for batch in batches:
        names = batch["files"]
        argv = apply_argv(check["tool"], check, names, exe)
        batch["apply"] = {"argv": argv, "shell": quoted(argv) if argv else None}
        batch["blobs"] = {name: entries[name][1] for name in names}
        batch["commit_message"] = _config.COMMIT_TEMPLATE.format(
            rule_id=check["id"], summary=f"batch {batch['number']} of {batch['of']}, {plural(batch['counts']['sites'], 'site')} in "
                                         f"{plural(batch['counts']['files'], 'file')}")
        batch["revert_uncommitted"] = quoted(["git", "--literal-pathspecs", "checkout", "HEAD", "--", *names])
        batch["undo_commit"] = "git revert --no-edit <commit of this batch>"

    ranked = lambda items: sorted(items, key=lambda s: (-(s.get("risk") or 0), s["file"], s["line"]))
    single = ranked(s for s in sites if s["disposition"] == "one-at-a-time")
    manual = ranked(s for s in sites if s["fix"] == "manual")
    for site in sites:
        if site["fix"] == "manual":
            site.pop("edits", None)
    blockers = []
    if not tree["clean"]:
        blockers.append("the working tree is not clean")
    if rule_ledger["status"] != "accepted":
        blockers.append(not_accepted("the rule", rule_ledger["status"]))
    if tests["command"] is None:
        blockers.append("no single test command is known")
    if check["tool"] == "script":
        blockers.append("a project-written check has no fix")
    return {
        "plan_version": PLAN_VERSION, "kind": "batch-plan",
        "writes": "nothing in the repository; this plan is the only file written, outside it",
        "root": root, "prefix": prefix, "paths": "every path in this plan is written from root, which is where each command runs",
        "rule": check["id"], "scope": args.scope,
        "tool": {"name": check["tool"], "version": version, "path": exe, "refs": check["refs"]},
        "base": {"head": head, "tree": tree_id},
        "ledger": rule_ledger, "working_tree": tree, "tests": tests,
        "caps": {"max_sites": max_sites, "max_lines": max_lines},
        "counts": {"sites": len(sites), "safe": sum(s["fix"] == "safe" for s in sites),
                   "batched": sum(len(b["sites"]) for b in batches), "one_at_a_time": len(single), "manual": len(manual),
                   "out_of_scope": len(diagnostics) - len(inside), "excluded": dict(sorted(excluded.items()))},
        "batches": batches, "one_at_a_time": single, "manual": manual,
        "checks": check_list(max_lines), "f2_blockers": blockers,
    }


def check_list(max_lines: int) -> List[dict]:
    """The steps fixapply.py runs for each batch, in order. Any failed step stops the batch and restores its files."""
    return [
        {"step": 1, "name": "clean-start", "run": "git status --porcelain --untracked-files=no prints nothing and HEAD is base.head",
         "on_fail": "stop; change nothing"},
        {"step": 2, "name": "files-unchanged", "run": "git hash-object -- <file> equals batch.blobs[<file>] for every file of the batch",
         "on_fail": "stop; change nothing"},
        {"step": 3, "name": "tests-before", "run": "tests.command exits 0 on the unchanged tree", "on_fail": "stop; change nothing"},
        {"step": 4, "name": "apply", "run": "batch.apply.argv, on the batch's files only", "on_fail": "batch.revert_uncommitted"},
        {"step": 5, "name": "changed-lines-belong-to-reported-sites",
         "run": ("git diff --unified=0 --no-ext-diff --no-renames: only the batch's files changed, none added, deleted or "
                 "mode-changed, every hunk replaces or deletes lines inside the union of the edit spans of this batch's sites (a hunk "
                 f"that only adds lines is refused, so a fix that only inserts text is never planned as safe), and added plus deleted lines are at most {max_lines}"),
         "on_fail": "batch.revert_uncommitted"},
        {"step": 6, "name": "rule-check-again", "run": "the rule's tool, on the batch's files, no longer reports any site of the batch "
                                                          "and reports no site it did not report in this plan",
         "on_fail": "batch.revert_uncommitted"},
        {"step": 7, "name": "tests-after", "run": "tests.command exits 0", "on_fail": "batch.revert_uncommitted"},
        {"step": 8, "name": "commit", "run": "git commit of the batch's files only, message batch.commit_message; one commit per batch",
         "on_fail": "batch.revert_uncommitted"},
        {"step": 9, "name": "summary", "run": "list every batch with its commit and its one undo command, batch.undo_commit",
         "on_fail": ""},
    ]


# ---- text -----------------------------------------------------------------------------------------------------------

def render(result: dict, json_path: str) -> str:
    counts, caps = result["counts"], result["caps"]
    version = show(result["tool"]["version"]) or result["tool"]["name"]
    out = [f"Batch plan for {show(result['rule'])} ({version}) in {show(result['root'])}",
           "This is a plan only. This command writes only the plan file, outside the repository, and no step below has run.", ""]
    tree = result["working_tree"]
    out.append("Working tree: " + ("clean (tracked files)" if tree["clean"] else "NOT CLEAN: " + ", ".join(show(p) for p in (tree["dirty"] + tree["hidden"])[:SHOWN])))
    out.append("Ledger: " + ("none found." if result["ledger"]["status"] == "no ledger" else f"{result['rule']} is {result['ledger']['status']}."))
    out.append("Test command: " + (show(result["tests"]["command"]) if result["tests"]["command"] else "none (" + show(result["tests"]["note"]) + ")"))
    excluded = ", ".join(f"{n} {k}" for k, n in counts["excluded"].items()) or "none"
    out.append(f"Sites: {counts['sites']} reported in source; {counts['safe']} with a safe fix, {counts['batched']} batched, "
               f"{counts['one_at_a_time']} one at a time, {counts['manual']} manual. Left out: {excluded}; {counts['out_of_scope']} outside the rule's scope.")
    out.append(f"Cap per batch: {caps['max_sites']} sites or {caps['max_lines']} changed lines, whichever is reached first.")
    for batch in result["batches"]:
        out += ["", f"Batch {batch['number']} of {batch['of']}: {plural(batch['counts']['sites'], 'site')} in {plural(batch['counts']['files'], 'file')}, "
                    f"{batch['counts']['changed_lines']} changed lines, riskiest site {batch['risk']['peak']}, total risk {batch['risk']['total']}"
                + ("   <- riskiest, shown first" if batch["number"] == 1 else "")]
        for site in batch["sites"][:SHOWN * 2]:
            flags = ("public " if site["public_api"] else "") + site["tested_by"]
            out.append(f"  risk {site['risk']:>3}  {show(site['file'])}:{site['line']}  {show(site['rule'])}  [{show(flags)}]")
        if len(batch["sites"]) > SHOWN * 2:
            out.append(f"  ... and {len(batch['sites']) - SHOWN * 2} more in the JSON plan")
        out.append("  apply (fixapply.py): " + show(batch["apply"]["shell"]))
        out.append("  undo before commit: " + show(batch["revert_uncommitted"]) + "   undo after: " + batch["undo_commit"])
    for title, key in (("One at a time (never batched)", "one_at_a_time"), ("Manual (no safe fix)", "manual")):
        items = result[key]
        if items:
            out += ["", f"{title}: {len(items)}"]
            for site in items[:SHOWN]:
                out.append(f"  {show(site['file'])}:{site['line']}  {show(site['rule'])}: {show(site['why'])}")
            if len(items) > SHOWN:
                out.append(f"  ... and {len(items) - SHOWN} more in the JSON plan")
    if not result["batches"]:
        out += ["", "No batch: nothing here is safe, tested, clean and small enough to batch."]
    out += ["", "Checks fixapply.py runs for each batch, in order (none has run here):"]
    out += [f"  {c['step']}. {c['name']}: {show(c['run'])}" + (f". On failure: {c['on_fail']}" if c["on_fail"] else "") for c in result["checks"]]
    if result["f2_blockers"]:
        out += ["", "fixapply.py would refuse to start until: " + "; ".join(result["f2_blockers"]) + "."]
    out += ["", f"JSON plan: {show(json_path)}"]
    return "\n".join(out)


def write_plan(path: str, result: dict) -> None:
    real = os.path.realpath(path)
    temporary = f"{real}.tmp{os.getpid()}"
    try:
        with open(temporary, "w", encoding="utf-8") as handle:
            json.dump(result, handle, indent=2, ensure_ascii=False)
            handle.write("\n")
        os.replace(temporary, real)
    except OSError as error:
        try:
            os.unlink(temporary)
        except OSError:
            pass
        raise Refusal(f"--json {show(path)}: the plan could not be written ({show(error.strerror or error)}); nothing was changed in the repository") from None


def main(argv: List[str]) -> int:
    parser = argparse.ArgumentParser(description="Plan batches of safe fixes for one accepted rule (read-only, no network).")
    parser.add_argument("root")
    parser.add_argument("--rule", required=True, metavar="ID", help="the id of the check to plan fixes for")
    parser.add_argument("--checks", nargs="+", required=True, metavar="FILE", help="the catalog files detect.py takes")
    parser.add_argument("--json", required=True, metavar="PLAN.json", help="where to write the JSON plan; outside the repository")
    parser.add_argument("--scope", help="plan for this path inside the repository only")
    parser.add_argument("--max-sites", type=cap, default=DEFAULT_MAX_SITES,
                        help=f"sites per batch, 1 to {LIMIT_MAX_SITES} (default {DEFAULT_MAX_SITES})")
    parser.add_argument("--max-lines", type=cap, default=DEFAULT_MAX_LINES,
                        help=f"changed lines per batch, 1 to {LIMIT_MAX_LINES} (default {DEFAULT_MAX_LINES})")
    parser.add_argument("--allow-dirty", action="store_true", help="plan over uncommitted changes; the plan lists the blocker")
    parser.add_argument("--allow-unrecorded", action="store_true", help="plan for a rule the ledger does not hold as accepted")
    parser.add_argument("--allow-repo-code", action="store_true",
                        help="let eslint load the repository's own config (repository code); ask the user first")
    parser.add_argument("--timeout", type=int, default=300, help="seconds allowed per tool run")
    args = parser.parse_args(argv)
    if not 1 <= args.max_sites <= LIMIT_MAX_SITES:
        parser.error(f"--max-sites must be from 1 to {LIMIT_MAX_SITES}")
    if not 1 <= args.max_lines <= LIMIT_MAX_LINES:
        parser.error(f"--max-lines must be from 1 to {LIMIT_MAX_LINES}")
    try:
        problem = output_problem(args.root, args.json)
        if problem:
            raise Refusal(problem)
        checks = detect.load_checks(args.checks)
        check = next((c for c in checks if c["id"] == args.rule), None)
        if check is None:
            raise Refusal(f"no check {show(args.rule)} in {', '.join(show(p) for p in args.checks)}")
        result = plan(args.root, check, _fixsites.read_marks(args.checks), args)
        write_plan(args.json, result)
    except Refusal as refusal:
        print(f"fixplan: {refusal}", file=sys.stderr)
        return refusal.code
    except SystemExit as stop:
        if isinstance(stop.code, str):
            print(f"fixplan: {show(stop.code)}", file=sys.stderr)
            return 2
        raise
    print(render(result, args.json))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
