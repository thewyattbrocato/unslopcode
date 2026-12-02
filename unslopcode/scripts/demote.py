"""Offer to demote a rule on evidence, and move it out of AGENTS.md into a skill (and back).

    demote.py candidates [--repo DIR] [--file LEDGER] [--user-packs DIR] [--json]
    demote.py move ID    [--repo DIR] [--file LEDGER] [--user-packs DIR] [--skills-dir DIR] [--date D] [--note TEXT] [--write]
    demote.py promote ID [--repo DIR] [--file LEDGER] [--skills-dir DIR] [--date D] [--note TEXT] [--write]

Demoting a rule means taking its one line out of the managed block of AGENTS.md, which every session reads, and writing
its full text, source and rationale into a skill file the agent loads on demand. `candidates` is read-only. `move` and
`promote` show their change and write nothing unless --write is given, and they only run after the user's explicit yes.

The trigger is DEMOTE_TRIGGER below: a provisional owner-delegated default that the owner may change. A rule is offered
only when its own history shows it was accepted (and so exported), then skipped or deviated at least `min_decisions`
times over at least `min_sessions` distinct sessions, a session being a distinct calendar day, with no accepted decision
after the first of them, and is skipped or deferred now (a retired or proposed rule is never offered or moved). The
evidence is the ledger's history alone: it does not matter whether `export.py --write` has already taken the rule's line
out of the block. A deviation is a skipped decision that carries a reason, so it is one
decision, counted once. Deferred decisions, a waiver, another rule's counts and a count without dated history do not count.

A rule an org pack requires (see _packs.py) is never offered and `move` refuses it, whether or not a waiver stands: a
demote takes it out of the always-on block, which a required rule must stay in. A pack that cannot be read stops both.
`promote` is not held back: it only brings a rule back.

A demote changes up to three files: the skill file (<skills dir>/demoted-rules/SKILL.md, default .claude/skills), AGENTS.md
(only the rule's one line inside the managed block, when the block still carries it; a missing AGENTS.md or block, or a line
an export already dropped, leaves nothing to remove and AGENTS.md is not written) and the ledger (status demoted, with the
date, where it went and whether a block line was removed; no decision is counted). Everything is checked before the first write; each write is a temporary file and an atomic rename, preceded
by a check that the file is still what was read; a failure part-way puts the earlier writes back. Nothing is written
outside the repository root, and no symlink is followed or written through. `promote` is the undo: when a line was removed it puts the line
back at its place in the block byte for byte, and when none was it leaves AGENTS.md alone; it removes the section (and the skill file when nothing else is in it), and
records the rule as accepted again, which counts as an accepted decision. A tool check is never changed: an enforced rule
has no line of its own in the block, so it cannot be demoted.
"""
from __future__ import annotations

import argparse
import datetime
import difflib
import json
import re
import shlex
import stat
import sys
from pathlib import Path
from typing import List, NamedTuple, Optional, Tuple

import _packs
import export
import ledger
from _config import BLOCK_BEGIN, BLOCK_END, DEFAULT_SKILLS_DIR, DEMOTED_SKILL, LINE_MARKER, RULE_BEGIN, RULE_END, SKILL_MARKER

AGENTS = export.AGENTS
SKILL_FILE = "SKILL.md"
SKILLS_DIR_PATTERN = re.compile(r"[A-Za-z0-9_.@+-]+(/[A-Za-z0-9_.@+-]+)*")
DESCRIPTION_MAX = 1000  # the Agent Skills limit is 1024
OWNED = re.compile(r"\A---(\r?\n)name: " + re.escape(DEMOTED_SKILL) + r"\r?\ndescription: ([^\r\n]*)\r?\n")
NOTE_WHERE = re.compile(r"moved to ([^\s;]+)")
HEADING = re.compile(r"^## ([a-z][a-z0-9]*(?:-[a-z][a-z0-9]*)+-[0-9]{3}): ([^\r\n]*)(?=\r?\n|\Z)", re.MULTILINE)


class Trigger(NamedTuple):
    min_decisions: int
    min_sessions: int


# PROVISIONAL OWNER-DELEGATED DEFAULT: the owner delegated this choice and may change it. It is the only place the
# numbers are written; the code, the reference and the tests all read them from here.
DEMOTE_TRIGGER = Trigger(min_decisions=3, min_sessions=2)


