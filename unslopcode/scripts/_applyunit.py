"""One unit of work for fixapply.py: a batch, or one site, taken through the checks of references/batched-fixes.md.

The steps run in this order and the first that fails stops the unit. A step that fails after the tool has run puts the
unit's files back (_applyrestore.py): only after finding that HEAD is still the commit this run recorded, only the files that
still hold what the tool left (a file somebody else changed is left as it is and named), and then it proves the restoration.
A restoration that cannot be proved is not reported as done; what is left is named. A file whose change from before the run is
not only the fix's (a changed line outside the unit's sites, which may be the user's save) is not put back at all. Before the
tool runs, the state file gets a marker (_applyintent.py), so a run that is killed with no chance to clean up is recognised by
the next one; the marker is cleared only while HEAD is still the commit the unit started from.

    clean-start       HEAD is the recorded commit, git shows nothing changed, nothing is half done
    files-unchanged   each file is the blob the plan recorded, in the index, on disk and at HEAD
    sites-reported    the tool, run now on those files, reports exactly the plan's safe sites
    tests-before      the test command passes on the unchanged tree
    apply             the tool's safe fix, built here and not read from the plan, on these files only
    changed-lines     every changed line of the real diff lies in a reported site; nothing else changed; the cap holds
    rule-check-again  the tool no longer reports the unit's sites and reports nothing new
    tests-after       the test command passes, and it left every file as the fix did; the changed-lines check runs again
    commit            one commit of these files only, no hook run, nothing signed, nothing pushed

Standard library only.
"""
from __future__ import annotations

import hashlib
from typing import Callable, Dict, List, NamedTuple, Optional, Sequence, Set, Tuple

import _applycheck
import _applyexec
import _applygit
import _applyintent
import _applyplan
import _applyrestore
import _applystate
import _config
import _fixsites
import detect
import fixplan
from _applygit import FileSnapshot, GitError
from _applyrepo import Repo, listed
from _applyrestore import Restore, Written, safe_status

MAX_FILE_BYTES = _applyrestore.MAX_FILE_BYTES
TOOL_OK_CODES = (0, 1)  # ruff and eslint exit 1 when reports remain after a fix


class Unit(NamedTuple):
    kind: str  # "batch", "site", or "note" (the ledger note the run commits at its end)
    number: int  # the batch's number; 0 for a site or a note
    of: int
    files: Tuple[str, ...]  # written from the plan's root
    sites: Tuple[_applyplan.Site, ...]
    blobs: Dict[str, str]

    @property
    def label(self) -> str:
        if self.kind == "note":
            return "ledger note"
        return f"batch {self.number} of {self.of}" if self.kind == "batch" else f"one-at-a-time fix of {', '.join(s.id for s in self.sites)}"


class TestResult(NamedTuple):
    status: str  # pass, fail, timeout or error
    code: Optional[int]
    seconds: float


class UnitResult(NamedTuple):
    unit: Unit
    commit: Optional[str]
    step: str  # the step that failed, or "" when the unit was committed
    reason: str
    restore: Optional[Restore]  # None when the unit never touched the tree
    tests_before: str
    tests_after: str


class Run:
    """What one invocation of `apply` shares across its units."""

    def __init__(self, plan: _applyplan.Plan, repo: Repo, root: str, exe: str, version: str, report: _applystate.Report,
                 state: dict, head: str, tree: str, segments: List[List[str]], test_cwd: str, original_env: Dict[str, str],
                 tool_timeout: int, test_timeout: int):
        self.plan, self.repo, self.git, self.root = plan, repo, repo.git, root
        self.exe, self.version, self.report, self.state = exe, version, report, state
        self.head, self.tree = head, tree
        self.green_head: Optional[str] = None  # a HEAD at which the test command passed on a tree git showed clean
        self.segments, self.test_cwd, self.original_env = segments, test_cwd, original_env
        self.tool_timeout, self.test_timeout = tool_timeout, test_timeout
        self.interrupted = False  # a stop signal arrived while a commit was being made; the run stops after that unit
        self.commits_at_start = len(state["commits"])

    def top_path(self, name: str) -> str:
        return self.repo.prefix + name

    def save(self) -> None:
        self.repo.store.save(self.plan.digest, self.state)
        self.report.write(self.repo.store)

    def clear_intent(self, parent: str) -> None:
        """Clear the marker, but only while HEAD is still `parent`, the commit the unit started from.

        A HEAD that is anywhere else may be a commit this run made that it has not written down, and the marker is what lets the
        next `apply` and `undo` find it; so it stays, and they name the situation and do not guess.
        """
        try:
            now = self.git.head()[0]
        except GitError:
            now = ""
        if now == parent and self.state.get("intent") is not None:
            self.state["intent"] = None
            self.save()


