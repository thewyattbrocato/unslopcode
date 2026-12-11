"""Apply the batch plan of one accepted rule, batch by batch, and undo it. This is the only script that edits the user's code.

    fixapply.py apply PLAN.json --yes-apply --run-tests [--site FILE:LINE ...] [--test-timeout S] [--tool-timeout S]
                                [--allow-repo-code] [--no-ledger]
    fixapply.py undo PLAN_HASH --repo DIR [--dry-run] [--ledger-note]

`apply` takes the JSON plan fixplan.py wrote and runs each batch, riskiest first, through the checks in
references/batched-fixes.md: the tool's own safe fix on the batch's files, a check that every changed line of the real diff
belongs to a reported site, the repository's own test command before and after, and one commit per batch. Any failed check
puts the batch's files back, proves it did, and stops. `--site` applies a site the plan lists as one at a time, on its own,
with the same checks and its own commit. `undo` reverts every commit of one plan, newest first, with `git revert`.

It refuses, before it writes anything, unless: --yes-apply and --run-tests are both given (running the repository's own test
command runs the user's code; the exact command is printed first), the repository is a git working tree on a branch with
nothing half done, no tracked file is changed and no file is untracked, a committer name and email are configured, the plan's
commit and tree are the repository's now, the plan's test command is the one the repository gives now, the tool is the one,
at the version, the plan used, and a baseline run of the tests passes. It never stashes, never runs `git clean`, never pushes,
runs no git hook and signs nothing. A line somebody else edits in a batch file outside the batch's sites, while the run works, is never overwritten by the restoration; a
closed terminal or a kill signal restores and reports; a kill that cannot be caught leaves a marker the next run reads.
Written for macOS and Linux (POSIX only) and tested on macOS only.
"""
from __future__ import annotations

import argparse
import copy
import datetime
import os
import re
import shlex
import sys
from pathlib import Path
from typing import Dict, List, Tuple

import _applycheck
import _applyexec
import _applygit
import _applyintent
import _applyplan
import _applyrepo
import _applystate
import _applyunit
import _config
import _fixsites
import fixplan
import inventory
import ledger
from _text import whole_number
from _applygit import GitError
from _applyrepo import EXIT_NO_TOOL, EXIT_REFUSED, EXIT_STOPPED, EXIT_UNVERIFIED, Refusal, listed
from _applyunit import Run, Unit, UnitResult, say

EXTENSIONS = {"ruff": (".py", ".pyi"), "eslint": (".js", ".jsx", ".mjs", ".cjs", ".ts", ".tsx", ".mts", ".cts")}
FORBIDDEN_PARTS = (".git", _config.LEDGER_DIR)
SITE = re.compile(r"^(?P<file>.+):(?P<line>[0-9]+)$", re.S)
HASH = re.compile(r"^[0-9a-f]{8,64}$")
SHOWN_SITES = 12
SHOWN_ROWS = 40


class Prepared:
    """Everything `apply` learns from the plan and the repository before it writes anything."""

    def __init__(self, **fields):
        self.__dict__.update(fields)


# ---- before anything is written -----------------------------------------------------------------------------------------

BEST_EFFORT = 'Do not edit the batch files while the fixes run: the check for an edit to the lines a fix changes is best effort, not a guarantee.'


def confirmation_text(plan: _applyplan.Plan, segments: List[List[str]], cwd: str, no_ledger: bool = False) -> str:
    lines = [f"fixapply will run the repository's own test command, which executes the repository's code, in {fixplan.show(cwd)}:"]
    lines += [f"  {fixplan.show(' '.join(segment))}" for segment in segments]
    lines.append(f"It will also run {plan.tool} to fix files and make git commits on the current branch. It pushes nothing.")
    ledger_file = f"{_config.LEDGER_DIR}/rules.yaml"
    if no_ledger:
        lines.append("--no-ledger: the ledger is not touched and no ledger commit is made.")
    else:
        lines.append(f"After at least one fix is committed it will also write one dated note to the history of {plan.rule} in {ledger_file} "
                     "(no decision, status or count changes) and, when git tracks the ledger, commit it as one more commit on the branch "
                     "(a ledger git does not track gets the note and no commit). --no-ledger skips this.")
    lines.append(BEST_EFFORT)
    return "\n".join(lines)


