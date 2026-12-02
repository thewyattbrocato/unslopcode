"""The rules ledger: validate, read, record decisions in, and migrate rules.yaml.

    ledger.py [--file PATH] validate
    ledger.py [--file PATH] get [ID [FIELD]]
    ledger.py [--file PATH] set ID STATUS [--note TEXT] [--revisit-after DATE]
                                          [--deviation REASON] [--date DATE] [--rule FILE]
    ledger.py [--file PATH] waive ID --owner NAME --reason TEXT --expiry DATE [--date DATE] [--note TEXT]
                                    [--from-catalog FILE [--tier T] [--baseline HITS]]
    ledger.py [--file PATH] migrate [--dry-run]

`set` and `waive` also take [--repo DIR] [--user-packs DIR]: they read the org packs (see _packs.py) and refuse to set
aside a rule a pack requires; `waive` is the one way to do it, and records the pack names seen in `packs`.

PATH defaults to <ledger dir>/rules.yaml under the current directory. The file is the strict YAML subset of miniyaml.py. Field
structure is defined by assets/rules.schema.json; the rules that span several
fields are in cross_checks(). A decision counts once, when a rule enters a status
from another one (see walk_history()); counts live in the ledger and nothing is
sent anywhere. Writes validate first, replace the file atomically, and always
produce the canonical form: rules sorted by id, keys sorted. `set`, `waive` and a real
`migrate` hold a lock beside the ledger while they read and write it (see locked()),
so two that run at once do not lose each other's decision.
"""
from __future__ import annotations

import argparse
import contextlib
import copy
import datetime
import difflib
import fcntl
import json
import os
import re
import shutil
import stat
import sys
import tempfile
import time
import unicodedata
from pathlib import Path

import _evidence
import _packs
import miniyaml
import schemalite
from _config import LEDGER_DIR, SCHEMA_FORMAT
from _grades import REPO_CONVENTION_GRADE
from _text import blank

SCHEMA_PATH = Path(__file__).resolve().parents[1] / "assets" / "rules.schema.json"
DEFAULT_FILE = Path(LEDGER_DIR) / "rules.yaml"
FORMAT_PREFIX = SCHEMA_FORMAT.rsplit("@", 1)[0]
CURRENT_VERSION = int(SCHEMA_FORMAT.rsplit("@", 1)[1])
COUNTED = ("accepted", "skipped", "deferred")
DEVIATION_TAG = " (deviation)"
WAIVER_PARTS = {"--owner": "an owner", "--reason": "a reason"}
TRANSITION = re.compile(r"(?:added as|status ([a-z]+)(?: \(deviation\))? ->) ([a-z]+)( \(deviation\))?")
MAX_LEDGER_BYTES = 1024 * 1024  # far past any ledger; a larger file is refused before it is read
MAX_BASELINE = 10**9  # far past any hit count detect can report
_WHOLE_FILE_LOCK = getattr(fcntl, "f" + "lock")  # the BSD whole-file lock: it belongs to the open file, so two handles in one process contend
LOCK_WAIT_SECONDS = 30.0  # a ledger command takes milliseconds; a writer that waits this long is told so and writes nothing


class LedgerError(Exception):
    def __init__(self, problems):
        self.problems = [problems] if isinstance(problems, str) else list(problems)
        super().__init__("\n".join(self.problems))


def empty_ledger() -> dict:
    return {
        "format": SCHEMA_FORMAT,
        "school": {"default": "neutral", "overrides": {}},
        "budget": {"instructed_max": 15, "proposals_per_session": 5},
        "export": {"targets": ["agents-md"]},
        "packs": [],
        "rules": [],
    }


def parse(text: str, origin: str = "ledger"):
    try:
        return miniyaml.loads(text.replace("\r\n", "\n"))
    except miniyaml.YamlError as error:
        raise LedgerError(f"{origin}: {error}") from None


def read_strict(path: Path, what: str = "ledger") -> str:
    """The text of a ledger file for the plan, read only when it is an ordinary file of a size a ledger can have.

    A ledger that is a symlink, a pipe or a device could name a file that never ends or a read that never returns, and
    a repository can contain one, so none is opened for reading: the file is opened without following a link and
    without waiting, its type is checked on the open handle, and no more than a ledger can hold is ever read.
    """
    path = Path(path)
    try:
        if stat.S_ISLNK(os.lstat(path).st_mode):
            raise LedgerError(f"{path}: is a symlink; a ledger is never read through one")
        flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0)
        descriptor = os.open(path, flags)
    except FileNotFoundError:
        raise LedgerError(f"{path}: no such file") from None
    except OSError as error:
        raise LedgerError(f"{path}: cannot read the {what}: {error.strerror or error}") from None
    try:
        with os.fdopen(descriptor, "rb") as handle:
            if not stat.S_ISREG(os.fstat(handle.fileno()).st_mode):
                raise LedgerError(f"{path}: is not an ordinary file")
            data = handle.read(MAX_LEDGER_BYTES + 1)  # one byte more than a ledger can hold, so a larger file is seen as larger
    except OSError as error:
        raise LedgerError(f"{path}: cannot read the {what}: {error.strerror or error}") from None
    if len(data) > MAX_LEDGER_BYTES:
        raise LedgerError(f"{path}: is too large to be a ledger (over {MAX_LEDGER_BYTES} bytes)")
    try:
        return data.decode("utf-8")
    except UnicodeDecodeError:
        raise LedgerError(f"{path}: not valid UTF-8") from None