class UnitFailure(Exception):
    def __init__(self, step: str, reason: str):
        super().__init__(reason)
        self.step, self.reason = step, reason


def say(text: str) -> None:
    """Print a progress line, and survive a closed terminal: the run goes on whether or not anybody can read it, as fixapply.emit does."""
    try:
        print(text, flush=True)
    except (OSError, ValueError):
        pass


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def safe_rules(plan: _applyplan.Plan) -> Set[str]:
    """The rules the plan found a safe site for, in a batch or one at a time."""
    return ({r for batch in plan.batches for s in batch.sites for r in s.rule.split(",")} | {r for s in plan.singles for r in s.rule.split(",")})


def tool_argv(plan: _applyplan.Plan, exe: str, files: Sequence[str]) -> List[str]:
    """The command that applies a unit's safe fix, built here from checked parts. The plan's own copy of it is never run.

    eslint fixes every rule it is given, so it is given the check's rules that are safe in the plan and no other: a rule whose
    fix the plan did not mark safe would have its sites rewritten too. (ruff separates the two itself, with --no-unsafe-fixes.)
    """
    if plan.tool == "ruff":
        return [exe, "check", "--isolated", "--select", ",".join(sorted(set(plan.refs))), "--fix", "--no-unsafe-fixes",
                "--no-cache", "--", *files]
    rules = [arg for ref in sorted(set(plan.refs) & safe_rules(plan)) for arg in ("--rule", f"{ref}: error")]
    if not rules:
        raise UnitFailure("apply", "none of the check's rules is one the plan found a safe site for, so the tool is not asked to fix anything")
    return [exe, "--fix", "--no-cache", *rules, "--", *files]


def guard_head(run: Run, expected: str, step: str) -> None:
    try:
        now = run.git.head()[0]
    except GitError:
        now = ""
    if now != expected:
        raise HeadMoved(step, f"HEAD is {now[:12] or 'unreadable'}, and this run recorded {expected[:12]}: something else moved it while this "
                              "command was running")


class HeadMoved(UnitFailure):
    """HEAD is not the commit this run recorded: nothing is restored, since what is there now is not this run's."""


def remember_group(run: Run, pid: int) -> None:
    """Write the process group of the fix tool or the test command that is running into the marker, so a run killed now can say which group may still be running."""
    intent = run.state.get("intent")
    if intent is not None:
        intent["pgid"] = pid
        run.save()


def run_tests(run: Run, title: str) -> TestResult:
    """The recorded test command, one process at a time, bounded; its output goes to the report and nowhere else."""
    import time
    started = time.monotonic()
    status, code = "pass", 0
    for segment in run.segments:
        left = run.test_timeout - (time.monotonic() - started)
        done = _applyexec.run(segment, run.test_cwd, _applyexec.test_env(run.original_env), max(left, 1.0),
                              started=lambda pid: remember_group(run, pid))
        run.report.output(f"{title}: {' '.join(segment)}", done.output, done.truncated,
                          f"exit {done.code}" + (", timed out" if done.timed_out else "") + (f", {done.error}" if done.error else ""))
        code = done.code
        if done.timed_out:
            status = "timeout"
        elif done.error:
            status = "error"
        elif done.code != 0:
            status = "fail"
        if status != "pass":
            break
    return TestResult(status, code, time.monotonic() - started)


