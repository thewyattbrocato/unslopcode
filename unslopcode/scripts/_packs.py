"""Read org packs, the files an org's own tooling puts in a repository to mark catalog rules required.

A pack is data. This module reads it and nothing else: it never downloads a pack, never runs or imports anything a
pack says, never writes a pack, and keeps no copy of one between two commands (every command reads the files again).
A pack carries `pack_version`, `name`, `publisher` and `rules` (`id`, `required`, `reason` each) and no rule text,
command, path or code; every other key is an error (assets/pack.schema.json). It can only name catalog rules.

Packs are read from two places and no other: `<repo>/.<name>/packs/*.yaml`, and, when a flag names it, one user-level
folder. Nothing in a folder is followed or read through a symlink, and a pack that cannot be read in full and as
written is an error that stops the command that needed it: a pack that is silently ignored would let a required rule
through. The one thing that is reported and ignored is an id that is not in the catalog.

PROVISIONAL OWNER-DELEGATED DEFAULTS (the owner delegated the pack format and the rules for how `required` meets
deviations and waivers to the project, and may change any of them): the limits in PACK_POLICY, the format above, and
the precedence written out in references/org-packs.md. The pack format and the limits are in this file and
assets/pack.schema.json and nowhere else; the precedence is in `binding`, `standing` and `waiver_valid` below.
"""
from __future__ import annotations

import datetime
import errno
import json
import os
import stat
from pathlib import Path
from typing import Dict, List, NamedTuple, Optional, Sequence, Tuple

import miniyaml
import schemalite
from _config import LEDGER_DIR
from _text import blank

SCHEMA_PATH = Path(__file__).resolve().parents[1] / "assets" / "pack.schema.json"
CATALOG_DIR = Path(__file__).resolve().parents[1] / "assets" / "catalog"
FOLDER = (LEDGER_DIR, "packs")  # <repo>/<ledger dir>/packs
SUFFIX = ".yaml"
BOM = b"\xef\xbb\xbf"


class PackPolicy(NamedTuple):
    max_bytes: int  # one pack file; a larger one is refused before it is parsed
    max_files: int  # pack files in one folder
    max_rules: int  # entries in one pack


# PROVISIONAL OWNER-DELEGATED DEFAULT: the owner may change these numbers; this is the only place they are written.
PACK_POLICY = PackPolicy(max_bytes=65536, max_files=50, max_rules=200)


class PackError(Exception):
    def __init__(self, problems):
        self.problems = [problems] if isinstance(problems, str) else list(problems)
        super().__init__("\n".join(self.problems))


class Requirement(NamedTuple):
    pack: str  # the pack's name
    reason: str


class Pack(NamedTuple):
    name: str
    publisher: str
    label: str  # where it was read, for messages
    entries: List[dict]  # {"id", "required", "reason"} as written


class PackSet(NamedTuple):
    packs: List[Pack]
    problems: List[str]  # what stops a command: an unreadable or invalid pack
    ignored: List[dict]  # ids a pack names that are not in the catalog: {"id", "pack", "why"}
    notices: List[str]  # what the folder holds that is not read
    required: Dict[str, List[Requirement]]  # catalog rule id -> every pack that requires it

    def names(self) -> List[str]:
        return sorted({pack.name for pack in self.packs})

    def requirements(self, rule_id: str) -> List[Requirement]:
        return self.required.get(rule_id, [])

    def raise_for_problems(self) -> "PackSet":
        if self.problems:
            raise PackError(self.problems)
        return self


# ---- reading one file --------------------------------------------------------------------------------------------

def _label(path: Path, shown: Optional[str]) -> str:
    return shown or path.name


def read_pack_file(path: Path, shown: Optional[str] = None) -> bytes:
    """The bytes of one pack file, read once from one open file: a symlink, a pipe, a folder or a file past the size limit is refused.

    The file is opened without following a symlink and checked after it is open, so a file swapped for a link, or one
    that grows, between listing a folder and reading is still refused.
    """
    label = _label(path, shown)
    flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0) | getattr(os, "O_CLOEXEC", 0)
    try:
        descriptor = os.open(path, flags)
    except OSError as error:
        if error.errno == errno.ELOOP or os.path.islink(path):
            raise PackError(f"{label}: is a symlink; a pack is never read through one") from None
        raise PackError(f"{label}: cannot read it: {error.strerror or error}") from None
    try:
        if not stat.S_ISREG(os.fstat(descriptor).st_mode):
            raise PackError(f"{label}: is not a regular file")
        chunks, total = [], 0
        while total <= PACK_POLICY.max_bytes:
            chunk = os.read(descriptor, PACK_POLICY.max_bytes + 1 - total)
            if not chunk:
                break
            chunks.append(chunk)
            total += len(chunk)
        if total > PACK_POLICY.max_bytes:
            raise PackError(f"{label}: too large: a pack file is at most {PACK_POLICY.max_bytes} bytes")
        return b"".join(chunks)
    except OSError as error:
        raise PackError(f"{label}: cannot read it: {error.strerror or error}") from None
    finally:
        os.close(descriptor)