def load(path: Path, strict: bool = False, what: str = "ledger"):
    """Read and parse a ledger, or another file the same way (`what` names it in a message: "the catalog", "the rule file").

    `strict` reads it with read_strict (the plan's read-only read); every ledger command reads it as before.
    """
    if strict:
        text = read_strict(path, what)
    else:
        try:
            text = Path(path).read_text(encoding="utf-8")
        except FileNotFoundError:
            raise LedgerError(f"{path}: no such file") from None
        except UnicodeDecodeError:
            raise LedgerError(f"{path}: not valid UTF-8") from None
        except OSError as error:
            raise LedgerError(f"{path}: cannot read the {what}: {error.strerror or error}") from None
    return parse(text, str(path))


def load_valid(path: Path, strict: bool = False) -> dict:
    data = load(path, strict=strict)
    problems = validate(data)
    if problems:
        raise LedgerError(problems)
    return data


def find_rule(data: dict, rule_id: str):
    return next((rule for rule in data["rules"] if rule["id"] == rule_id), None)


def _label_rule_ids(errors: list, data) -> list:
    rules = data.get("rules") if isinstance(data, dict) else None
    rules = rules if isinstance(rules, list) else []

    def label(match):
        index = int(match.group(1))
        rule = rules[index] if index < len(rules) else None
        rule_id = rule.get("id") if isinstance(rule, dict) else None
        return f"rules[{index}] ({rule_id})" if isinstance(rule_id, str) else match.group(0)

    return [re.sub(r"^rules\[(\d+)\]", label, error) for error in errors]


def empty_counts() -> dict:
    return {"accepted": 0, "skipped": 0, "deferred": 0, "deviations": 0}


def outcome(status: str, decision) -> str:
    """The outcome a decision records: its status, and for skipped whether it is a deviation.

    A decision is counted when the rule enters a status from another one, so answering the same
    status again, or only adding or dropping a deviation's reason, is not a new decision.
    """
    deviated = status == "skipped" and isinstance(decision, dict) and "deviation" in decision
    return status + (DEVIATION_TAG if deviated else "")


# Bidirectional controls: they reorder what a reader sees without being a character that draws.
BIDI_CONTROLS = frozenset("\u061c\u200e\u200f\u202a\u202b\u202c\u202d\u202e\u2066\u2067\u2068\u2069")


def one_visible_line(text: str) -> bool:
    """True for text that shows as exactly one line: no control character (C0, DEL, C1), no line or paragraph separator,
    no bidi control, and not blank. A carriage return or U+2028 would otherwise start a second, unlabelled line."""
    return not blank(text) and not any(unicodedata.category(char) in ("Cc", "Zl", "Zp") or char in BIDI_CONTROLS for char in text)


def walk_history(history):
    """(counts the history shows, whether the rule's current skipped decision already counted as a deviation).

    A decision is one `added as X` or `status A -> X` entry that enters X from another status. An entry
    that only moves between skipped and skipped (deviation) is the same decision: it adds nothing to
    `skipped`, and adds one to `deviations` the first time that decision carries a reason.
    """
    seen, counted = empty_counts(), False
    for entry in history if isinstance(history, list) else []:
        summary = entry.get("summary") if isinstance(entry, dict) else None
        match = TRANSITION.fullmatch(summary) if isinstance(summary, str) else None
        if match is None or match.group(2) not in COUNTED:
            continue
        source, target, tagged = match.group(1), match.group(2), bool(match.group(3))
        if source == target:
            if tagged and not counted:
                seen["deviations"] += 1
            counted = counted or tagged
            continue
        seen[target] += 1
        counted = tagged
        seen["deviations"] += 1 if tagged else 0
    return seen, counted


def history_counts(history) -> dict:
    return walk_history(history)[0]


def _count_problems(label: str, rule: dict) -> list:
    """Counts may exceed what history shows (history can be trimmed) but never fall below it."""
    counts, errors = rule["counts"], []
    wanted = history_counts(rule.get("history"))
    if rule["status"] in COUNTED:
        wanted[rule["status"]] = max(wanted[rule["status"]], 1)
    if "deviation" in rule.get("decision", {}):
        wanted["deviations"] = max(wanted["deviations"], 1)
    for key, minimum in wanted.items():
        if counts[key] < minimum:
            errors.append(
                f"{label}.counts.{key}: {counts[key]}, but the history and current status show at least {minimum}; "
                "record decisions with `ledger.py set`, which writes the counts, instead of editing the file"
            )
    if counts["deviations"] > counts["skipped"]:
        errors.append(f"{label}.counts.deviations: {counts['deviations']} is more than counts.skipped, {counts['skipped']}")
    return errors


def rests_only_on_repo_practice(rule: dict) -> bool:
    """True for a rule whose sources are all repo-convention sources and that is not contested: the rule the grade RC is for."""
    sources = rule.get("sources")
    return (isinstance(sources, list) and bool(sources) and "contested" not in rule
            and all(isinstance(source, dict) and source.get("kind") == "repo-convention" for source in sources))


def _grade_problems(label: str, rule: dict) -> list:
    """RC and a rule's own sources must agree, and only an RC rule carries a corroboration."""
    grade, repo_only = rule["evidence_grade"], rests_only_on_repo_practice(rule)
    errors = []
    if grade == REPO_CONVENTION_GRADE and not repo_only:
        errors.append(f"{label}.evidence_grade: {grade!r} is only for a rule whose sources are all repo-convention sources, "
                      "and not for a contested one")
    elif grade != REPO_CONVENTION_GRADE and repo_only:
        errors.append(f"{label}.evidence_grade: {grade!r} is not allowed for a rule that rests only on repo-convention sources; "
                      f"grade it {REPO_CONVENTION_GRADE!r} (`ledger.py migrate` regrades a rules@3 ledger)")
    if "corroboration" in rule and grade != REPO_CONVENTION_GRADE:
        errors.append(f"{label}.corroboration: only a rule graded {REPO_CONVENTION_GRADE!r} carries it")
    return errors