def file_state(run: Run, files: Sequence[str]) -> Dict[str, FileSnapshot]:
    found = {}
    for name in files:
        try:
            found[name] = _applygit.snapshot(run.repo.top, name, MAX_FILE_BYTES)
        except OSError as error:
            raise UnitFailure("files-unchanged", f"{fixplan.show(name)}: cannot be read as an ordinary file ({error.strerror or error})") from None
    return found


def reported_sites(plan: _applyplan.Plan, exe: str, root: str, timeout: int, names: Sequence[str]) -> List[dict]:
    """The sites the tool reports now in these files (written from `root`), one per file and line, each with its safe flag.

    It is fixplan.py's own reading of the tool, restricted to the files, so the answer is comparable with the plan's sites.
    """
    check = {"id": plan.rule, "refs": list(plan.refs), "scope": {"paths": [], "exclude": []}}
    # The tool is asked as if every rule were marked safe, so what it reports is judged here against the plan's own safe sites: a site
    # whose rules are not all rules the plan found a safe site for (an eslint rule the plan did not mark safe) is not safe now either.
    safe = safe_rules(plan)
    try:
        found = _fixsites.merge(_fixsites.diagnostics_for(plan.tool, exe, root, check, None, timeout, True, list(names)))
        for item in found:
            if item["safe"] and not set(item["rule"].split(",")) <= safe:
                item["safe"] = False
        return found
    except detect.ToolFailure as error:
        raise UnitFailure("sites-reported", f"{plan.tool} could not report: {fixplan.show(error)}") from None


def reported(run: Run, names: Sequence[str]) -> List[dict]:
    return reported_sites(run.plan, run.exe, run.root, run.tool_timeout, names)


def sites_difference(unit: Unit, found: Sequence[dict]) -> str:
    """"" when the safe sites the tool reports in the unit's files are exactly the unit's sites, else what differs."""
    safe_now = {(d["file"], d["line"]) for d in found if d["safe"] and d["file"] in unit.files}
    wanted = {(s.file, s.line) for s in unit.sites}
    if safe_now == wanted:
        return ""
    return (f"the tool reports {len(safe_now)} safe sites in these files now and the plan has {len(wanted)}; "
            f"they differ at {listed(sorted(f'{f}:{n}' for f, n in safe_now ^ wanted))}")


def put_back(run: Run, files: Sequence[str], head_blobs: Dict[str, str], before: Dict[str, FileSnapshot], head: str, written: Written,
             suspect: Dict[str, str]) -> Restore:
    """The unit's files back to HEAD where they hold only the fix; no signal cuts it in two."""
    with _applyexec.critical(False):
        return _applyrestore.restore_unit(run.git, run.repo.top, run.tree, files, head_blobs, before, head, written, suspect)


def verified_tree(run: Run, step: str, head: str, files: Sequence[str], spans: Dict[str, Set[int]], cap: int,
                  before: Dict[str, FileSnapshot], expected: Optional[Dict[str, str]]) -> None:
    """The changed-lines check; with `expected` (the hashes of the files as the fix left them) the bytes must still be those."""
    problems = _applycheck.check_changes(run.git, files, spans, cap, before)
    if expected is not None:
        for name in files:
            try:
                if sha(_applygit.snapshot(run.repo.top, name, MAX_FILE_BYTES).data) != expected.get(name):
                    problems.append(f"{name}: its bytes changed after the fix was applied")
            except OSError:
                problems.append(f"{name}: cannot be read")
    if problems:
        raise UnitFailure(step, "; ".join(problems[:6]) + (f"; and {len(problems) - 6} more" if len(problems) > 6 else ""))


def begin_intent(run: Run, unit: Unit, files: Sequence[str], before: Dict[str, FileSnapshot]) -> None:
    """The marker, written before the first change, that lets the next run recognise this one if it is killed."""
    prints = {path: ("file", sha(held.data)) for path, held in before.items()}
    run.state["intent"] = _applyintent.start(unit.kind, unit.number, unit.of, unit.label, run.head, files, [s.id for s in unit.sites],
                                             {s.id: s.tested_by for s in unit.sites}, prints)
    run.save()


def note_written(run: Run, written: Written) -> None:
    intent = run.state["intent"]
    intent["written"] = {path: list(fp) for path, (fp, _) in written.items()}
    intent["stage"] = "tests"
    intent["pgid"] = None  # the fix tool has ended and its group is killed; the test command writes its own when it starts
    run.save()