class DemoteError(Exception):
    def __init__(self, problems):
        self.problems = [problems] if isinstance(problems, str) else list(problems)
        super().__init__("\n".join(self.problems))


class Evidence(NamedTuple):
    decisions: List[Tuple[str, str]]  # (date, "skipped" or "deviated"), in history order
    sessions: List[str]  # the distinct days of those decisions, sorted
    accepted_before: bool  # an accepted decision before the first of them: it was accepted, so it was exported
    accepted_since: bool  # an accepted decision after the first of them


def evidence(rule: dict) -> Evidence:
    """What the rule's own history says. Only an entry that enters skipped from another status is a decision; a deferral,
    a move to skipped from skipped (adding a reason) and every other entry are not."""
    decisions: List[Tuple[str, str]] = []
    accepted_before = accepted_since = False
    for entry in rule.get("history") or []:
        match = ledger.TRANSITION.fullmatch(entry["summary"])
        if match is None:
            continue
        source, target, tagged = match.group(1), match.group(2), bool(match.group(3))
        if source == target:
            continue
        if target == "skipped":
            decisions.append((entry["date"], "deviated" if tagged else "skipped"))
        elif target == "accepted":
            if decisions:
                accepted_since = True
            else:
                accepted_before = True
    return Evidence(decisions, sorted({date for date, _ in decisions}), accepted_before, accepted_since)


def shortfall(rule: dict, found: Evidence) -> Optional[str]:
    """Why the evidence does not meet the trigger, or None when it does."""
    if rule["status"] not in ("skipped", "deferred"):
        return f"its status is {rule['status']}; only a rule that is skipped or deferred now is offered"
    if found.accepted_since:
        return "it was accepted after the first of those decisions"
    if not found.accepted_before:
        return "its history shows no accepted decision before the first of those, so it was never accepted and exported"
    if len(found.decisions) < DEMOTE_TRIGGER.min_decisions:
        return f"{len(found.decisions)} skipped or deviated decisions in its history, {DEMOTE_TRIGGER.min_decisions} needed"
    if len(found.sessions) < DEMOTE_TRIGGER.min_sessions:
        return f"those decisions fall on {len(found.sessions)} day(s), {DEMOTE_TRIGGER.min_sessions} needed"
    return None


# ---- AGENTS.md ---------------------------------------------------------------------------------------------------

class Snapshot(NamedTuple):
    path: Path
    original: Optional[bytes]


def read_file(path: Path, label: str) -> Optional[bytes]:
    """The bytes of a regular file, None when there is none; a symlink or anything else is refused."""
    if path.is_symlink():
        raise DemoteError(f"{label}: is a symlink; refusing to read or write through it")
    if not path.exists():
        return None
    if not path.is_file():
        raise DemoteError(f"{label}: not a regular file")
    try:
        return path.read_bytes()
    except OSError as error:
        raise DemoteError(f"{label}: cannot read it: {error.strerror or error}") from None


def decode(data: bytes, label: str) -> str:
    try:
        return data.decode("utf-8")
    except UnicodeDecodeError:
        raise DemoteError(f"{label}: not valid UTF-8") from None


def read_agents(root: Path, required: bool = True) -> Snapshot:
    path = root / AGENTS
    data = read_file(path, AGENTS)
    if data is None and required:
        raise DemoteError(f"{AGENTS}: no such file; there is no managed block to move a rule out of")
    return Snapshot(path, data)


def locate(text: str) -> Optional[Tuple[int, int, List[str]]]:
    """The managed block as (start, end, lines), None when the file has none; markers that are not exactly one pair are refused."""
    try:
        span = export.block_span(text)
    except export.ExportError as error:
        raise DemoteError(error.problems) from None
    return None if span is None else (span[0], span[1], text[span[0]:span[1]].split("\n"))


def block_of(text: str) -> Tuple[int, int, List[str]]:
    found = locate(text)
    if found is None:
        raise DemoteError(f"{AGENTS} has no managed block ({BLOCK_BEGIN} ... {BLOCK_END}); there is nothing to move a rule out of")
    return found


def rule_lines(segments: List[str], rule_id: str) -> List[int]:
    """Indexes of the block lines that are this rule's: `- ... (id)`; a line with a longer id at its end is not."""
    return [index for index, segment in enumerate(segments)
            if segment.rstrip("\r").startswith("- ") and segment.rstrip("\r").endswith(f" ({rule_id})")]