def _schema_problems(data, label: str) -> List[str]:
    schema = json.loads(SCHEMA_PATH.read_text(encoding="utf-8"))
    return [f"{label}: {problem}" for problem in schemalite.validate(schema, data)]


def parse_pack(raw: bytes, label: str) -> Pack:
    """A pack from the bytes of its file, or a PackError naming every problem found in it."""
    if not raw.strip():
        raise PackError(f"{label}: is empty")
    if raw.startswith(BOM):
        raise PackError(f"{label}: starts with a byte order mark; save it as UTF-8 without one")
    if b"\x00" in raw:
        raise PackError(f"{label}: contains a NUL byte")
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError:
        raise PackError(f"{label}: not valid UTF-8") from None
    try:
        data = miniyaml.loads(text.replace("\r\n", "\n"))
    except miniyaml.YamlError as error:
        raise PackError(f"{label}: {error}") from None
    problems = _schema_problems(data, label)
    if problems:
        raise PackError(problems)
    entries = data["rules"]
    if len(entries) > PACK_POLICY.max_rules:
        problems.append(f"{label}: {len(entries)} rules, a pack holds at most {PACK_POLICY.max_rules}")
    if blank(data["publisher"]):
        problems.append(f"{label}: publisher shows nothing")
    seen: Dict[str, int] = {}
    for index, entry in enumerate(entries):
        if blank(entry["reason"]):
            problems.append(f"{label}: rules[{index}] ({entry['id']}): a reason is needed and this one shows nothing")
        if entry["id"] in seen:
            problems.append(f"{label}: names {entry['id']} twice (rules[{seen[entry['id']]}] and rules[{index}]); name each rule once")
        seen.setdefault(entry["id"], index)
    if problems:
        raise PackError(problems)
    return Pack(data["name"], data["publisher"], label, entries)


# ---- finding the files -------------------------------------------------------------------------------------------

def list_pack_files(folder: Path) -> List[Path]:
    """The `*.yaml` entries directly in `folder`, sorted by name; files of any other name are not read."""
    found = sorted(path for path in folder.iterdir() if path.name.endswith(SUFFIX))
    if len(found) > PACK_POLICY.max_files:
        raise PackError(f"{folder.name}: {len(found)} pack files, at most {PACK_POLICY.max_files} are read; "
                        "remove the ones you do not need")
    return found


def catalog_ids() -> frozenset:
    """Every rule id in the built-in catalog. A catalog file that cannot be read is an error: with the ids unknown, a
    pack's required rule could be ignored as 'not in the catalog'."""
    ids = set()
    try:
        paths = sorted(CATALOG_DIR.glob("*.yaml"))
        for path in paths:
            data = miniyaml.loads(path.read_text(encoding="utf-8").replace("\r\n", "\n"))
            entries = data.get("entries", []) if isinstance(data, dict) else data
            ids.update(entry["id"] for entry in entries if isinstance(entry, dict) and isinstance(entry.get("id"), str))
    except (OSError, miniyaml.YamlError, UnicodeDecodeError) as error:
        raise PackError(f"the built-in catalog cannot be read ({error}); packs cannot be checked against it") from None
    return frozenset(ids)


def _read_folder(folder: Path, shown: str) -> Tuple[List[Pack], List[str], List[str]]:
    packs: List[Pack] = []
    problems: List[str] = []
    notices: List[str] = []
    try:
        files = list_pack_files(folder)
        others = sorted(path.name for path in folder.iterdir() if not path.name.endswith(SUFFIX))
    except PackError as error:
        return packs, list(error.problems), notices
    except OSError as error:
        return packs, [f"{shown}: cannot list it: {error.strerror or error}"], notices
    for name in others:
        notices.append(f"{shown}/{name}: ignored; only *{SUFFIX} files directly in the folder are read")
    for path in files:
        label = f"{shown}/{path.name}"
        try:
            packs.append(parse_pack(read_pack_file(path, label), label))
        except PackError as error:
            problems += error.problems
    return packs, problems, notices


def _repo_folder(root: Path) -> Tuple[Optional[Path], List[str]]:
    """<repo>/<ledger dir>/packs when it exists and no part of it is a symlink; (None, []) when there is none."""
    shown = "/".join(FOLDER)
    walked = root
    for part in FOLDER:
        walked = walked / part
        if walked.is_symlink():
            return None, [f"{shown}: {part} is a symlink; packs are never read through one"]
        if not walked.exists():
            return None, []
    if not walked.is_dir():
        return None, [f"{shown}: is not a folder"]
    return walked, []