def apply_unit(run: Run, unit: Unit) -> UnitResult:
    git, plan = run.git, run.plan
    files = [run.top_path(name) for name in unit.files]
    head_blobs = {path: unit.blobs[name] for name, path in zip(unit.files, files)}
    head = run.head
    before: Dict[str, FileSnapshot] = {}
    written: Written = {}
    suspect: Dict[str, str] = {}
    touched = False
    tests_before = tests_after = "not run"
    spans = {run.top_path(name): _applycheck.span_lines([e for s in unit.sites if s.file == name for e in s.edits]) for name in unit.files}
    step = "clean-start"
    try:
        guard_head(run, head, step)
        if git.status() or git.unfinished():
            raise UnitFailure(step, "git shows changes or an unfinished operation before the unit started")
        step = "files-unchanged"
        entries = git.entries(files)
        before = file_state(run, files)
        for name, path in zip(unit.files, files):
            mode, blob, stage = entries.get(path, ("", "", ""))
            if (mode not in _applycheck.REGULAR_MODES or stage != "0" or blob != unit.blobs[name] or git.blob_at("HEAD", path) != blob
                    or git.worktree_blob(path) != blob):
                raise UnitFailure(step, f"{fixplan.show(name)} is not the file the plan recorded (or not an ordinary tracked file)")
        step = "sites-reported"
        now = reported(run, unit.files)
        difference = sites_difference(unit, now)
        if difference:
            raise UnitFailure(step, difference)
        step = "tests-before"
        if run.green_head != head:
            # The baseline run, and each unit's run after its fix, passed on a tree git showed clean at the commit this one starts from.
            raise UnitFailure(step, "no passing test run is on record for this commit, so the unit does not start")
        tests_before = "pass"
        step = "apply"
        argv = tool_argv(plan, run.exe, unit.files)
        touched = True
        begin_intent(run, unit, files, before)
        try:
            done = _applyexec.run(argv, run.root, _applyexec.tool_env(), run.tool_timeout, started=lambda pid: remember_group(run, pid))
        finally:
            with _applyexec.critical(True):  # a stop signal waits until `suspect` is set: a restore never runs without that verdict
                written = _applyrestore.written_of(git, run.repo.top, files)  # what the tool left: the only bytes a restore may overwrite
                # And whose change it is, decided now from the diff against the bytes before the run: a changed line outside the unit's
                # sites may be a save made while the tool ran, and a file that has one is never put back over.
                suspect = _applyrestore.suspects(git, run.repo.top, files, spans, before, written)
        with _applyexec.critical(True):
            note_written(run, written)
        run.report.output(f"{unit.label} apply: {' '.join(argv)}", done.output, done.truncated,
                          f"exit {done.code}" + (", timed out" if done.timed_out else "") + (f", {done.error}" if done.error else ""))
        if done.timed_out or done.error or done.code not in TOOL_OK_CODES:
            raise UnitFailure(step, f"{plan.tool} " + ("timed out" if done.timed_out else done.error or f"exited {done.code}"))
        guard_head(run, head, step)
        step = "changed-lines"
        verified_tree(run, step, head, files, spans, plan.max_lines, before, None)
        step = "rule-check-again"
        after = reported(run, unit.files)
        before_counts, safe_counts, after_counts = {}, {}, {}
        for d in now:
            before_counts[d["file"]] = before_counts.get(d["file"], 0) + 1
            safe_counts[d["file"]] = safe_counts.get(d["file"], 0) + (1 if d["safe"] else 0)
        for d in after:
            after_counts[d["file"]] = after_counts.get(d["file"], 0) + 1
        if any(d["safe"] for d in after) or any(after_counts.get(n, 0) > before_counts.get(n, 0) - safe_counts.get(n, 0) for n in unit.files):
            raise UnitFailure(step, "the tool still reports a safe site, or reports a site the plan did not have, after the fix")
        step = "tests-after"
        expected = {path: fp[1] for path, (fp, _) in written.items() if fp[0] == "file"}
        result = run_tests(run, f"{unit.label} tests after")
        tests_after = result.status
        guard_head(run, head, step)
        if result.status != "pass":
            raise UnitFailure(step, f"the test command is not green after the fix ({result.status})")
        verified_tree(run, step, head, files, spans, plan.max_lines, before, expected)
        step = "commit"
        sha_new, tree_new = commit_unit(run, unit, files, head, before, written, tests_before, tests_after)
        run.head, run.tree, run.green_head = sha_new, tree_new, sha_new
        return UnitResult(unit, sha_new, "", "", None, tests_before, tests_after)
    except HeadMoved as failure:
        restore = put_back(run, files, head_blobs, before, head, written, suspect) if touched and before else Restore(
            False, failure.reason + "; nothing was restored", ())
        run.clear_intent(head)
        return UnitResult(unit, None, failure.step, failure.reason, restore, tests_before, tests_after)
    except PostCommit as failure:
        left = tuple(f"{state.strip()} {name}" for state, name in safe_status(git))
        return UnitResult(unit, None, failure.step, failure.reason, Restore(False, failure.reason, left), tests_before, tests_after)
    except UnitFailure as failure:
        restore = put_back(run, files, head_blobs, before, head, written, suspect) if touched else None
        run.clear_intent(head)
        return UnitResult(unit, None, failure.step, failure.reason, restore, tests_before, tests_after)
    except GitError as error:
        restore = put_back(run, files, head_blobs, before, head, written, suspect) if touched and before else None
        run.clear_intent(head)
        return UnitResult(unit, None, step, fixplan.show(error), restore, tests_before, tests_after)
    except KeyboardInterrupt:
        return interrupted_unit(run, unit, files, head_blobs, before, head, written, suspect, touched, tests_before, tests_after)