def require_writable(path: Path, label: str) -> None:
    if not stat.S_IMODE(path.stat().st_mode) & 0o222:
        raise DemoteError(f"{label}: read-only; make it writable first, nothing was changed")


# ---- the skill file ----------------------------------------------------------------------------------------------

def skill_path(root: Path, skills_dir: str) -> Path:
    """<root>/<skills_dir>/demoted-rules/SKILL.md after checks that keep every write inside the repository."""
    parts = skills_dir.split("/") if skills_dir else []
    if (not SKILLS_DIR_PATTERN.fullmatch(skills_dir) or any(part in (".", "..", ".git") for part in parts)):
        raise DemoteError(f"--skills-dir {skills_dir!r}: must be a folder inside the repository, written relative to it, "
                          "with no '..' and not inside .git")
    path = root.joinpath(*parts, DEMOTED_SKILL, SKILL_FILE)
    walked = root
    for part in (*parts, DEMOTED_SKILL):
        walked = walked / part
        if walked.is_symlink():
            raise DemoteError(f"{walked.relative_to(root)}: is a symlink; refusing to write through it")
        if walked.exists() and not walked.is_dir():
            raise DemoteError(f"{walked.relative_to(root)}: exists and is not a folder")
    return path


def plain(text: str) -> str:
    """Text that cannot end an HTML comment or fake one of this file's markers."""
    return text.replace("<!--", "<! --").replace("-->", "-- >")


def description_for(titles: List[str]) -> str:
    base = "Project coding rules moved out of AGENTS.md because the team kept skipping them. Read the matching section before work on: "
    if not titles:
        return "Project coding rules moved out of AGENTS.md; no rule is moved here now."
    text, used = base, 0
    for title in titles:
        piece = ("; " if used else "") + title
        if len(text) + len(piece) + len("; and 999 more.") > DESCRIPTION_MAX and used:
            return text + f"; and {len(titles) - used} more."
        text, used = text + piece, used + 1
    return text + "."


def skeleton(titles: List[str], newline: str) -> str:
    lines = ["---", f"name: {DEMOTED_SKILL}", "description: " + json.dumps(description_for(titles), ensure_ascii=False), "---",
             SKILL_MARKER, "# Rules moved out of AGENTS.md", "",
             "These rules left the always-on managed block of AGENTS.md because the team kept skipping them. Each section says",
             "what the rule is, where it comes from and why it moved. `demote.py promote <id> --write` puts one back."]
    return newline.join(lines) + newline


def section_for(rule: dict, found: Evidence, day: str, index: Optional[int], segment: Optional[str], newline: str) -> str:
    scope = rule["scope"]
    languages = ", ".join(scope.get("languages", [])) or "any language"
    detection = rule["detection"]
    last = rule.get("decision", {})
    deviation = last.get("deviation", {}).get("reason")
    kinds = ", ".join(f"{date} {kind}" for date, kind in found.decisions)
    marker = json.dumps({"index": index, "line": segment}, ensure_ascii=True).replace("<", "\\u003c").replace(">", "\\u003e")
    lines = [
        RULE_BEGIN.format(id=rule["id"]),
        f"## {rule['id']}: {plain(rule['title'])}",
        f"Use when: working on {languages} code under {', '.join(scope['paths'])}.",
        f"Rule: {plain(rule['instruction'])}",
        f"Why: {plain(rule['rationale'])}",
    ]
    for source in rule["sources"]:
        lines.append(f"Source: {source['kind']}: {plain(source['ref'])}" + (f" {source['url']}" if "url" in source else ""))
    lines.append("Model-judged: no tool verifies it." if detection["method"] == "llm-review"
                 else f"Tier {rule['tier']}; detected by {detection['method']}; not part of the check command.")
    lines.append(f"Moved on {day} out of AGENTS.md" + ("" if segment is not None else " (its line was already out of the managed block)")
                 + f". Evidence: skipped or deviated {len(found.decisions)} times on "
                 f"{len(found.sessions)} days ({kinds}); not accepted since."
                 + (f" Last decision kept the repository's convention: {plain(deviation)}" if deviation else ""))
    lines += [LINE_MARKER + marker + " -->", RULE_END.format(id=rule["id"])]
    return newline.join(lines)


def newline_of(text: str) -> str:
    return "\r\n" if "\r\n" in text else "\n"