def _evidence_problems(label: str, rule: dict) -> list:
    """Real calendar days where the schema only checks the shape: a source's verified_on and a decision's evidence."""
    found = [(f"sources[{position}]", source) for position, source in enumerate(rule["sources"]) if "verified_on" in source]
    found += [(f"decision.evidence[{position}]", item) for position, item in enumerate(rule.get("decision", {}).get("evidence", []))]
    errors = []
    for where, item in found:
        problem = _evidence.verified_on_problem(item["verified_on"])
        if problem:
            errors.append(f"{label}.{where}.{problem}")
    return errors


def cross_checks(data: dict) -> list:
    errors = []
    first_seen: dict = {}
    ids = {rule["id"] for rule in data["rules"]}
    for index, rule in enumerate(data["rules"]):
        label = f"rules[{index}] ({rule['id']})"
        if rule["id"] in first_seen:
            errors.append(f"{label}: duplicate id, first used at rules[{first_seen[rule['id']]}]")
        first_seen.setdefault(rule["id"], index)
        if rule["detection"]["method"] == "llm-review" and rule["tier"] != "advisory":
            errors.append(
                f"{label}.tier: {rule['tier']!r} is not allowed when detection.method is "
                "'llm-review'; a model-judged rule can only be advisory"
            )
        errors += _grade_problems(label, rule)
        errors += _evidence_problems(label, rule)
        if not one_visible_line(rule["instruction"]):
            errors.append(
                f"{label}.instruction: must be one visible line: no control character, line or paragraph separator "
                "or bidi control, and not blank"
            )
        status = rule["status"]
        if status == "retired" and not rule.get("history"):
            errors.append(f"{label}.history: a retired rule needs at least 1 history entry")
        if status != "proposed" and "decision" not in rule:
            errors.append(f"{label}.decision: required field is missing for status {status!r}")
        if status == "deferred" and "revisit_after" not in rule.get("decision", {}):
            errors.append(f"{label}.decision.revisit_after: required field is missing for status 'deferred'")
        deviation = rule.get("decision", {}).get("deviation")
        if deviation is not None and status != "skipped":
            errors.append(f"{label}.decision.deviation: only a skipped rule carries a deviation, status is {status!r}")
        if deviation is not None and blank(deviation["reason"]):
            errors.append(f"{label}.decision.deviation.reason: a deviation needs a reason")
        for field in ("owner", "reason"):
            if "waiver" in rule and blank(rule["waiver"][field]):
                errors.append(f"{label}.waiver.{field}: a waiver needs {WAIVER_PARTS['--' + field]}")
        if "counts" in rule:
            errors += _count_problems(label, rule)
        elif status != "proposed":
            errors.append(f"{label}.counts: required field is missing for status {status!r}")
        target = rule.get("superseded_by")
        if target is not None and (target not in ids or target == rule["id"]):
            errors.append(f"{label}.superseded_by: {target!r} is not another rule in this ledger")
    return errors


def _waiver_key_hint(errors: list, data) -> list:
    """Say what to do about a waiver that still uses the rules@2 key `who`, instead of two bare errors."""
    rules = data.get("rules") if isinstance(data, dict) else None
    for index, rule in enumerate(rules if isinstance(rules, list) else []):
        waiver = rule.get("waiver") if isinstance(rule, dict) else None
        if not isinstance(waiver, dict) or "who" not in waiver:
            continue
        at = f"rules[{index}].waiver."
        errors = [error for error in errors if not error.startswith((at + "who:", at + "owner: required"))]
        errors.append(
            f"{at}who: this waiver already has an owner, so remove who"
            if "owner" in waiver
            else f"{at}who: renamed to owner in rules@3; run `ledger.py migrate` on a rules@2 ledger, "
            "or rename the key by hand if the format line already says rules@3"
        )
    return errors


def validate(data) -> list:
    """Return every problem found; an empty list means the ledger is valid."""
    schema = json.loads(SCHEMA_PATH.read_text(encoding="utf-8"))
    errors = _waiver_key_hint(schemalite.validate(schema, data), data)
    if isinstance(data, dict) and isinstance(data.get("format"), str) and data["format"] != SCHEMA_FORMAT:
        number = _format_number(data["format"])
        if number is None:
            errors.insert(0, f"format: {data['format']!r} is not {SCHEMA_FORMAT!r}")
        elif number > CURRENT_VERSION:
            errors.insert(0, f"format: {data['format']!r} is newer than this tool's rules@{CURRENT_VERSION}")
        else:
            errors.insert(0, f"format: {data['format']!r} is not {SCHEMA_FORMAT!r} (migrate an older version first)")
    errors = _label_rule_ids(errors, data)
    return errors if errors else cross_checks(data)


def dumps(data: dict) -> str:
    return miniyaml.dumps({**data, "rules": sorted(data["rules"], key=lambda rule: rule["id"])})


def _check_writable(path: Path) -> None:
    if ".git" in path.resolve().parts:
        raise LedgerError(f"{path}: refusing to write inside .git")
    if path.is_symlink() or path.parent.is_symlink():
        raise LedgerError(f"{path}: refusing to write through a symlink")