def interrupted_unit(run: Run, unit: Unit, files: Sequence[str], head_blobs: Dict[str, str], before: Dict[str, FileSnapshot], head: str,
                     written: Written, suspect: Dict[str, str], touched: bool, tests_before: str, tests_after: str) -> UnitResult:
    """A stop signal arrived. Whatever stage it caught the unit in, the files are put back or the commit is recorded, then the run stops."""
    git = run.git
    with _applyexec.critical(False):
        try:
            now = git.head()[0]
        except GitError:
            now = ""
        recorded = run.state["commits"][-1]["commit"] if run.state["commits"] else ""
        if now != head and now == recorded:
            # the commit was made and written down; only the delivery of the signal was held back until then
            run.head, run.tree = git.head()
            run.interrupted = True
            return UnitResult(unit, now, "", "", None, tests_before, tests_after)
        if now != head:
            commit = _applyintent.committed_by_it(git, run.state.get("intent") or {})
            if commit:
                _applyintent.adopt(git, run.state, commit)
                run.head, run.tree = git.head()
                run.save()
                return UnitResult(unit, None, "interrupted", f"the run was interrupted just after commit {commit[:12]} was made",
                                  Restore(True, f"nothing needed restoring: commit {commit[:12]} had already been made and is recorded, and the "
                                                "undo command below reverts it", ()), tests_before, tests_after)
        restore = (_applyrestore.restore_unit(git, run.repo.top, run.tree, files, head_blobs, before, head, written, suspect)
                   if touched and before else None)
        run.clear_intent(head)
        return UnitResult(unit, None, "interrupted", "the run was interrupted", restore, tests_before, tests_after)