def check_files(plan: _applyplan.Plan, repo: _applyrepo.Repo, names: List[str]) -> None:
    """Every file a unit would change is a plain tracked source file of the tool's language, nowhere git or the ledger live."""
    git = repo.git
    wanted = EXTENSIONS.get(plan.tool, ())
    tops = [repo.prefix + name for name in names]
    for name, path in zip(names, tops):
        if any(part in FORBIDDEN_PARTS for part in path.split("/")) or inventory.classify_path(path) == "sensitive":
            raise Refusal(f"{fixplan.show(name)}: this command never changes a file under git's or the ledger's folders or a sensitive file")
        if not name.lower().endswith(wanted):
            raise Refusal(f"{fixplan.show(name)}: is not a file {plan.tool} fixes ({', '.join(wanted)})")
    everything = git.entries()
    links = [path for path, (mode, _, _) in everything.items() if mode == "160000"]
    attributes = git.filter_attributes(tops)
    for name, path in zip(names, tops):
        mode, _, stage = everything.get(path, ("", "", ""))
        if any(path.startswith(link + "/") for link in links) or mode == "160000":
            raise Refusal(f"{fixplan.show(name)}: is a submodule or inside one; a submodule is never changed from here")
        if mode not in _applycheck.REGULAR_MODES or stage != "0":
            raise Refusal(f"{fixplan.show(name)}: is not a tracked ordinary file in the index (mode {mode or 'none'}, stage {stage or 'none'})")
        if attributes.get(path, "unspecified") not in ("unspecified", "unset"):
            raise Refusal(f"{fixplan.show(name)}: carries a git filter attribute ({fixplan.show(attributes[path])}), such as LFS")
        try:
            held = _applygit.snapshot(repo.top, path, _applyunit.MAX_FILE_BYTES)
        except OSError as error:
            raise Refusal(f"{fixplan.show(name)}: cannot be changed ({error.strerror or error})") from None
        if held.data.startswith(_applygit.LFS_POINTER):
            raise Refusal(f"{fixplan.show(name)}: is a git LFS pointer, not the file")


def check_plan_against_files(plan: _applyplan.Plan, repo: _applyrepo.Repo, units: List[Unit], exe: str, root: str, timeout: int) -> None:
    """Before anything runs: each file is the blob the plan recorded, and the tool reports exactly the plan's safe sites in the files."""
    git = repo.git
    for unit in units:
        tops = [repo.prefix + name for name in unit.files]
        entries = git.entries(tops)
        for name, path in zip(unit.files, tops):
            blob = entries[path][1]
            if blob != unit.blobs[name] or git.blob_at("HEAD", path) != blob or git.worktree_blob(path) != blob:
                raise Refusal(f"{fixplan.show(name)} is not the file the plan recorded; the plan is stale, so make a new one with fixplan.py")
    try:
        found = _applyunit.reported_sites(plan, exe, root, timeout, sorted({name for unit in units for name in unit.files}))
    except _applyunit.UnitFailure as failure:
        raise Refusal(failure.reason, EXIT_NO_TOOL) from None
    for unit in units:
        difference = _applyunit.sites_difference(unit, found)
        if difference:
            raise Refusal(f"{unit.label}: {difference}; the plan does not match the tool or its settings now, so make a new one")


def parse_sites(plan: _applyplan.Plan, wanted: List[str]) -> List[_applyplan.Site]:
    found = []
    singles = {s.id: s for s in plan.singles}
    batched = {s.id for batch in plan.batches for s in batch.sites}
    for text in wanted:
        match = SITE.match(text)
        site = singles.get(text) if match else None
        if site is None:
            where = "is in a batch, which is applied as a batch" if text in batched else "is not a site the plan lists as one at a time"
            raise Refusal(f"--site {fixplan.show(text)} {where}")
        if site not in found:
            found.append(site)  # a site named twice counts once
    files = {s.file for s in found}
    if len(files) > 1:
        raise Refusal(f"--site names sites in {len(files)} files ({listed(sorted(files))}); one call fixes one file, so make one call for each file")
    for name in files:
        missing = sorted(set(plan.safe_sites[name]) - {s.id for s in found})
        if missing:
            raise Refusal(f"{fixplan.show(name)}: the tool's fix changes every safe site of a file in one pass, so name all of them with --site; "
                          f"also name {listed(missing)}")
    return found


def locate_tool(plan: _applyplan.Plan, repo: _applyrepo.Repo, root: str, allow_repo_code: bool) -> Tuple[str, str]:
    under = [p[len(repo.prefix):] for p in repo.git.parts("ls-files", "-z") if p.startswith(repo.prefix)]
    exe, version, note = _fixsites.locate(plan.tool, root, under, allow_repo_code)
    if exe is None:
        raise Refusal(f"{plan.tool} cannot run for {plan.rule}: {fixplan.show(note)}", EXIT_NO_TOOL)
    if os.path.realpath(exe) != os.path.realpath(plan.tool_path) or version != plan.tool_version:
        raise Refusal(f"{plan.tool} is {fixplan.show(exe)} at {fixplan.show(version) or 'an unknown version'} now, and the plan used "
                      f"{fixplan.show(plan.tool_path)} at {fixplan.show(plan.tool_version) or 'an unknown version'}; a fix may differ, so make a new plan")
    return exe, version