def owned(text: str, path: Path) -> re.Match:
    found = OWNED.match(text)
    if found is None or SKILL_MARKER not in text:
        raise DemoteError(f"{path.name}: exists and was not created by this command (no {SKILL_MARKER} marker or its "
                          f"front matter differs); move it away or choose another --skills-dir")
    return found


def titles_in(text: str) -> List[str]:
    return [match.group(2) for match in HEADING.finditer(text)]


def with_description(text: str, titles: List[str]) -> str:
    found = OWNED.match(text)
    return text[:found.start(2)] + json.dumps(description_for(titles), ensure_ascii=False) + text[found.end(2):]


def add_section(existing: Optional[str], path: Path, rule: dict, section_args) -> str:
    rule_id = rule["id"]
    if existing is None:
        text = skeleton([], "\n")
    else:
        owned(existing, path)
        text = existing
        if RULE_BEGIN.format(id=rule_id) in text:
            raise DemoteError(f"{path.name}: already has a section for {rule_id}; promote it first or remove the section by hand")
    newline = newline_of(text)
    section = section_for(rule, *section_args, newline=newline)
    gap = "" if text.endswith(newline) else newline
    text = text + gap + newline + section + newline
    return with_description(text, titles_in(text))


def section_span(text: str, rule_id: str) -> Optional[Tuple[int, int]]:
    begin, end = RULE_BEGIN.format(id=rule_id), RULE_END.format(id=rule_id)
    if text.count(begin) != 1 or text.count(end) != 1 or text.index(begin) > text.index(end):
        return None
    start = text.rfind("\n", 0, text.index(begin)) + 1
    stop = text.index(end) + len(end)
    tail = re.compile(r"\r?\n").match(text, stop)
    stop = tail.end() if tail else stop
    before = text[:start]
    for newline in ("\r\n", "\n"):
        if before.endswith(newline * 2):
            start -= len(newline)
            break
    return start, stop


def stored_line(text: str, span: Tuple[int, int], rule_id: str) -> Tuple[Optional[int], Optional[str]]:
    """Where the rule's block line was and what it was; (None, None) when the block no longer carried it at the move."""
    section = text[span[0]:span[1]]
    at = section.find(LINE_MARKER)
    try:
        found = json.loads(section[at + len(LINE_MARKER):section.index(" -->", at)])
        return (None, None) if found["line"] is None else (int(found["index"]), str(found["line"]))
    except (ValueError, KeyError, TypeError):
        raise DemoteError(f"the section for {rule_id} has lost its line marker; restore the line in AGENTS.md by hand "
                          "and remove the section") from None


def remove_section(text: str, span: Tuple[int, int], path: Path) -> Optional[str]:
    """The skill file without that section, with its description rebuilt; None when only the generated header is left."""
    rest = text[:span[0]] + text[span[1]:]
    titles = titles_in(rest)
    rest = with_description(rest, titles)
    return None if rest == skeleton([], newline_of(text)) else rest


# ---- the ledger ----------------------------------------------------------------------------------------------------

def where_it_went(rule: dict) -> Optional[str]:
    found = NOTE_WHERE.match(rule.get("decision", {}).get("note", ""))
    return found.group(1) if found else None


def dated(args) -> str:
    return args.date or datetime.date.today().isoformat()


# ---- applying ------------------------------------------------------------------------------------------------------

class Write(NamedTuple):
    path: Path
    original: Optional[bytes]
    new: Optional[bytes]  # None removes the file


