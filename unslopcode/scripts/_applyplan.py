"""Read a batch plan (the JSON fixplan.py writes) for fixapply.py, as untrusted input.

The plan is a file outside the repository, but nothing in it is trusted to be what fixplan.py wrote: it may have been
edited, written for another repository, or made by hand to push a path outside the repository, an option, a command or a
number past a cap into a command fixapply.py runs. So fixapply.py never runs a command, path or message that comes from the
plan as written. Here every field it uses is checked for its type and shape, every path is checked to be a plain path below
the folder the plan ran in, and every cap is taken from the plan only when it is inside the limits fixplan.py enforces. What
the plan records and fixapply.py compares with the repository later (the base commit, the blob ids, the tool and its
version, the test command) is only read here.

Standard library only.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
from typing import Dict, List, NamedTuple, Optional, Tuple

import _fixsites
import fixplan

MAX_PLAN_BYTES = 32 * 1024 * 1024
MAX_BATCHES = 500
MAX_SITES = 5000
MAX_REFS = 50
HEX = re.compile(r"^(?:[0-9a-f]{40}|[0-9a-f]{64})$")
RULE_ID = re.compile(r"^[a-z][a-z0-9]*(?:-[a-z][a-z0-9]*)+-[0-9]{3}$")
REF = re.compile(r"^[A-Za-z@][A-Za-z0-9_@/.-]{0,100}$")
TOOLS = ("ruff", "eslint", "ast-grep", "script")


class PlanError(Exception):
    pass


class Site(NamedTuple):
    file: str  # from the plan's root, as the plan wrote it
    line: int
    rule: str
    tested_by: str
    edits: Tuple[Tuple[int, int, int], ...]
    changed_lines: int
    risk: int
    blob: str  # "" for a site of a batch (the batch carries the blobs)

    @property
    def id(self) -> str:
        return f"{self.file}:{self.line}"


class Batch(NamedTuple):
    number: int
    of: int
    files: Tuple[str, ...]
    sites: Tuple[Site, ...]
    blobs: Dict[str, str]


class Plan(NamedTuple):
    digest: str  # sha256 of the plan file's bytes
    root: str
    prefix: str
    rule: str
    tool: str
    tool_path: str
    tool_version: str
    refs: Tuple[str, ...]
    base_head: str
    base_tree: str
    command: Optional[str]
    command_root: str
    scope: Optional[str]
    max_sites: int
    max_lines: int
    tree_clean: bool
    blockers: Tuple[str, ...]
    batches: Tuple[Batch, ...]
    singles: Tuple[Site, ...]
    safe_sites: Dict[str, Tuple[str, ...]]  # file -> ids of every safe site of the plan in it, batched or not


def fail(where: str, why: str) -> PlanError:
    return PlanError(f"{where}: {why}")


def mapping(value: object, where: str) -> dict:
    if not isinstance(value, dict):
        raise fail(where, "is not an object")
    return value


def sequence(value: object, where: str) -> list:
    if not isinstance(value, list):
        raise fail(where, "is not a list")
    return value


def text(value: object, where: str, limit: int = 4096, allow_empty: bool = False) -> str:
    if not isinstance(value, str) or (not value and not allow_empty) or len(value) > limit or "\0" in value:
        raise fail(where, "is not a text of a sane length")
    return value


def whole(value: object, where: str, low: int, high: int) -> int:
    if type(value) is not int or not low <= value <= high:
        raise fail(where, f"is not a whole number from {low} to {high}")
    return value


def hexid(value: object, where: str) -> str:
    if not isinstance(value, str) or not HEX.match(value):
        raise fail(where, "is not a git object id")
    return value


def path(value: object, where: str) -> str:
    """A plain relative path: no empty part, no `.` or `..` part, nothing absolute, no NUL."""
    value = text(value, where)
    if value.startswith("/") or value.endswith("/") or any(part in ("", ".", "..") for part in value.split("/")):
        raise fail(where, f"{fixplan.show(value)} is not a plain path below the plan's folder")
    return value


def edits_of(value: object, where: str) -> Tuple[Tuple[int, int, int], ...]:
    if not _fixsites.valid_edits(value) or not value:
        raise fail(where, "is not a list of edits (first line, last line, lines added)")
    return tuple((edit[0], edit[1], edit[2]) for edit in value)


def read_site(item: object, where: str, single: bool) -> Site:
    item = mapping(item, where)
    edits = edits_of(item.get("edits"), f"{where}.edits")
    if single and item.get("fix") != "safe":
        raise fail(where, "is listed as one at a time but its fix is not marked safe")
    return Site(path(item.get("file"), f"{where}.file"), whole(item.get("line"), f"{where}.line", 1, 10 ** 9),
                text(item.get("rule"), f"{where}.rule", 300), text(item.get("tested_by", ""), f"{where}.tested_by", 600, True),
                edits, _fixsites.changed_lines([list(edit) for edit in edits]),
                whole(item.get("risk", 0), f"{where}.risk", 0, 10 ** 6), hexid(item.get("blob"), f"{where}.blob") if single else "")


def read_batch(item: object, index: int, count: int, max_sites: int, max_lines: int) -> Batch:
    where = f"batches[{index}]"
    item = mapping(item, where)
    if whole(item.get("number"), f"{where}.number", 1, MAX_BATCHES) != index + 1:
        raise fail(where, "its number is not its place in the plan")
    sites = tuple(read_site(s, f"{where}.sites[{i}]", False) for i, s in enumerate(sequence(item.get("sites"), f"{where}.sites")))
    files = tuple(path(f, f"{where}.files") for f in sequence(item.get("files"), f"{where}.files"))
    if not sites or len(sites) > max_sites:
        raise fail(where, f"holds {len(sites)} sites, and the plan's own cap is {max_sites}")
    if sum(s.changed_lines for s in sites) > max_lines:
        raise fail(where, f"holds more changed lines than the plan's own cap of {max_lines}")
    if len(set(files)) != len(files) or set(files) != {s.file for s in sites}:
        raise fail(where, "its files are not exactly the files of its sites")
    if len({s.id for s in sites}) != len(sites):
        raise fail(where, "names a site twice")
    blobs = mapping(item.get("blobs"), f"{where}.blobs")
    if set(blobs) != set(files):
        raise fail(where, "its blob ids are not exactly for its files")
    return Batch(index + 1, count, files, sites, {name: hexid(blobs[name], f"{where}.blobs") for name in files})


def load(source: str) -> Plan:
    """The validated plan in the file `source`; PlanError says what is wrong with it."""
    try:
        with open(source, "rb") as handle:
            data = handle.read(MAX_PLAN_BYTES + 1)
    except OSError as error:
        raise PlanError(f"{fixplan.show(source)}: cannot read the plan: {error.strerror or error}") from None
    if len(data) > MAX_PLAN_BYTES:
        raise PlanError(f"{fixplan.show(source)}: the plan is larger than {MAX_PLAN_BYTES} bytes")
    try:
        raw = json.loads(data.decode("utf-8"), parse_constant=lambda name: (_ for _ in ()).throw(ValueError(name)))
    except (ValueError, RecursionError):
        raise PlanError(f"{fixplan.show(source)}: the plan is not valid JSON") from None
    raw = mapping(raw, "plan")
    if raw.get("kind") != "batch-plan" or raw.get("plan_version") != fixplan.PLAN_VERSION:
        raise PlanError("plan: this is not a batch plan of the version this command reads")
    root = text(raw.get("root"), "plan.root")
    if not os.path.isabs(root):
        raise fail("plan.root", "is not an absolute path")
    prefix = text(raw.get("prefix", ""), "plan.prefix", allow_empty=True)
    if prefix:
        if not prefix.endswith("/"):
            raise fail("plan.prefix", "is not a folder path")
        path(prefix[:-1], "plan.prefix")
    rule = text(raw.get("rule"), "plan.rule", 200)
    if not RULE_ID.match(rule):
        raise fail("plan.rule", f"{fixplan.show(rule)} is not a rule id")
    tool = mapping(raw.get("tool"), "plan.tool")
    tool_name = text(tool.get("name"), "plan.tool.name", 40)
    if tool_name not in TOOLS:
        raise fail("plan.tool.name", f"{fixplan.show(tool_name)} is not a tool the plan can name")
    refs = tuple(text(r, "plan.tool.refs", 120) for r in sequence(tool.get("refs"), "plan.tool.refs"))
    if not 1 <= len(refs) <= MAX_REFS or not all(REF.match(r) for r in refs):
        raise fail("plan.tool.refs", "is not a list of rule codes")
    base = mapping(raw.get("base"), "plan.base")
    tests = mapping(raw.get("tests"), "plan.tests")
    command = tests.get("command")
    command = None if command is None else text(command, "plan.tests.command", 2000)
    command_root = text(tests.get("root") or ".", "plan.tests.root", 1000)
    if command_root != ".":
        command_root = path(command_root, "plan.tests.root")
    caps = mapping(raw.get("caps"), "plan.caps")
    max_sites = whole(caps.get("max_sites"), "plan.caps.max_sites", 1, fixplan.LIMIT_MAX_SITES)
    max_lines = whole(caps.get("max_lines"), "plan.caps.max_lines", 1, fixplan.LIMIT_MAX_LINES)
    items = sequence(raw.get("batches"), "plan.batches")
    singles_raw = sequence(raw.get("one_at_a_time"), "plan.one_at_a_time")
    if len(items) > MAX_BATCHES or len(singles_raw) > MAX_SITES or sum(
            len(mapping(b, "plan.batches").get("sites") or []) for b in items) > MAX_SITES:
        raise PlanError("plan: it holds more batches or sites than this command applies from one plan")
    batches = tuple(read_batch(item, index, len(items), max_sites, max_lines) for index, item in enumerate(items))
    singles = tuple(read_site(item, f"one_at_a_time[{i}]", True) for i, item in enumerate(singles_raw))
    peaks = [max(s.risk for s in batch.sites) for batch in batches]
    if peaks != sorted(peaks, reverse=True):
        raise PlanError("plan: the batches are not in order of their riskiest site, so the plan was not written by fixplan.py")
    seen: Dict[str, str] = {}
    for batch in batches:
        for name in batch.files:
            if name in seen:
                raise PlanError(f"plan: {fixplan.show(name)} is in two batches")
            seen[name] = f"batch {batch.number}"
    safe: Dict[str, List[str]] = {}
    for batch in batches:
        for site in batch.sites:
            safe.setdefault(site.file, []).append(site.id)
    for site in singles:
        if site.file in seen:
            raise PlanError(f"plan: {fixplan.show(site.file)} has sites in a batch and sites one at a time")
        safe.setdefault(site.file, []).append(site.id)
    working = mapping(raw.get("working_tree"), "plan.working_tree")
    blockers = tuple(text(b, "plan.f2_blockers", 300) for b in sequence(raw.get("f2_blockers", []), "plan.f2_blockers"))
    scope = raw.get("scope")
    return Plan(
        hashlib.sha256(data).hexdigest(), root, prefix, rule, tool_name,
        text(tool.get("path"), "plan.tool.path"), text(tool.get("version", ""), "plan.tool.version", 300, True), refs,
        hexid(base.get("head"), "plan.base.head"), hexid(base.get("tree"), "plan.base.tree"), command, command_root,
        None if scope is None else path(scope, "plan.scope"), max_sites, max_lines, working.get("clean") is True, blockers,
        batches, singles, {name: tuple(ids) for name, ids in safe.items()})