def prepare(args: argparse.Namespace) -> Prepared:
    if os.name != "posix":
        raise Refusal("fixapply.py runs on macOS and Linux only")
    try:
        plan = _applyplan.load(args.plan)
    except _applyplan.PlanError as error:
        raise Refusal(f"the plan cannot be used: {fixplan.show(error)}") from None
    if plan.tool == "script":
        raise Refusal("a project-written check has no fix to apply")
    if plan.tool == "ast-grep":
        raise Refusal("this command applies ruff and eslint fixes only: the plan does not carry the ast-grep rewrite, so it cannot be applied")
    if plan.command is None:
        raise Refusal("the plan has no test command, so no batch can be checked")
    if not plan.tree_clean or plan.blockers:
        raise Refusal("the plan lists blockers (" + "; ".join(fixplan.show(b) for b in plan.blockers) + "); make a plan without them")
    try:
        segments = _applyexec.split_test_command(plan.command)
    except ValueError as error:
        raise Refusal(fixplan.show(error)) from None
    root = os.path.realpath(plan.root)
    cwd = os.path.realpath(os.path.join(root, "" if plan.command_root == "." else plan.command_root))
    if cwd != root and not cwd.startswith(root + os.sep):
        raise Refusal("the plan's test folder is outside the plan's folder")
    print(confirmation_text(plan, segments, cwd, args.no_ledger), flush=True)
    if not (args.yes_apply and args.run_tests):
        raise Refusal("not run: give --yes-apply (change files and commit) and --run-tests (run the command above) to go ahead; "
                      "nothing was changed")
    repo = _applyrepo.open_repository(root, plan.prefix)
    if repo.store.live():
        raise _applystate.Locked("another fixapply.py is running on this repository (its lock is held); wait for it to finish")
    _applyrepo.refuse_hazards(repo.git)
    branch = _applyrepo.require_branch(repo.git)
    _applyrepo.require_identity(repo.git)
    state = repo.store.load(plan.digest)
    if state and state.get("intent"):
        problem = _applyintent.problem(repo.git, repo.top, state)
        if problem:
            raise Refusal(problem)
    problem = _applyrepo.chain_problem(repo.git, state, plan.base_head, plan.base_tree)
    if problem:
        raise Refusal(problem)
    extra = "; the ledger counts too: if it is the only change, commit it first" if (Path(root) / _config.LEDGER_DIR).exists() else ""
    if state and state["failures"] and not state["failures"][-1].get("restored", True):
        last = state["failures"][-1]
        extra += (f"; an earlier run of this plan stopped at {fixplan.show(last['step'])} and left {listed(last['left'])}: "
                  "its report in the state folder says what it did")
    _applyrepo.require_clean(repo.git, extra)
    try:
        fixplan.ledger_state(root, plan.rule, False)
    except fixplan.Refusal as error:
        raise Refusal(f"{error}; a rule is fixed only after the user accepts it") from None
    derived = fixplan.test_command(root, plan.scope)
    if derived["command"] != plan.command or (derived["root"] or ".") != plan.command_root:
        raise Refusal(f"the test command is {fixplan.show(derived['command'] or 'none')} now and the plan recorded {fixplan.show(plan.command)}; "
                      "it is not run, so make a new plan")
    if args.site:
        sites = parse_sites(plan, args.site)
        done = {s for c in (state["commits"] if state else []) for s in c["sites"]}
        if done & {s.id for s in sites}:
            raise Refusal("a named site was already fixed by an earlier run of this plan")
        units = [Unit("site", 0, 0, (sites[0].file,), tuple(sites), {sites[0].file: sites[0].blob})]
    else:
        finished = {c["batch"] for c in (state["commits"] if state else []) if c["kind"] == "batch"}
        failed = [f for f in (state["failures"] if state else []) if f.get("kind") == "batch"]
        if failed:
            raise Refusal(f"an earlier run of this plan stopped at batch {failed[-1]['batch']} ({fixplan.show(failed[-1]['step'])}); "
                          "it is not run past a failed batch, so deal with the cause and make a new plan")
        units = [Unit("batch", b.number, b.of, b.files, b.sites, b.blobs) for b in plan.batches if b.number not in finished]
        if not units:
            raise Refusal("the plan has no batch left to apply" if plan.batches else
                          "the plan has no batchable site (every safe site is one at a time: use --site, one site per call)")
    check_files(plan, repo, sorted({name for unit in units for name in unit.files}))
    exe, version = locate_tool(plan, repo, root, args.allow_repo_code)
    check_plan_against_files(plan, repo, units, exe, root, args.tool_timeout)
    head, tree = _applyrepo.head_of(repo.git)
    return Prepared(plan=plan, repo=repo, root=root, segments=segments, cwd=cwd, units=units, exe=exe, version=version, head=head,
                    tree=tree, branch=branch, state=state)


# ---- apply ---------------------------------------------------------------------------------------------------------------