def apply(writes: List[Write], root: Path, ledger_write: Optional[Write]) -> List[str]:
    """Write in order, each after a check that the file is still what was read; on any failure put back what was written."""
    done: List[Write] = []
    created: List[Path] = []
    names = []
    try:
        for step in [*writes, *([ledger_write] if ledger_write else [])]:
            if step.path.is_symlink() or (step.path.read_bytes() if step.path.is_file() else None) != step.original:
                raise DemoteError(f"{step.path.name} changed while this ran; nothing more was written and the earlier writes "
                                  "were put back, so look at the file and run it again")
            if step.new is None:
                step.path.unlink()
            elif step is ledger_write:
                ledger.save(step.path, ledger.parse(step.new.decode("utf-8"), str(step.path)))
            else:
                parents = [p for p in step.path.parents if not p.exists() and root in p.parents]
                step.path.parent.mkdir(parents=True, exist_ok=True)
                created.extend(parents)
                ledger.write_atomic(step.path, step.new)
            done.append(step)
            names.append(str(step.path.relative_to(root)) if root in step.path.parents else step.path.name)
        for step in done:
            if step.new is None:
                try:
                    step.path.parent.rmdir()  # the folder this project made for its one skill, when nothing else is in it
                except OSError:
                    pass
    except (OSError, ledger.LedgerError, DemoteError) as error:
        for step in reversed(done):
            try:
                if step.original is None:
                    step.path.unlink(missing_ok=True)
                else:
                    step.path.parent.mkdir(parents=True, exist_ok=True)
                    ledger.write_atomic(step.path, step.original)
            except OSError:
                pass
        for folder in sorted(set(created), key=lambda p: len(p.parts), reverse=True):
            try:
                folder.rmdir()
            except OSError:
                pass
        if isinstance(error, (DemoteError, ledger.LedgerError)):
            raise
        raise DemoteError(f"{error.filename or 'a file'}: cannot write it: {error.strerror or error}") from None
    return names


def diff_of(name: str, old: Optional[bytes], new: Optional[bytes]) -> str:
    before = (old or b"").decode("utf-8", "replace").splitlines(True)
    after = (new or b"").decode("utf-8", "replace").splitlines(True)
    out = []
    for line in difflib.unified_diff(before, after, f"a/{name}" if old is not None else "/dev/null",
                                     f"b/{name}" if new is not None else "/dev/null"):
        out.append(line if line.endswith("\n") else line + "\n\\ No newline at end of file\n")
    return "".join(out)


def command(root: Path, args, verb: str) -> str:
    parts = ["python3", "-B", str(Path(__file__).resolve()), verb, args.id, "--repo", str(root)]
    if args.file:
        parts += ["--file", args.file]
    if args.skills_dir != DEFAULT_SKILLS_DIR:
        parts += ["--skills-dir", args.skills_dir]
    if verb == "move" and getattr(args, "user_packs", None):
        parts += ["--user-packs", args.user_packs]
    return shlex.join(parts + ["--write"])


def context(args):
    root = Path(args.repo).resolve()
    source = Path(args.file) if args.file else root / ledger.DEFAULT_FILE
    original = read_file(source, str(source))
    return root, source, original, ledger.load_valid(source)


def finish(root: Path, args, writes: List[Write], ledger_write: Write, summary: str, undo: Optional[str]) -> int:
    for step in [*writes, ledger_write]:
        if step.path != ledger_write.path:
            sys.stdout.write(diff_of(str(step.path.relative_to(root)), step.original, step.new))
    print(summary)
    if not args.write:
        print("dry run: nothing written; rerun with --write after the user says yes", file=sys.stderr)
        return 0
    for name in apply(writes, root, ledger_write):
        print(f"wrote {name}", file=sys.stderr)
    if undo:
        print(f"undo: {undo}")
    return 0


# ---- commands ------------------------------------------------------------------------------------------------------

def load_packs(root: Path, args) -> "_packs.PackSet":
    """The org packs for this repository; one that cannot be read stops the command instead of being ignored."""
    try:
        return _packs.load(root, Path(args.user_packs) if getattr(args, "user_packs", None) else None).raise_for_problems()
    except _packs.PackError as error:
        raise DemoteError(error.problems) from None


def find_candidates(data: dict, required=frozenset()) -> List[dict]:
    found = []
    for rule in data["rules"]:
        if rule["tier"] == "enforced" or rule["status"] == "demoted" or rule["id"] in required:
            continue
        proof = evidence(rule)
        if shortfall(rule, proof) is None:
            found.append({"id": rule["id"], "title": rule["title"], "sessions": proof.sessions,
                          "decisions": [{"date": date, "kind": kind} for date, kind in proof.decisions]})
    return found


def trigger_text() -> str:
    return (f"Demote trigger (a provisional owner-delegated default that the owner may change): a rule is offered only when it was "
            f"accepted and exported, then skipped or deviated at least {DEMOTE_TRIGGER.min_decisions} times over at least "
            f"{DEMOTE_TRIGGER.min_sessions} distinct days, and was not accepted after the first of them. Deferred "
            "decisions do not count. An offer is never automatic: nothing moves without your yes.")