def commit_unit(run: Run, unit: Unit, files: Sequence[str], head: str, before: Dict[str, FileSnapshot], written: Written, tests_before: str,
                tests_after: str) -> Tuple[str, str]:
    """One commit of the unit's files and nothing else. Returns the new commit and its tree.

    From the `git add` to the saved record no stop signal is acted on; one that arrives is delivered afterwards.
    """
    git = run.git
    guard_head(run, head, "commit")
    with _applyexec.critical(True):
        git.must("add", "--", *files, write=True)
        index = git.staged_changes()
        staged = {name for kind, old, new, name in index if kind == "M" and old == new}
        if staged != set(files) or len(index) != len(files):
            raise UnitFailure("commit", f"the index holds {listed(sorted(staged))}, which is not exactly this unit's files")
        held = git.entries(list(files))
        for path in files:
            if path in written and written[path][1] and held.get(path, ("", "", ""))[1] != written[path][1]:
                raise UnitFailure("commit", f"{path}: changed between the checks and the commit, so it is not committed")
        count = f"{len(unit.sites)} site{'' if len(unit.sites) == 1 else 's'} in {len(files)} file{'' if len(files) == 1 else 's'}"
        if unit.kind == "batch":
            summary = f"batch {unit.number} of {unit.of}, {count}"
            tests = "The tests passed before and after."
        elif unit.kind == "site":
            summary = f"one-at-a-time fix, {count}"
            tests = "The test command passed before and after, but no test is known to run these lines: it says nothing about them."
        else:
            summary = "ledger note, fixes applied by fixapply.py"
            tests = "It adds one dated note to the rule's history in the ledger; no decision or count moves."
        subject = _config.COMMIT_TEMPLATE.format(rule_id=run.plan.rule, summary=summary)
        applied = f"Applied by fixapply.py from plan {run.plan.digest[:12]}, with {run.plan.tool}'s safe fixes only. " if unit.kind != "note" else (
            f"Made by fixapply.py for plan {run.plan.digest[:12]}. ")
        body = (f"{applied}{tests}\n"
                "Undo this commit with git revert, or the whole run with the undo command fixapply.py printed.")
        intent = run.state["intent"]
        intent.update(stage="commit", subject=subject, pgid=None)
        run.save()
        done = git.run("commit", "--no-verify", "--no-gpg-sign", "-m", subject, "-m", body, write=True)
        reported_failure = ""
        if done.code:
            # git can fail, or run out of time, after the commit has landed. HEAD is read again: a commit that is this run's own (the
            # subject and the files it was making) is recorded below and the unit stops there; any other HEAD is not guessed at.
            made = _applyintent.committed_by_it(git, intent)
            if not made:
                try:
                    now = git.head()[0]
                except GitError:
                    now = ""
                moved = f"; HEAD is now {now[:12] or 'unreadable'}, not {head[:12]}, and it is not a commit this run made" if now != head else ""
                raise UnitFailure("commit", f"git commit failed: {fixplan.show(done.err) or 'exit ' + str(done.code)}{moved}")
            reported_failure = f"git commit reported a failure ({fixplan.show(done.err) or 'exit ' + str(done.code)}) although commit {made[:12]} was made"
        new, tree = git.head()
        # The commit is written down before it is checked, so the summary and the undo command cover it even if the check fails.
        record = {"kind": unit.kind, "batch": unit.number, "of": unit.of, "commit": new, "parent": head, "tree": tree,
                  "files": list(files), "sites": [s.id for s in unit.sites], "tested_by": {s.id: s.tested_by for s in unit.sites},
                  "before_blobs": {name: git.blob_at(head, name) for name in files}, "after_blobs": {name: git.blob_at(new, name) for name in files},
                  "tests_before": tests_before, "tests_after": tests_after, "subject": subject}
        run.state["commits"].append(record)
        run.state["intent"] = None
        run.save()
        problems = [reported_failure] if reported_failure else []
        parent = git.run("rev-parse", "--verify", "-q", f"{new}^").out.decode().strip()
        if parent != head:
            problems.append(f"the new commit's parent is {parent[:12]}, not {head[:12]}")
        changes = git.tree_changes(head, new)
        made = {name for kind, old, newmode, name in changes if kind == "M" and old == newmode}
        if made != set(files) or len(changes) != len(files):
            problems.append(f"the commit holds {listed(sorted(made))}, which is not exactly this unit's files")
        if git.status():
            problems.append("git still shows changes after the commit")
        if problems:
            raise PostCommit("commit", "; ".join(problems) + f"; the commit {new[:12]} was made, is recorded, and is left as it is")
    return new, tree


class PostCommit(UnitFailure):
    pass