def table(results: List[UnitResult]) -> List[str]:
    rows = [("unit", "commit", "sites", "files", "tests before", "tests after", "result")]
    starred = False
    for r in results[:SHOWN_ROWS]:
        star = "*" if r.unit.kind == "site" else ""
        starred = starred or (bool(star) and "pass" in (r.tests_before, r.tests_after))
        rows.append((f"{r.unit.label.split(' fix of')[0]}", (r.commit or "-")[:12], str(len(r.unit.sites)), str(len(r.unit.files)),
                     r.tests_before + (star if r.tests_before == "pass" else ""), r.tests_after + (star if r.tests_after == "pass" else ""),
                     "committed" if r.commit else f"stopped at {r.step}"))
    widths = [max(len(row[i]) for row in rows) for i in range(len(rows[0]))]
    lines = ["  " + "  ".join(cell.ljust(widths[i]) for i, cell in enumerate(row)).rstrip() for row in rows]
    if starred:
        lines.append("  * no test is known to run these lines, so a pass says nothing about them")
    return lines + ([f"  ... and {len(results) - SHOWN_ROWS} more units; the commits are in the state file and the undo command covers them all"] if len(results) > SHOWN_ROWS else [])


def emit(text: str, stream) -> None:
    """Print, and survive a closed terminal: after SIGHUP there may be nobody to read it, and the work above is already done."""
    try:
        print(text, file=stream, flush=True)
    except (OSError, ValueError):
        pass


def undo_command(top: str, digest: str) -> str:
    return " ".join(shlex.quote(part) for part in (sys.executable, "-B", os.path.abspath(__file__), "undo", digest, "--repo", top))


def summary(prep: Prepared, run: Run, results: List[UnitResult], report_path: str, ledger_line: str, noted: bool = False) -> List[str]:
    plan = prep.plan
    made = [r for r in results if r.commit]
    total = len(run.state["commits"])
    count = total - run.commits_at_start
    out = [f"fixapply: {count} commit{'' if count == 1 else 's'} made for {plan.rule} on branch {fixplan.show(prep.branch)} "
           f"(plan {plan.digest[:12]})" + (f": {count - 1} fix{'' if count == 2 else 'es'} and 1 ledger note" if noted else "")
           + (f"; {total} for this plan in all" if total != count else "")]
    if total:
        out += ["Undo everything this plan committed with this one command (git revert, newest first, no history rewritten):",
                "  " + undo_command(prep.repo.top, plan.digest)]
    else:
        out.append("Nothing was committed, so there is nothing to undo.")
    heuristic = [s for r in made if r.unit.kind == "batch" for s in r.unit.sites]
    alone = [s for r in made if r.unit.kind == "site" for s in r.unit.sites]
    if heuristic:
        out += ["", f"{len(heuristic)} site{'' if len(heuristic) == 1 else 's'} count as tested only by the plan's file-name and import hint. "
                    "That hint is not proof: the tests passed before and after, which does not show they run those lines. Review the diffs:"]
        out += [f"  {fixplan.show(s.id)}: {fixplan.show(s.tested_by) or 'no test named'}" for s in heuristic[:SHOWN_SITES]]
        if len(heuristic) > SHOWN_SITES:
            out.append(f"  ... and {len(heuristic) - SHOWN_SITES} more in the plan")
    if alone:
        out += ["", f"{len(alone)} site{'' if len(alone) == 1 else 's'} {'was' if len(alone) == 1 else 'were'} fixed on their own because no test is known to run "
                    "them. The tests passing before and after says nothing about those lines. Review the diff:"]
        out += [f"  {fixplan.show(s.id)}: {fixplan.show(s.tested_by) or 'untested'}" for s in alone[:SHOWN_SITES]]
    out += ["", *table(results)]
    for r in results:
        if r.commit:
            continue
        out += ["", f"Stopped at {r.unit.label}, step {r.step}: {fixplan.show(r.reason)}"]
        if r.restore is None:
            out.append("  Nothing in the working tree was changed by this step.")
        elif r.restore.ok:
            out.append(f"  {fixplan.show(r.restore.text)}.")
        else:
            out += [f"  STATE LEFT, NOT VERIFIED: {fixplan.show(r.restore.text)}",
                    "  This command changes nothing further. Look at `git status` and `git diff` before you do anything else."]
            if r.restore.left:
                out.append("  Left: " + listed(list(r.restore.left)))
            if r.restore.kept:
                out += ["  Your changes in those files were not touched. After you have looked at `git diff`, this puts them back as committed, "
                        "which throws away the fix's change and anything you added:",
                        "    " + " ".join(shlex.quote(part) for part in ["git", "-C", prep.repo.top, "checkout", "HEAD", "--", *r.restore.kept])]
    remaining = [s for s in plan.singles if s.id not in {i for c in run.state["commits"] for i in c["sites"]}]
    if remaining:
        out += ["", f"One at a time, not applied ({len(remaining)}); each is its own call and its own commit, "
                    "naming every safe site of its file: --site FILE:LINE --yes-apply --run-tests"]
        out += [f"  {fixplan.show(s.id)}  risk {s.risk}  ({fixplan.show(s.tested_by) or 'untested'})" for s in remaining[:SHOWN_SITES]]
    if run.interrupted:
        out += ["", "Interrupted: a stop signal arrived while the unit above was being committed; it was committed, and the run stopped there."]
    if ledger_line:
        out += ["", ledger_line]
    out += ["", f"Report (what each step ran, and the end of what each program printed): {fixplan.show(report_path)}"]
    return out