def run_candidates(args) -> int:
    root, _, _, data = context(args)
    packs = load_packs(root, args)
    found = find_candidates(data, packs.required)
    kept = sorted(rule["id"] for rule in data["rules"] if rule["id"] in packs.required and rule["status"] != "demoted"
                  and rule["tier"] != "enforced" and not shortfall(rule, evidence(rule)))
    if args.json:
        report = {"trigger": DEMOTE_TRIGGER._asdict(), "provisional": "owner-delegated default", "candidates": found}
        if kept:
            report["required_not_offered"] = kept
        print(json.dumps(report, indent=2, sort_keys=True))
        return 0
    print(trigger_text())
    for rule_id in kept:
        print(f"not offered: {rule_id} meets the trigger but is required by "
              f"{_packs.describe(packs.requirements(rule_id))}; a required rule is never demoted")
    if not found:
        print("no rule meets the demote trigger")
    for entry in found:
        days = ", ".join(entry["sessions"])
        print(f"\n{entry['id']}  {entry['title']}\n  skipped or deviated {len(entry['decisions'])} times on {len(entry['sessions'])} days "
              f"({days}); not accepted since.\n  to move it, only after the user says yes: "
              + command(root, argparse.Namespace(id=entry["id"], file=args.file, skills_dir=DEFAULT_SKILLS_DIR, user_packs=args.user_packs), "move"))
    return 0


def run_move(args) -> int:
    root, source, ledger_bytes, data = context(args)
    rule = ledger.find_rule(data, args.id)
    if rule is None:
        raise DemoteError(f"{args.id}: not in the ledger")
    required = load_packs(root, args).requirements(args.id)
    if required:
        raise DemoteError(f"{args.id}: required by {_packs.describe(required)}, so it is never moved out of the managed block of "
                          "AGENTS.md; a required rule can only be accepted or waived (`ledger.py waive`)")
    if rule["status"] == "demoted":
        raise DemoteError(f"{args.id}: already demoted to {where_it_went(rule) or 'a skill'}; to undo it run: "
                          + command(root, args, "promote"))
    if rule["tier"] == "enforced":
        raise DemoteError(f"{args.id}: an enforced rule has no line of its own in AGENTS.md; its check runs from "
                          "export.check_command, and a demote never changes what is tool-checked")
    target = skill_path(root, args.skills_dir)
    agents = read_agents(root, required=False)
    text = decode(agents.original, AGENTS) if agents.original is not None else ""
    block = locate(text)
    lines = rule_lines(block[2], args.id) if block else []
    if len(lines) > 1:
        raise DemoteError(f"{args.id}: more than one line in the managed block ends in ({args.id}); fix the block by hand")
    index = lines[0] if lines else None
    proof = evidence(rule)
    why = shortfall(rule, proof)
    if why:
        raise DemoteError(f"{args.id}: does not meet the demote trigger ({DEMOTE_TRIGGER.min_decisions} skipped or deviated "
                          f"decisions over {DEMOTE_TRIGGER.min_sessions} days, none accepted since): {why}")
    if index is not None:
        require_writable(agents.path, AGENTS)
    skill_bytes = read_file(target, str(target.relative_to(root)))
    if target.exists():
        require_writable(target, str(target.relative_to(root)))
    existing = decode(skill_bytes, target.name) if skill_bytes is not None else None
    day = dated(args)
    new_skill = add_section(existing, target, rule, (proof, day, index, block[2][index] if index is not None else None))
    where = str(target.relative_to(root).as_posix())
    updated = ledger.record(data, args.id, "demoted", day, f"moved to {where}; " + ("block line removed" if index is not None else "no block line")
                            + (f"; {args.note}" if args.note else ""))
    problems = ledger.validate(updated)
    if problems:
        raise ledger.LedgerError(problems)
    writes = [Write(target, skill_bytes, new_skill.encode("utf-8"))]
    if index is not None:
        new_text = text[:block[0]] + "\n".join(block[2][:index] + block[2][index + 1:]) + text[block[1]:]
        writes.append(Write(agents.path, agents.original, new_text.encode("utf-8")))
    ledger_write = Write(source, ledger_bytes, ledger.dumps(updated).encode("utf-8"))
    summary = (f"{args.id}: " + ("line removed from the managed block of AGENTS.md" if index is not None
                                 else "its line was already out of the managed block, so AGENTS.md is not written")
               + f", full text written to {where}, ledger status demoted (no decision counted)")
    return finish(root, args, writes, ledger_write, summary, command(root, args, "promote"))