def load(root: Path, user_dir: Optional[Path] = None) -> PackSet:
    """Every pack in the repository's pack folder and, when `user_dir` is given, in that folder; nothing else is read.

    The result lists what stops a command in `problems`; callers that act on packs call raise_for_problems().
    """
    root = Path(root).resolve()
    packs: List[Pack] = []
    problems: List[str] = []
    notices: List[str] = []
    folder, found = _repo_folder(root)
    problems += found
    if folder is not None:
        more, bad, note = _read_folder(folder, "/".join(FOLDER))
        packs, problems, notices = packs + more, problems + bad, notices + note
    if user_dir is not None:
        user = Path(user_dir).expanduser().resolve()
        shown = f"user packs {user}"
        if not user.is_dir():
            problems.append(f"--user-packs {user}: is not a folder")
        else:
            more, bad, note = _read_folder(user, shown)
            packs, problems, notices = packs + more, problems + bad, notices + note
    try:
        known = catalog_ids()
    except PackError as error:
        return PackSet(packs, problems + error.problems, [], notices, {})
    names: Dict[str, str] = {}
    for pack in packs:
        if pack.name in names:
            problems.append(f"{pack.label}: carries the pack name {pack.name} that {names[pack.name]} already carries; "
                            "a name belongs to one file")
        names.setdefault(pack.name, pack.label)
    required: Dict[str, List[Requirement]] = {}
    ignored: List[dict] = []
    for pack in packs:
        for entry in pack.entries:
            if entry["id"] not in known:
                ignored.append({"id": entry["id"], "pack": pack.name, "why": "not in the built-in catalog; a pack can only name catalog rules"})
            elif entry["required"]:
                required.setdefault(entry["id"], []).append(Requirement(pack.name, entry["reason"]))
    return PackSet(packs, problems, ignored, notices, required)


# ---- how a required rule meets the ledger -------------------------------------------------------------------------

def waiver_valid(waiver: Optional[dict], today: str) -> bool:
    """A waiver stands through its expiry day and ends the day after (dates are YYYY-MM-DD, so they compare as text)."""
    return isinstance(waiver, dict) and today <= waiver["expiry"]


def waived(entry: Optional[dict], today: str) -> bool:
    """A waiver sets a rule aside only while the rule is not accepted: accepting it ends the waiver's effect."""
    return entry is not None and entry["status"] != "accepted" and waiver_valid(entry.get("waiver"), today)


def standing(entry: Optional[dict], today: str) -> str:
    """accepted | waived | pending for a required rule, from the ledger's entry for it (None when the ledger has none).

    A rule is accepted when the ledger says so, waived while a waiver stands, and pending otherwise: not decided, set
    aside without a waiver, or set aside by a waiver that has expired, which makes it required again.
    """
    if entry is not None and entry["status"] == "accepted":
        return "accepted"
    if waived(entry, today):
        return "waived"
    return "pending"


def held(reqs: Sequence[Requirement], entry: Optional[dict], today: str) -> List[Requirement]:
    """The requirements that hold a rule to being accepted now: none when a waiver stands."""
    return [] if reqs and waived(entry, today) else list(reqs)


def binding(packset: PackSet, rule_id: str, entry: Optional[dict], today: str) -> List[Requirement]:
    """What holds `rule_id` to being accepted now: no requirement when no pack requires it or a waiver stands."""
    return held(packset.requirements(rule_id), entry, today)


def describe(reqs: Sequence[Requirement]) -> str:
    return "; ".join(f"{req.pack} ({req.reason})" for req in reqs)


def expired_text(entry: Optional[dict], today: str) -> str:
    waiver = entry.get("waiver") if entry is not None else None
    if isinstance(waiver, dict) and not waiver_valid(waiver, today):
        return f" Its waiver by {waiver['owner']} expired on {waiver['expiry']}, so it is required again."
    return ""


WAYS_OUT = "The only ways are to accept it (`ledger.py set {id} accepted`) or to record a waiver (`ledger.py waive {id} --owner ... --reason ... --expiry YYYY-MM-DD`)."


def refusal(rule_id: str, reqs: Sequence[Requirement], entry: Optional[dict], today: str, what: str) -> str:
    """The message for `what` (an action) refused on a required rule."""
    return (f"{rule_id}: required by {describe(reqs)}, so it cannot be {what}.{expired_text(entry, today)} "
            + WAYS_OUT.format(id=rule_id))


def valid_day(text: str) -> str:
    """`text` as a YYYY-MM-DD day, or a PackError."""
    try:
        if len(text) == 10 and datetime.date.fromisoformat(text).isoformat() == text:
            return text
    except ValueError:
        pass
    raise PackError(f"{text!r}: not a date; write YYYY-MM-DD")