def record_in_ledger(prep: Prepared, run: Run, made: List[UnitResult], disabled: bool) -> Tuple[str, bool]:
    """Add the dated note to the rule's history and commit it in the plan's own chain. Returns (what to tell the user, committed)."""
    if disabled:
        return "Ledger: not updated (--no-ledger).", False
    if not made:
        return "", False
    sites = sum(len(r.unit.sites) for r in made)
    note = (f"fixes applied by fixapply.py: {len(made)} commit{'' if len(made) == 1 else 's'}, {sites} site{'' if sites == 1 else 's'} "
            f"(plan {prep.plan.digest[:12]})")
    path = Path(prep.root) / _config.LEDGER_DIR / "rules.yaml"

    def write() -> None:
        try:
            ledger.save(path, ledger.note_event(ledger.load_valid(path, strict=True), prep.plan.rule, datetime.date.today().isoformat(), note))
        except ledger.LedgerError as error:
            raise _applyunit.UnitFailure("ledger", str(error).splitlines()[0] if str(error) else "the ledger cannot be read") from None

    commit, message = _applyunit.commit_note(run, f"{_config.LEDGER_DIR}/rules.yaml", write)
    if commit:
        return (f"Ledger: a dated note was added to the history of {prep.plan.rule} and committed ({message}) as the plan's own last commit, "
                "so the next call and the undo need nothing from you."), True
    if message.startswith("the ledger is not committed to (the ledger is not a tracked file"):
        try:
            write()
        except (_applyunit.UnitFailure, OSError) as error:
            return f"Ledger: NOT updated ({fixplan.show(getattr(error, 'reason', None) or error)}); the commits stand.", False
        return (f"Ledger: a dated note was added to the history of {prep.plan.rule}. The ledger is not tracked by git here, so nothing was "
                "committed for it."), False
    return f"Ledger: NOT updated: {fixplan.show(message)}. The commits stand.", False


def cmd_apply(args: argparse.Namespace, original_env: Dict[str, str]) -> int:
    prep = prepare(args)
    plan, repo = prep.plan, prep.repo
    repo.store.acquire()
    try:
        state = repo.store.load(plan.digest)
        if state and state.get("intent"):
            problem = _applyintent.problem(repo.git, repo.top, state)
            if problem:
                raise Refusal(problem)
            state["intent"] = None  # a marker with nothing left behind it: the run that wrote it was killed before it changed anything
            repo.store.save(plan.digest, state)
        problem = _applyrepo.chain_problem(repo.git, state, plan.base_head, plan.base_tree)
        if problem:
            raise Refusal(problem)
        _applyrepo.require_clean(repo.git)
        report = _applystate.Report(plan.digest)
        state = state or _applystate.new_state(plan.digest, {
            "rule": plan.rule, "root": prep.root, "prefix": plan.prefix, "branch": prep.branch, "base_head": plan.base_head,
            "base_tree": plan.base_tree, "tool": plan.tool, "tool_version": plan.tool_version})
        run = Run(plan, repo, prep.root, prep.exe, prep.version, report, state, prep.head, prep.tree, prep.segments, prep.cwd, original_env,
                  args.tool_timeout, args.test_timeout)
        say(f"Baseline: running the test command on the unchanged tree ({len(prep.units)} unit{'' if len(prep.units) == 1 else 's'} to apply).")
        baseline = _applyunit.run_tests(run, "baseline tests")
        left = [f"{s.strip()} {n}" for s, n in repo.git.status()]
        if baseline.status != "pass" or left or repo.git.head()[0] != prep.head:
            path = report.write(repo.store)
            why = (f"the baseline test run is {baseline.status}, so nothing could be attributed to a fix" if baseline.status != "pass" else
                   "the test command changed the working tree on its own: " + listed(left) if left else "HEAD moved during the baseline run")
            raise Refusal(f"{why}. Nothing was applied; the detail is in {fixplan.show(path)}")
        run.green_head = prep.head
        state["baseline"] = {"result": "pass", "seconds": round(baseline.seconds, 1), "head": prep.head}
        run.save()
        results: List[UnitResult] = []
        for unit in prep.units:
            say(f"{unit.label}: {len(unit.sites)} site{'' if len(unit.sites) == 1 else 's'} in {len(unit.files)} file{'' if len(unit.files) == 1 else 's'}")
            result = _applyunit.apply_unit(run, unit)
            results.append(result)
            if result.commit:
                say(f"  committed {result.commit[:12]}")
                if run.interrupted:
                    break
                continue
            state["failures"].append({"kind": unit.kind, "batch": unit.number, "sites": [s.id for s in unit.sites], "step": result.step,
                                      "reason": result.reason[:500], "restored": result.restore is None or result.restore.ok,
                                      "left": list(result.restore.left) if result.restore else []})
            report.add(f"{unit.label} stopped at {result.step}", result.reason + (f"\n{result.restore.text}" if result.restore else ""))
            run.save()
            break
        path = report.write(repo.store)
        stopped_by_signal = run.interrupted or any(r.step == "interrupted" for r in results)
        if stopped_by_signal:
            ledger_line, noted = ("Ledger: not updated (the run was interrupted)." if not args.no_ledger else "Ledger: not updated (--no-ledger)."), False
        else:
            ledger_line, noted = record_in_ledger(prep, run, [r for r in results if r.commit], args.no_ledger)
        emit("\n".join(summary(prep, run, results, path, ledger_line, noted)), sys.stdout)
        failed = [r for r in results if not r.commit]
        if not failed:
            return EXIT_STOPPED if run.interrupted else 0
        return EXIT_STOPPED if (failed[0].restore is None or failed[0].restore.ok) else EXIT_UNVERIFIED
    finally:
        repo.store.release()