def run_promote(args) -> int:
    root, source, ledger_bytes, data = context(args)
    rule = ledger.find_rule(data, args.id)
    if rule is None:
        raise DemoteError(f"{args.id}: not in the ledger")
    if rule["status"] != "demoted":
        raise DemoteError(f"{args.id}: not demoted (status {rule['status']}); there is nothing to promote")
    noted = where_it_went(rule)
    if noted and args.skills_dir == DEFAULT_SKILLS_DIR and noted.endswith(f"/{DEMOTED_SKILL}/{SKILL_FILE}"):
        args.skills_dir = noted[: -len(f"/{DEMOTED_SKILL}/{SKILL_FILE}")] or DEFAULT_SKILLS_DIR
    target = skill_path(root, args.skills_dir)
    skill_bytes = read_file(target, str(target.relative_to(root)))
    text = decode(skill_bytes, target.name) if skill_bytes is not None else ""
    span = section_span(text, args.id) if skill_bytes is not None and OWNED.match(text) else None
    if span is None:
        raise DemoteError(f"{args.id}: no section for it in {target.relative_to(root)}; nothing was changed")
    index, line = stored_line(text, span, args.id)
    writes = []
    if line is not None:
        agents = read_agents(root)
        agents_text = decode(agents.original, AGENTS)
        start, end, segments = block_of(agents_text)
        if rule_lines(segments, args.id):
            raise DemoteError(f"{args.id}: its line is already in the managed block of AGENTS.md; nothing to put back")
        require_writable(agents.path, AGENTS)
        segments.insert(max(1, min(index, len(segments) - 1)), line)
        new_text = agents_text[:start] + "\n".join(segments) + agents_text[end:]
        writes.append(Write(agents.path, agents.original, new_text.encode("utf-8")))
    require_writable(target, str(target.relative_to(root)))
    new_skill = remove_section(text, span, target)
    updated = ledger.record(data, args.id, "accepted", dated(args), args.note)
    problems = ledger.validate(updated)
    if problems:
        raise ledger.LedgerError(problems)
    writes.append(Write(target, skill_bytes, new_skill.encode("utf-8") if new_skill is not None else None))
    ledger_write = Write(source, ledger_bytes, ledger.dumps(updated).encode("utf-8"))
    summary = (f"{args.id}: " + ("line put back in the managed block of AGENTS.md" if line is not None
                                else "AGENTS.md left as it is (its line was not in the block when this was demoted; the next export adds it)")
               + ", section removed, ledger status accepted (counts as an accepted decision)")
    return finish(root, args, writes, ledger_write, summary, None)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="demote.py", description=__doc__.split("\n")[0])
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--repo", default=".", help="repository root (default: current directory)")
    common.add_argument("--file", help="ledger path (default: <repo>/<ledger dir>/rules.yaml)")
    commands = parser.add_subparsers(dest="command", required=True)
    listing = commands.add_parser("candidates", parents=[common], help="list the rules the trigger offers; writes nothing")
    listing.add_argument("--json", action="store_true", help="print the offer as JSON")
    listing.add_argument("--user-packs", metavar="DIR", help="also read the org packs in this user-level folder")
    listing.set_defaults(run=run_candidates)
    for name, run, text in (("move", run_move, "move one rule out of the managed block into a skill"),
                            ("promote", run_promote, "undo a move: put the line back and remove the skill section")):
        sub = commands.add_parser(name, parents=[common], help=text)
        sub.add_argument("id", help="the rule id")
        sub.add_argument("--skills-dir", default=DEFAULT_SKILLS_DIR, metavar="DIR",
                         help="folder holding skills, inside the repository (default: %(default)s)")
        sub.add_argument("--date", metavar="DATE", help="decision date, YYYY-MM-DD (default: today)")
        sub.add_argument("--note", help="the user's words, kept in the ledger's decision")
        sub.add_argument("--write", action="store_true", help="apply the change; the default is a dry run")
        if name == "move":
            sub.add_argument("--user-packs", metavar="DIR", help="also read the org packs in this user-level folder")
        sub.set_defaults(run=run)
    return parser


def main(argv: list) -> int:
    args = build_parser().parse_args(argv)
    try:
        return args.run(args)
    except (DemoteError, ledger.LedgerError, export.ExportError) as error:
        for problem in error.problems:
            print(f"refused: {problem}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