def write_atomic(path: Path, content: bytes) -> None:
    """Replace `path` with `content`, so a reader never sees half a file.

    The scratch file is a new, uniquely named file in the same directory, so it can never be a
    file the user already has (a fixed `<name>.tmp` would be overwritten and then deleted). The
    result keeps the mode of the file it replaces; a new file gets the default mode for its umask.
    """
    descriptor, name = tempfile.mkstemp(prefix=path.name + ".", suffix=".tmp", dir=path.parent)
    scratch = Path(name)
    try:
        with os.fdopen(descriptor, "wb") as handle:
            handle.write(content)
        if path.exists():
            shutil.copymode(path, scratch)
        else:
            umask = os.umask(0)
            os.umask(umask)
            os.chmod(scratch, 0o666 & ~umask)
        os.replace(scratch, path)
    finally:
        scratch.unlink(missing_ok=True)


def _make_folder(folder: Path, made: list) -> None:
    """Create `folder` and any missing parents, noting each one this call created (deepest first) in `made`."""
    missing = []
    for each in (folder, *folder.parents):
        if each.exists():
            break
        missing.append(each)
    folder.mkdir(parents=True, exist_ok=True)
    made.extend(missing)


@contextlib.contextmanager
def locked(path: Path, wait: float = None):
    """Hold the ledger's write lock while the block runs, so a command that reads, changes and writes it back is the only one.

    The lock is a whole-file lock on `<ledger>.lock` beside the ledger. The system drops it if the command dies, so a lock file left
    behind never blocks anyone; the file is removed while the lock is still held, and a command that was waiting on it
    notices the file is gone and starts again on a new one. A command that has waited `wait` seconds (default
    LOCK_WAIT_SECONDS) is refused. When the ledger's folder does not exist yet it is made first, so the first writers of a
    ledger are locked like any others; a folder this command made and that is still empty when it finishes (the command was
    refused before writing) is removed again. A file system that cannot lock leaves the command unlocked, as every command
    was before.
    """
    path = Path(path)
    _check_writable(path)
    lock = path.with_name(path.name + ".lock")
    deadline = time.monotonic() + (LOCK_WAIT_SECONDS if wait is None else wait)
    made = []
    try:
        while True:
            try:
                _make_folder(path.parent, made)
                handle = os.open(lock, os.O_RDWR | os.O_CREAT | getattr(os, "O_NOFOLLOW", 0), 0o666)
            except FileNotFoundError:  # another command removed the folder it had made, between our making it and our locking in it
                continue
            except OSError as error:
                raise LedgerError(f"{path}: cannot write the ledger: {error.strerror or error}") from None
            try:
                while True:
                    try:
                        _WHOLE_FILE_LOCK(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
                        break
                    except BlockingIOError:
                        if time.monotonic() >= deadline:
                            raise LedgerError(f"{path}: another ledger command is writing it; wait for that to finish and run this again") from None
                        time.sleep(0.01)
                    except OSError:  # a file system that cannot lock: the command runs unlocked, as it did before there was a lock
                        break
                try:
                    current = os.stat(lock).st_ino == os.fstat(handle).st_ino
                except FileNotFoundError:
                    current = False
            except BaseException:
                os.close(handle)
                raise
            if current:
                break
            os.close(handle)
        try:
            yield
        finally:
            lock.unlink(missing_ok=True)
            os.close(handle)
    finally:
        for folder in made:
            try:
                folder.rmdir()
            except OSError:
                break


def save(path: Path, data: dict) -> None:
    problems = validate(data)
    if problems:
        raise LedgerError(problems)
    path = Path(path)
    _check_writable(path)
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        write_atomic(path, dumps(data).encode("utf-8"))
    except OSError as error:
        raise LedgerError(f"{path}: cannot write the ledger: {error.strerror or error}") from None


def get_value(data: dict, rule_id: str = None, field: str = None):
    if rule_id is None:
        return data
    node = find_rule(data, rule_id)
    if node is None:
        raise LedgerError(f"{rule_id}: not in the ledger")
    for part in (field.split(".") if field else []):
        if not isinstance(node, dict) or part not in node:
            raise LedgerError(f"{rule_id}: no field {field!r}")
        node = node[part]
    return node


def record(data: dict, rule_id: str, status: str, today: str, note: str = None,
           revisit_after: str = None, rule: dict = None, deviation: str = None) -> dict:
    """Return a copy of the ledger with the user's decision on one rule applied.

    An existing rule gets its status and decision replaced. A rule not yet in the
    ledger is added from `rule`. When the decision changes the rule's outcome
    (see outcome()) it adds a history entry. It counts when the rule enters the
    status from another one; moving between skipped and skipped (deviation) is the
    same decision and adds only the deviation tally, once. The same outcome again
    replaces the decision and counts nothing. `deviation` is the reason the user
    keeps the repository's own convention over a skipped rule.
    """
    if deviation is not None and status != "skipped":
        raise LedgerError(f"{rule_id}: --deviation records a skipped decision, not {status!r}")
    if deviation is not None and blank(deviation):
        raise LedgerError(f"{rule_id}: a deviation needs a reason; say why the repository's convention is kept")
    data = copy.deepcopy(data)
    entry = find_rule(data, rule_id)
    if entry is None:
        if rule is None:
            raise LedgerError(f"{rule_id}: not in the ledger; add it with --rule FILE (or --from-catalog FILE) holding its fields")
        entry = copy.deepcopy(rule)
        if entry.setdefault("id", rule_id) != rule_id:
            raise LedgerError(f"rule file has id {entry['id']!r}, expected {rule_id!r}")
        carried = [name for name in ("history", "decision") if name in entry]
        if carried:
            raise LedgerError(f"{rule_id}: a rule file carries no history or decision (this one has {', '.join(carried)}); "
                              "`ledger.py set` writes them")
        entry.setdefault("version", 1)
        entry["counts"] = empty_counts()
        data["rules"].append(entry)
        before = None
    elif rule is not None:
        raise LedgerError(f"{rule_id}: already in the ledger; --rule and --from-catalog only add new rules")
    else:
        before = outcome(entry["status"], entry.get("decision"))
    decision = {"date": today}
    if note:
        decision["note"] = note
    if revisit_after:
        decision["revisit_after"] = revisit_after
    if deviation is not None:
        decision["deviation"] = {"reason": deviation.strip()}
    evidence = _evidence.evidence_of(entry)
    if evidence:
        decision["evidence"] = evidence
    after = outcome(status, decision)
    if after != before:
        counted = before is not None and (before.endswith(DEVIATION_TAG) or walk_history(entry.get("history"))[1])
        summary = f"added as {after}" if before is None else f"status {before} -> {after}"
        entry.setdefault("history", []).append({"date": today, "summary": summary})
        counts = entry.setdefault("counts", empty_counts())
        moved = before is None or before.split(" ")[0] != status
        if moved and status in COUNTED:
            counts[status] += 1
        if after.endswith(DEVIATION_TAG) and (moved or not counted):
            counts["deviations"] += 1
    entry["status"] = status
    entry["decision"] = decision
    return data


def note_event(data: dict, rule_id: str, today: str, summary: str) -> dict:
    """Return a copy of the ledger with a dated note added to one rule's history, and nothing else changed.

    It is how a tool records something that happened to a rule's code (fixes applied, fixes undone) without it being a
    decision: no status, decision or count moves, because a note whose words are not a status change is not counted
    (see walk_history). The rule must be in the ledger; the note is one line the schema's `text` type accepts.
    """
    if find_rule(data, rule_id) is None:
        raise LedgerError(f"{rule_id}: not in the ledger")
    if TRANSITION.fullmatch(summary):
        raise LedgerError(f"{rule_id}: a note may not read like a status change: {summary!r}")
    data = copy.deepcopy(data)
    find_rule(data, rule_id).setdefault("history", []).append({"date": today, "summary": summary})
    return data


def _format_number(fmt):
    """The number N of a format line written `<name>/rules@N` (no leading zero), or None when it is not written that way.

    A number of more than 18 digits is read as 10**18, far above any version, so every interpreter says the same of it.
    """
    match = re.fullmatch(re.escape(FORMAT_PREFIX) + r"@(0|[1-9][0-9]*)", fmt) if isinstance(fmt, str) else None
    if not match:
        return None
    return int(match.group(1)) if len(match.group(1)) <= 18 else 10**18


def format_version(data) -> int:
    fmt = data.get("format") if isinstance(data, dict) else None
    number = _format_number(fmt)
    if number is None:
        raise LedgerError(f"format: {fmt!r} is not a ledger format this tool knows")
    return number


def _v0_to_v1(data: dict, notes: list) -> dict:
    """Rules@0 lacked packs, origin, evidence_grade and last_verified.

    Nothing the old file does not say is invented: origin is repo (the rule is
    in this repository's ledger), the grade is the most conservative one the
    rule's own flags allow, and last_verified is the date of its decision.
    """
    data["packs"] = []
    problems = []
    for rule in data.get("rules") or []:
        if not isinstance(rule, dict):
            continue
        decided = (rule.get("decision") or {}).get("date")
        if decided is None:
            problems.append(f"rule {rule.get('id')}: no decision date to use as last_verified; record one first")
        rule["last_verified"] = decided
        rule["origin"] = "repo"
        rule["evidence_grade"] = "E5" if "contested" in rule else "E4"
    if problems:
        raise LedgerError(problems)
    notes.append("added packs, origin, evidence_grade and last_verified")
    return data


def _today() -> str:
    return datetime.date.today().isoformat()


def _v1_to_v2(data: dict, notes: list) -> dict:
    """Rules@2 dropped the book source kind.

    A source of kind book becomes kind doc: its ref, url and note stay, and no
    address is invented. The rule's history gets one entry saying the source was
    a book citation and should be replaced by a public source, because books are
    no longer cited. The school ids are not touched: a ledger that holds one the
    schema does not list fails the format check and is fixed by hand.
    """
    for index, rule in enumerate(data.get("rules") or []):
        sources = rule.get("sources") if isinstance(rule, dict) else None
        for position, source in enumerate(sources if isinstance(sources, list) else []):
            if not isinstance(source, dict) or source.get("kind") != "book":
                continue
            source["kind"] = "doc"
            history = rule.setdefault("history", [])
            if isinstance(history, list):
                history.append({
                    "date": _today(),
                    "summary": (
                        f"sources[{position}] was a book citation, now kind doc; "
                        "replace it with a public source"
                    ),
                })
            notes.append(
                f"rules[{index}] ({rule.get('id')}).sources[{position}]: kind book -> doc; "
                "ref kept, history note added to replace it with a public source"
            )
    return data


def _v2_to_v3(data: dict, notes: list) -> dict:
    """Rules@3 added per-rule decision counts and renamed waiver.who to waiver.owner.

    Counts start from what the rule's history shows, and at least one decision of
    the rule's current status when its history does not show it (a rule recorded
    before history was kept); a retired rule was accepted once, so it gets at least
    one accepted. Nothing else is guessed: no deviations existed
    before, and a proposed rule starts at zero. A waiver keeps its reason and
    expiry; a waiver with both who and owner is refused, because one would be lost.
    """
    problems = []
    for index, rule in enumerate(data.get("rules") or []):
        if not isinstance(rule, dict):
            continue
        label = f"rules[{index}] ({rule.get('id')})"
        waiver = rule.get("waiver")
        if isinstance(waiver, dict) and "who" in waiver:
            if "owner" in waiver:
                problems.append(f"{label}.waiver has both who and owner; keep one, then migrate again")
            else:
                waiver["owner"] = waiver.pop("who")
                notes.append(f"{label}.waiver: key who -> owner; reason and expiry kept")
        if "counts" in rule:
            continue
        rule["counts"] = history_counts(rule.get("history"))
        if rule.get("status") in COUNTED:
            rule["counts"][rule["status"]] = max(rule["counts"][rule["status"]], 1)
        elif rule.get("status") == "retired":
            rule["counts"]["accepted"] = max(rule["counts"]["accepted"], 1)
        shown = ", ".join(f"{key} {rule['counts'][key]}" for key in COUNTED)
        notes.append(f"added counts to {label}: {shown} (from its history and status)")
    if problems:
        raise LedgerError(problems)
    return data


def _v3_to_v4(data: dict, notes: list) -> dict:
    """Rules@4 added the grade RC and the field corroboration.

    Rules@3 graded a rule that rests only on a repository's own practice E5, the grade of a contested catalog rule.
    Such a rule (every source repo-convention, not contested) becomes RC, whatever E grade it carried, and the note
    says which. A rule with any other source, and a contested one, keeps its grade. Corroboration is not added: rules@3
    never recorded it, so it stays absent and nothing is invented.
    """
    rules = data.get("rules")
    for index, rule in enumerate(rules if isinstance(rules, list) else []):
        if not isinstance(rule, dict) or not isinstance(rule.get("evidence_grade"), str):
            continue
        if rule["evidence_grade"] == REPO_CONVENTION_GRADE or not rests_only_on_repo_practice(rule):
            continue
        notes.append(f"rules[{index}] ({rule.get('id')}).evidence_grade: {rule['evidence_grade']} -> {REPO_CONVENTION_GRADE}")
        rule["evidence_grade"] = REPO_CONVENTION_GRADE
    return data


def _v4_to_v5(data: dict, notes: list) -> dict:
    """Rules@5 added a source's verified_on and caveat, the source kind talk, and decision.evidence.

    A rules@4 file holds none of them, and nothing is invented: no date is added to a source and no evidence to a
    decision, because nobody recorded which day the source was read or what a past decision relied on. A source gets
    its date when its rule is next copied from the catalog, and a decision records its evidence when it is next recorded.
    """
    return data


MIGRATIONS = {0: _v0_to_v1, 1: _v1_to_v2, 2: _v2_to_v3, 3: _v3_to_v4, 4: _v4_to_v5}


def migrate(data, notes: list = None) -> tuple:
    """Return (ledger at the current format, the upgrade steps taken).

    Each change a step makes is appended to `notes` when a list is given.
    """
    version = format_version(data)
    if version > CURRENT_VERSION:
        raise LedgerError(f"format: rules@{data['format'].rsplit('@', 1)[1]} is newer than this tool's rules@{CURRENT_VERSION}")
    if not isinstance(data.get("rules"), list):
        raise LedgerError("rules: must be a list of rules")
    notes = [] if notes is None else notes
    data, steps = copy.deepcopy(data), []
    while version < CURRENT_VERSION:
        data = MIGRATIONS[version](data, notes)
        data["format"] = f"{FORMAT_PREFIX}@{version + 1}"
        steps.append(f"rules@{version} -> rules@{version + 1}")
        version += 1
    return data, steps


def _show(value) -> str:
    if isinstance(value, (dict, list)) and value:
        return miniyaml.dumps(value)
    return (value if isinstance(value, str) else miniyaml.scalar_text(value)) + "\n"


def _command_validate(args, path: Path) -> int:
    data = load(path)
    problems = validate(data)
    if problems:
        raise LedgerError(problems)
    print(f"ok: {len(data['rules'])} rules")
    return 0


def _command_get(args, path: Path) -> int:
    sys.stdout.write(_show(get_value(load_valid(path), args.id, args.field)))
    return 0


def _say_reason_lost(data: dict, args) -> None:
    """Tell the user when this decision drops or replaces a deviation's reason; history keeps the change, not the text."""
    entry = find_rule(data, args.id)
    kept = (entry or {}).get("decision", {}).get("deviation", {}).get("reason")
    if kept is not None and (args.deviation is None or args.deviation.strip() != kept):
        what = "replaces" if args.deviation is not None else "drops"
        print(f"notice: this {what} the deviation reason {kept!r}; history records the change, not the reason", file=sys.stderr)


def rule_from_catalog(catalog: Path, rule_id: str, tier: str = None, baseline: int = None) -> dict:
    """The fields of a new rule: the catalog entry as it is, with the accepted tier and the detect count added.

    This is what the ledger guide describes doing by hand for `--rule FILE`. An ast-grep entry accepted as
    enforced also needs its rule copied into the repository and `detection.ref` pointed at the copy, which
    only a hand-made rule file can say, so that case is refused.
    """
    data = load(Path(catalog), what="catalog")
    entries = data.get("entries") if isinstance(data, dict) else data
    found = [entry for entry in entries or [] if isinstance(entry, dict) and entry.get("id") == rule_id]
    if not found:
        raise LedgerError(f"{rule_id}: not in the catalog {catalog}")
    rule = copy.deepcopy(found[0])
    if tier:
        rule["tier"] = tier
    detection = rule.get("detection")
    if rule.get("tier") == "enforced" and isinstance(detection, dict) and detection.get("method") == "ast-grep":
        raise LedgerError(
            f"{rule_id}: an ast-grep entry accepted as enforced needs its rule copied into the repository first; "
            "build a rule file as the guide says and use --rule"
        )
    if baseline is not None:
        if not isinstance(detection, dict):
            raise LedgerError(f"{rule_id}: the catalog entry has no detection block to hold a baseline")
        if detection.get("method") == "llm-review":
            raise LedgerError(f"{rule_id}: a model-judged rule has no hit count, so it takes no --baseline")
        detection["baseline"] = detection["last_count"] = baseline
    return rule


def repo_of(path: Path, repo: str = None) -> Path:
    """The repository whose packs apply: --repo, else the folder holding the ledger folder, else the current folder."""
    if repo:
        return Path(repo).resolve()
    path = Path(path).resolve()
    return path.parent.parent if path.parent.name == LEDGER_DIR else Path.cwd().resolve()


def load_packs(path: Path, args) -> "_packs.PackSet":
    """The org packs for this ledger, or a LedgerError: a pack that cannot be read stops the decision, it is never skipped."""
    try:
        return _packs.load(repo_of(path, args.repo), Path(args.user_packs) if args.user_packs else None).raise_for_problems()
    except _packs.PackError as error:
        raise LedgerError(error.problems) from None


def with_packs_seen(data: dict, packset) -> tuple:
    """(ledger with the pack names this run saw added to `packs`, the names that were new). Names only, sorted, no repeats."""
    new = [name for name in packset.names() if name not in data["packs"]]
    if new:
        data = {**data, "packs": sorted({*data["packs"], *new})}
    return data, new


def today_of(args) -> str:
    try:
        return _packs.valid_day(args.date) if args.date else datetime.date.today().isoformat()
    except _packs.PackError as error:
        raise LedgerError(error.problems) from None


def _command_set(args, path: Path) -> int:
    rule = load(Path(args.rule), what="rule file") if args.rule else None
    if args.rule and not isinstance(rule, dict):
        raise LedgerError(f"{args.rule}: expected one mapping holding the rule's fields")
    if args.from_catalog:
        rule = rule_from_catalog(args.from_catalog, args.id, args.tier, args.baseline)
    with locked(path):
        return _record_decision(args, path, rule)


def _record_decision(args, path: Path, rule) -> int:
    data = load_valid(path) if path.exists() else empty_ledger()
    today = args.date or datetime.date.today().isoformat()  # a malformed date is refused by the schema check on save
    packset = load_packs(path, args)
    held = _packs.binding(packset, args.id, find_rule(data, args.id), today)
    if held and args.status != "accepted":
        what = f"recorded as {args.status}" + (" with a deviation" if args.deviation is not None else "")
        raise LedgerError(_packs.refusal(args.id, held, find_rule(data, args.id), today, what))
    _say_reason_lost(data, args)
    updated = record(data, args.id, args.status, today, args.note, args.revisit_after, rule, args.deviation)
    updated, new = with_packs_seen(updated, packset)
    save(path, updated)
    print(f"recorded {args.id}: {outcome(args.status, find_rule(updated, args.id)['decision'])}")
    if new:
        print(f"recorded pack names seen: {', '.join(new)}")
    return 0


def _command_waive(args, path: Path) -> int:
    for field, value in (("--owner", args.owner), ("--reason", args.reason)):
        if blank(value):
            raise LedgerError(f"{field}: a waiver needs {WAIVER_PARTS[field]} that shows something; it is recorded in the ledger")
    today = today_of(args)
    try:
        expiry = _packs.valid_day(args.expiry)
    except _packs.PackError as error:
        raise LedgerError(f"--expiry {error}") from None
    if expiry < today:
        raise LedgerError(f"--expiry {expiry}: already past (today is {today}); a waiver stands through its expiry day")
    rule = rule_from_catalog(args.from_catalog, args.id, args.tier, args.baseline) if args.from_catalog else None
    with locked(path):
        return _record_waiver(args, path, rule, today, expiry)


def _record_waiver(args, path: Path, rule, today: str, expiry: str) -> int:
    data = load_valid(path) if path.exists() else empty_ledger()
    packset = load_packs(path, args)
    if not packset.requirements(args.id):
        raise LedgerError(f"{args.id}: no pack marks it required, so there is nothing to waive; "
                          "record a skip with `ledger.py set` instead")
    updated = record(data, args.id, "skipped", today, args.note, None, rule, None)
    entry = find_rule(updated, args.id)
    entry["waiver"] = {"owner": args.owner.strip(), "reason": args.reason.strip(), "expiry": expiry}
    entry.setdefault("history", []).append({"date": today, "summary": f"waiver recorded until {expiry}"})
    updated, new = with_packs_seen(updated, packset)
    save(path, updated)
    print(f"waived {args.id} until {expiry}, owner {entry['waiver']['owner']}; it is required again the day after")
    if new:
        print(f"recorded pack names seen: {', '.join(new)}")
    return 0


def _say(note: str, dry_run: bool) -> str:
    """A note starting with "added " keeps its own verb; any other note follows "changed "."""
    if note.startswith("added "):
        return ("would add " + note[len("added "):]) if dry_run else note
    return ("would change " if dry_run else "changed ") + note


def _command_migrate(args, path: Path) -> int:
    if args.dry_run or not _needs_migration(path):
        return _migrate_file(args, path)
    with locked(path):
        return _migrate_file(args, path)


def _needs_migration(path: Path) -> bool:
    """Whether the ledger reads as an older format, so that migrate has something to write; any other state is reported by _migrate_file."""
    try:
        return format_version(load(path)) < CURRENT_VERSION
    except LedgerError:
        return False


def _migrate_file(args, path: Path) -> int:
    data = load(path)  # names a file it cannot read, or that is not UTF-8, instead of failing on the next line
    old_text = path.read_text(encoding="utf-8").replace("\r\n", "\n")
    notes = []
    data, steps = migrate(data, notes)
    problems = validate(data)
    if problems:
        raise LedgerError(problems)
    if not steps:
        print(f"already at {SCHEMA_FORMAT}; nothing to do")
        return 0
    if args.dry_run:
        diff = difflib.unified_diff(old_text.splitlines(True), dumps(data).splitlines(True), "current", "migrated")
        sys.stdout.write("".join(diff))
    else:
        save(path, data)
    for note in notes:
        print(_say(note, args.dry_run))
    print(("would migrate: " if args.dry_run else "migrated: ") + ", ".join(steps))
    return 0


def hit_count(text: str) -> int:
    """An argparse type for a detect hit count: a whole number from 0 to MAX_BASELINE."""
    try:
        number = int(text)
    except ValueError:
        number = -1
    if not 0 <= number <= MAX_BASELINE:
        raise argparse.ArgumentTypeError(f"{text!r} is not a hit count: a whole number from 0 to {MAX_BASELINE}")
    return number


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="ledger.py", description=__doc__.split("\n")[0])
    parser.add_argument("--file", default=str(DEFAULT_FILE), help="ledger path (default: %(default)s)")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("validate", help="check the file against the schema").set_defaults(run=_command_validate)
    get = commands.add_parser("get", help="print the ledger, one rule, or one field of a rule")
    get.add_argument("id", nargs="?")
    get.add_argument("field", nargs="?", help="dotted path inside the rule, e.g. decision.date")
    get.set_defaults(run=_command_get)
    record_cmd = commands.add_parser("set", help="record the user's decision on a rule")
    record_cmd.add_argument("id")
    record_cmd.add_argument("status")
    record_cmd.add_argument("--note", help="the user's own words")
    record_cmd.add_argument("--revisit-after", metavar="DATE", help="required for deferred")
    record_cmd.add_argument("--deviation", metavar="REASON", nargs="?", const="",
                            help="with skipped: keep the repository's own convention, and say why (required)")
    record_cmd.add_argument("--date", metavar="DATE", help="decision date (default: today)")
    record_cmd.add_argument("--rule", metavar="FILE", help="fields of a rule not yet in the ledger")
    record_cmd.add_argument("--from-catalog", metavar="FILE",
                            help="take the fields of a rule not yet in the ledger from this catalog file's entry")
    record_cmd.add_argument("--tier", choices=("enforced", "instructed", "advisory"),
                            help="with --from-catalog: the tier the user accepted (default: the entry's)")
    record_cmd.add_argument("--baseline", type=hit_count, metavar="HITS",
                            help="with --from-catalog: detect's hit count, written as detection.baseline and last_count")
    record_cmd.add_argument("--repo", metavar="DIR", help="repository whose org packs apply (default: the folder holding the ledger folder)")
    record_cmd.add_argument("--user-packs", metavar="DIR", help="also read the org packs in this user-level folder")
    record_cmd.set_defaults(run=_command_set)
    waive = commands.add_parser("waive", help="set aside a rule an org pack requires, with an owner, a reason and an expiry")
    waive.add_argument("id")
    waive.add_argument("--owner", required=True, help="who answers for setting it aside")
    waive.add_argument("--reason", required=True, help="why")
    waive.add_argument("--expiry", required=True, metavar="DATE", help="the last day the waiver stands, YYYY-MM-DD")
    waive.add_argument("--note", help="the user's own words")
    waive.add_argument("--date", metavar="DATE", help="decision date, and the day waivers are judged by (default: today)")
    waive.add_argument("--from-catalog", metavar="FILE", help="a rule not yet in the ledger: take its fields from this catalog file's entry")
    waive.add_argument("--tier", choices=("enforced", "instructed", "advisory"), help="with --from-catalog: the tier of the new rule")
    waive.add_argument("--baseline", type=hit_count, metavar="HITS", help="with --from-catalog: detect's hit count")
    waive.add_argument("--repo", metavar="DIR", help="repository whose org packs apply (default: the folder holding the ledger folder)")
    waive.add_argument("--user-packs", metavar="DIR", help="also read the org packs in this user-level folder")
    waive.set_defaults(run=_command_waive)
    upgrade = commands.add_parser("migrate", help="upgrade an older ledger to the current format")
    upgrade.add_argument("--dry-run", action="store_true", help="show the diff, write nothing")
    upgrade.set_defaults(run=_command_migrate)
    return parser


def main(argv: list) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.command == "set":
        if args.from_catalog and args.rule:
            parser.error("use --from-catalog or --rule, not both")
        if (args.tier or args.baseline is not None) and not args.from_catalog:
            parser.error("--tier and --baseline go with --from-catalog")
    try:
        return args.run(args, Path(args.file))
    except LedgerError as error:
        for problem in error.problems:
            print(problem, file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