# ---- undo ----------------------------------------------------------------------------------------------------------------

REVERTS_LINE = re.compile(r"This reverts commit ([0-9a-f]{40,64})")


def by_hand_command(git: _applygit.Git, commits: List[dict], head: str) -> str:
    """The `git revert` line to give for `commits` (oldest first), without any that a commit after the last of them already reverts.

    An undo that was killed after a revert and before it wrote that revert down would otherwise name the reverted commit again, and
    reverting it twice puts its change back. git revert says which commit it reverts in its message, and that is what is read.
    """
    newest = commits[-1]["commit"]
    reverted = set()
    if git.run("merge-base", "--is-ancestor", newest, head).code == 0:
        reverted = set(REVERTS_LINE.findall(git.run("log", "--format=%B", f"{newest}..{head}").out.decode("utf-8", "replace")))
    left = [c["commit"][:12] for c in reversed(commits) if c["commit"] not in reverted]
    if not left:
        return "Every commit of this plan already has a revert after it; look at `git log`."
    return "To revert by hand, newest first: git revert " + " ".join(left)


def undo_plan(repo: _applyrepo.Repo, state: dict) -> Tuple[List[dict], str]:
    """The code commits `undo` would revert, newest first (the ledger note is a record, not reverted), after checking that reverting them is exact; Refusal says why not."""
    git = repo.git
    commits = [c for c in state["commits"] if c["kind"] != "note" and c["commit"] not in state["undone"]]
    if not commits:
        raise Refusal("every commit of this plan was already undone, or none was made; there is nothing to undo")
    parent = state["base_head"]
    for item in state["commits"]:
        found = git.run("rev-parse", "--verify", "-q", f"{item['commit']}^")
        if not git.commit_exists(item["commit"]) or found.out.decode().strip() != parent:
            raise Refusal("the state of this plan does not match the commits in the repository, so it is not used")
        parent = item["commit"]
    last = commits[-1]["commit"]
    head, tree = _applyrepo.head_of(git)
    touched = sorted({name for c in commits for name in c["files"]})
    exact = head == state["commits"][-1]["commit"]
    by_hand = by_hand_command(git, commits, head)
    if not exact:
        if git.run("merge-base", "--is-ancestor", last, head).code != 0:
            raise Refusal(f"HEAD ({head[:12]}) does not come after the last commit of this plan ({last[:12]}); it moved somewhere else, "
                          f"so reverting here is not safe. {by_hand}")
        if git.text("rev-list", "--merges", "--count", f"{last}..{head}") != "0":
            raise Refusal(f"there is a merge after the last commit of this plan, so reverting is not safe. {by_hand}")
        moved = set(git.parts("diff", "--name-only", "-z", "--no-renames", last, head, "--"))
        if moved & set(touched):
            raise Refusal(f"later commits changed {listed(sorted(moved & set(touched)))}, which this plan's commits changed too; "
                          f"revert by hand so you can resolve it. {by_hand}")
    if git.parts("diff", "--cached", "--name-only", "-z", "--"):
        raise Refusal("the index holds staged changes; commit or unstage them first")
    dirty = [name for _, name in git.status() if name in touched]
    if dirty:
        raise Refusal(f"{listed(dirty)} has uncommitted changes and a revert would overwrite them")
    return list(reversed(commits)), ("exact" if exact else "later")