class NoteRun:
    """Just enough of a Run to commit a ledger note after `undo`: its own scratch state, nothing written to the plan's state file."""

    def __init__(self, repo: Repo, rule: str, digest: str, tool: str, prefix: str, head: str, tree: str):
        import types
        self.repo, self.git = repo, repo.git
        self.plan = types.SimpleNamespace(rule=rule, digest=digest, tool=tool)
        self.prefix, self.head, self.tree = prefix, head, tree
        self.state: dict = {"commits": [], "intent": None}
        self.interrupted = False

    def top_path(self, name: str) -> str:
        return self.prefix + name

    def save(self) -> None:
        pass

    def clear_intent(self, parent: str) -> None:
        self.state["intent"] = None


def commit_note(run: Run, rel: str, write: Callable[[], None]) -> Tuple[Optional[str], str]:
    """Write the ledger note with `write` and commit it as its own commit. Returns (the commit or None, what to tell the user).

    The ledger must be tracked and unchanged (the tree was clean when the run began, and each unit left it so). The change is
    checked before the commit: only that file, only added lines. Whatever fails puts the file back (only if it still holds what
    was written) and leaves the commits already made alone.
    """
    git = run.git
    path = run.top_path(rel)
    try:
        guard_head(run, run.head, "ledger")
        held = git.entries([path]).get(path, ("", "", ""))
        if held[0] not in _applycheck.REGULAR_MODES or held[2] != "0" or git.blob_at("HEAD", path) != held[1] or git.worktree_blob(path) != held[1]:
            raise UnitFailure("ledger", "the ledger is not a tracked file that matches HEAD")
        if git.status() or git.unfinished():
            raise UnitFailure("ledger", "git shows changes or an unfinished operation before the note")
        before = file_state(run, [path])
    except (UnitFailure, GitError) as error:
        return None, f"the ledger is not committed to ({fixplan.show(getattr(error, 'reason', None) or error)})"
    unit = Unit("note", 0, 0, (rel,), (), {rel: held[1]})
    written: Written = {}
    try:
        begin_intent(run, unit, [path], before)
        try:
            write()
        finally:
            with _applyexec.critical(True):  # held off until `written` is set: the restore needs to know what the write left
                written = _applyrestore.written_of(git, run.repo.top, [path])
        note_written(run, written)
        status = git.status()
        if status != [(" M", path)]:
            raise UnitFailure("ledger", f"git shows {listed([f'{s.strip()} {n}' for s, n in status])} after the note, not just the ledger")
        added, deleted = 0, 0
        for entry in git.must("diff", "--numstat", "-z", "--no-renames", "HEAD", "--", path).split(b"\0"):
            if entry:
                first, _, rest = entry.partition(b"\t")
                second = rest.partition(b"\t")[0]
                if first == b"-" or second == b"-":
                    raise UnitFailure("ledger", "the ledger is shown as binary")
                added, deleted = int(first), int(second)
        if deleted or not added:
            raise UnitFailure("ledger", f"the note changed {deleted} existing lines and added {added}; a note only adds lines")
        new, tree = commit_unit(run, unit, [path], run.head, before, written, "n/a", "n/a")
        run.head, run.tree = new, tree
        return new, f"commit {new[:12]}"
    except KeyboardInterrupt:
        result = interrupted_unit(run, unit, [path], {path: held[1]}, before, run.head, written, {}, True, "n/a", "n/a")
        run.interrupted = True
        if result.commit:
            return result.commit, f"commit {result.commit[:12]}"
        return None, "the run was interrupted while the note was being made" + ("; the ledger was put back as it was" if result.restore and result.restore.ok else "")
    except (UnitFailure, GitError, OSError) as error:
        restore = put_back(run, [path], {path: held[1]}, before, run.head, written, {}) if not isinstance(error, PostCommit) else None
        if not isinstance(error, PostCommit):
            run.clear_intent(run.head)
        why = fixplan.show(getattr(error, "reason", None) or error)
        if isinstance(error, PostCommit):
            return None, f"the note's commit was made and is recorded, but it did not check out ({why}); the undo command reverts it"
        if restore is not None and not restore.ok:
            return None, f"the note could not be committed ({why}), and the ledger could not be put back: {fixplan.show(restore.text)}"
        return None, f"the note was not committed ({why})" + ("; the ledger was put back as it was" if restore is not None else "")