def cmd_undo(args: argparse.Namespace, original_env: Dict[str, str]) -> int:
    if os.name != "posix":
        raise Refusal("fixapply.py runs on macOS and Linux only")
    if not HASH.match(args.plan_hash):
        raise Refusal("the plan hash is the hex id fixapply printed (at least 8 characters)")
    repo = _applyrepo.open_repository(args.repo, None)
    found = repo.store.find(args.plan_hash)
    if len(found) != 1:
        raise Refusal(f"no state of a plan begins with {args.plan_hash} in this repository" if not found else
                      f"{len(found)} plans begin with {args.plan_hash}; give more of the hash")
    digest = found[0]
    git = repo.git
    _applyrepo.refuse_hazards(git)
    _applyrepo.require_branch(git)
    _applyrepo.require_identity(git)
    repo.store.acquire()
    try:
        state = repo.store.load(digest)
        found_line = ""
        if state.get("intent"):
            bad = _applyintent.shape_problem(state["intent"])
            if bad:
                raise Refusal(bad)
            if args.dry_run:
                state = copy.deepcopy(state)
            commit = _applyintent.committed_by_it(git, state["intent"])
            if commit:
                _applyintent.adopt(git, state, commit)
                found_line = (f"fixapply undo: commit {commit[:12]} was made by a run that was interrupted before it wrote the commit down; "
                              "it is part of this plan and is reverted with the rest.")
            else:
                problem = _applyintent.problem(git, repo.top, state)
                if problem:
                    raise Refusal(problem)
                state["intent"] = None
            if not args.dry_run:
                repo.store.save(digest, state)
        reverts, how = undo_plan(repo, state)
        if found_line:
            print(found_line, flush=True)
        head, tree = _applyrepo.head_of(git)
        if args.dry_run:
            print(f"fixapply undo (dry run): would revert {len(reverts)} commit{'' if len(reverts) == 1 else 's'}, newest first "
                  f"({'HEAD is the last commit of the plan' if how == 'exact' else 'later commits touch other files'}):")
            print("\n".join(f"  {c['commit'][:12]}  {fixplan.show(c['subject'])}" for c in reverts))
            return 0
        done = 0
        for item in reverts:
            before = git.head()[0]
            result = git.run("revert", "--no-edit", "--no-gpg-sign", item["commit"], write=True)
            after = git.head()[0]
            if result.code or after == before:
                halted = bool(git.unfinished())
                conflicted = git.parts("diff", "--name-only", "--diff-filter=U", "-z", "--") if halted else []
                if halted:
                    git.run("revert", "--abort", write=True)
                what = (f"batch {item['batch']} of {item['of']}" if item["kind"] == "batch" else f"the one-at-a-time fix of {', '.join(item['sites'])}")
                where = f"; the conflict is in {listed(conflicted)}" if conflicted else ""
                rest = " ".join(c["commit"][:12] for c in reverts[done:])
                print(f"fixapply undo: STOPPED after {done} of {len(reverts)} reverts: git could not revert {item['commit'][:12]}, {what} "
                      f"({fixplan.show(result.err)}){where}.{' The revert was aborted.' if halted else ''} HEAD is {git.head()[0][:12]}; look at `git status` and `git log` "
                      f"before doing anything else. To revert the rest by hand, newest first: git revert {rest}")
                return EXIT_UNVERIFIED
            state["undone"].append(item["commit"])
            repo.store.save(digest, state)
            done += 1
        first = {}
        for c in state["commits"]:
            if c["kind"] != "note":
                for name in c["files"]:
                    first.setdefault(name, c["before_blobs"][name])
        wrong = [name for name, blob in first.items() if git.blob_at("HEAD", name) != blob]
        kept = {name for c in state["commits"] if c["kind"] == "note" for name in c["files"]}
        differs = set(git.parts("diff", "--name-only", "-z", "--no-renames", state["base_tree"], "HEAD", "--"))
        back = how == "exact" and differs <= kept
        print(f"fixapply undo: {done} commit{'' if done == 1 else 's'} reverted with git revert, newest first; no history was rewritten.")
        if wrong:
            print(f"NOT VERIFIED: {listed(wrong)} does not hold the contents it had before the plan; look at git diff {state['base_head'][:12]} HEAD.")
            return EXIT_UNVERIFIED
        print("Verified: every file the plan changed holds the contents it had before it" +
              (f", and HEAD's tree is the tree the plan started from ({state['base_tree'][:12]})" + (", except the ledger, which keeps its note." if differs else ".") if back else "."))
        if not args.ledger_note:
            print("Ledger: no note was written. Add --ledger-note to record the undo in the ledger, as its own commit.")
            return 0
        # The ledger of the repository this command was pointed at (its top and the folder the plan ran in), not the path written
        # down at apply time: in a copy of the repository the recorded path is the original's.
        path = Path(repo.top) / state["prefix"] / _config.LEDGER_DIR / "rules.yaml"
        note = f"fixes undone by fixapply.py: {done} commit{'' if done == 1 else 's'} reverted (plan {digest[:12]})"

        def write() -> None:
            try:
                ledger.save(path, ledger.note_event(ledger.load_valid(path, strict=True), state["rule"], datetime.date.today().isoformat(), note))
            except ledger.LedgerError as error:
                raise _applyunit.UnitFailure("ledger", str(error).splitlines()[0] if str(error) else "the ledger cannot be read") from None

        head_now, tree_now = _applyrepo.head_of(git)
        noter = _applyunit.NoteRun(repo, state["rule"], digest, state["tool"], state["prefix"], head_now, tree_now)
        commit, message = _applyunit.commit_note(noter, f"{_config.LEDGER_DIR}/rules.yaml", write)
        if commit:
            print(f"Ledger: a dated note was added to the history of {state['rule']} and committed ({message}) as its own commit.")
            return 0
        print(f"Ledger: NOT updated: {fixplan.show(message)}. The undo itself is done and verified.")
        return 0
    finally:
        repo.store.release()


# ---- command line --------------------------------------------------------------------------------------------------------

def bounded(low: int, high: int):
    def parse(value: str) -> int:
        number = whole_number(value)
        if number is None:
            raise argparse.ArgumentTypeError(f"{value!r} is not a whole number")
        if not low <= number <= high:
            raise argparse.ArgumentTypeError(f"must be from {low} to {high}")
        return number
    return parse


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Apply the batch plan of one accepted rule, one commit per batch, and undo it.", allow_abbrev=False)
    commands = parser.add_subparsers(dest="command", required=True)
    apply = commands.add_parser("apply", help="apply a plan's batches (or one site) with the checks, tests and commits", allow_abbrev=False)
    apply.add_argument("plan", metavar="PLAN.json", help="the JSON plan fixplan.py wrote")
    apply.add_argument("--yes-apply", action="store_true", help="agree that files are changed and commits are made on the current branch")
    apply.add_argument("--run-tests", action="store_true", help="agree that the repository's own test command is run (it executes the repository's code)")
    apply.add_argument("--site", action="append", metavar="FILE:LINE", help="apply a site the plan lists as one at a time (name every safe site of its file)")
    apply.add_argument("--test-timeout", type=bounded(1, 86400), default=900, metavar="SECONDS", help="seconds the test command may run per run (default 900)")
    apply.add_argument("--tool-timeout", type=bounded(1, 3600), default=300, metavar="SECONDS", help="seconds the fix tool may run per run (default 300)")
    apply.add_argument("--allow-repo-code", action="store_true", help="let eslint load the repository's own config (repository code); ask the user first")
    apply.add_argument("--no-ledger", action="store_true", help="do not add a note about the applied fixes to the ledger")
    undo = commands.add_parser("undo", help="revert every commit of a plan with git revert, newest first", allow_abbrev=False)
    undo.add_argument("plan_hash", metavar="PLAN_HASH", help="the hash fixapply printed (the start of it is enough)")
    undo.add_argument("--repo", required=True, metavar="DIR", help="the repository, or a folder in it")
    undo.add_argument("--dry-run", action="store_true", help="say what would be reverted and change nothing")
    undo.add_argument("--ledger-note", action="store_true", help="also add a dated note about the undone fixes to the ledger and commit it as its own commit")
    return parser


def scrub_environment() -> Dict[str, str]:
    """Return the environment as it was, and leave this process one with no git variable but the user's global config file.

    The library code this script borrows from fixplan.py starts git too; with this, nothing it starts can be pointed at another
    repository, read a system config or ask a question.
    """
    original = dict(os.environ)
    for name in list(os.environ):
        if name.startswith("GIT_") and name != "GIT_CONFIG_GLOBAL":
            del os.environ[name]
    os.environ["GIT_CONFIG_NOSYSTEM"] = "1"
    return original


def interrupted(*_: object) -> None:
    raise KeyboardInterrupt


def main(argv: List[str]) -> int:
    args = build_parser().parse_args(argv)
    original = scrub_environment()
    _applyexec.catch_terminating(interrupted)
    try:
        return cmd_apply(args, original) if args.command == "apply" else cmd_undo(args, original)
    except Refusal as refusal:
        print(f"fixapply: {refusal}", file=sys.stderr)
        return refusal.code
    except _applystate.StateError as error:
        print(f"fixapply: {error}", file=sys.stderr)
        return EXIT_REFUSED
    except GitError as error:
        print(f"fixapply: {fixplan.show(error)}", file=sys.stderr)
        return EXIT_REFUSED
    except SystemExit as stop:
        if isinstance(stop.code, str):
            print(f"fixapply: {fixplan.show(stop.code)}", file=sys.stderr)
            return EXIT_REFUSED
        raise
    except OSError as error:
        emit(f"fixapply: a file could not be read or written ({fixplan.show(error.strerror or error)}). Look at `git status` and `git log` before you "
             "do anything else: a commit or a change may have been made.", sys.stderr)
        return EXIT_UNVERIFIED
    except KeyboardInterrupt:
        emit("fixapply: interrupted. Look at `git status` before you do anything else: a batch that was running was restored "
             "if it could be, and what it left is in the report.", sys.stderr)
        return 130


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
