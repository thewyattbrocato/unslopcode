"""Say whether a catalog rule is already enforced by the repository's own ruff setup, before it is proposed as an instruction.

    redundancy.py [ROOT] --checks FILE [FILE ...] [--rule ID ...] [--timeout SECONDS]

A catalog entry that a ruff rule backs gets one of four outcomes, each with the file and line it came from:

  enforced-and-run    the repository's own ruff configuration selects every code of the rule, and a CI workflow, a
                      Makefile recipe, a pre-commit hook, a tox command or a nox session NAMES a `ruff check`. The value
                      stays for a stable schema; its meaning is "named", not "enforced in CI" (see the limit below)
  enforced-by-config  the configuration selects it and no such automation was found
  not-enforced        the configuration does not select it (ruff's own default selection is not the repository's
                      configuration; `enabled_by_ruff_default` says when it would enable the rule anyway)
  unknown             ruff is missing, fails, cannot read the configuration or does not finish; a per-file ignore
                      covers more than test, fixture, generated or vendored files; an automation file cannot be read or
                      runs ruff only with options that change what it checks; a ruff configuration sits in a
                      subfolder. Never a guess, and never reported as enforced.

A rule that ast-grep, eslint, knip, vulture or a script check backs is `not-covered`: "not covered by this screen". Nothing but
ruff, and git to list the tracked files, is started, so no eslint configuration is loaded and no repository code
runs. ruff decides what is enabled (`check --show-settings`; nothing here merges configuration); the files are read
only for the line a fact stands on.
A rule with several codes is enforced only when every code is selected.

Prints one JSON object, then exits 0 (clean: no rule is enforced and none is unknown), 1 (findings: some rule is
already enforced; the `card_line` of each is the one plain line for its proposal card) or 2 (inconclusive: some ruff
rule is unknown, a usage error or a crash). `status` is `clean`, `findings` or `inconclusive` and `reasons` lists each
cause as {kind, tool, checks, message}: tool-missing, tool-failed, timeout, config-unreadable, no-files, nested-config,
per-file-ignored, automation-unreadable or automation-overridden. An inconclusive run still lists every outcome it has.

This screen reports what the configuration selects and what the automation files name. It does not say which files ruff
reads (`exclude`, `.gitignore`), a `# ruff: noqa` comment, or whether the automation succeeds. Modifiers that change whether the check can fail or which files it covers (step-level continue-on-error, allow_failure, success_codes, hook file filters, action inputs, quoted or variable flags, negation, background jobs) are not read, so the outcome means 'named', not 'enforced in CI'. A pre-commit hook's `args:` written as a flow list across several lines, as a block scalar (`args: >-`) or split by a comment line is not read either, so such a hook is still reported as naming a ruff check.
Standard library only, read-only, no network.
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import sys
from typing import Callable, Dict, List, Optional, Set, Tuple

import _automation
import _ruffconf
import detect
import inventory

OUTCOMES = ("enforced-and-run", "enforced-by-config", "not-enforced", "unknown", "not-covered")
ENFORCED = ("enforced-and-run", "enforced-by-config")
STATUS_EXIT = {"clean": 0, "findings": 1, "inconclusive": 2}
NOT_COVERED = "not covered by this screen"
SOURCE_FREE = frozenset({"test", "fixture", "generated", "vendored"})  # path classes no catalog rule reads as source
RUFF_DOWN = ("tool-missing", "tool-failed", "timeout", "config-unreadable")
REASON_ORDER = ("tool-missing", "tool-failed", "timeout", "config-unreadable", "no-files", "nested-config", "per-file-ignored",
                "automation-unreadable", "automation-overridden")
SKIPPED_DIRS = frozenset({".git", "node_modules", ".venv", "venv", "__pycache__", ".tox", ".nox"})
WALK_LIMIT = 50000
NO_AUTOMATION = "I found no CI, Makefile, pre-commit, tox or nox file that names a ruff check"
LIMIT = (
    "Modifiers that change whether the check can fail or which files it covers (step-level continue-on-error, "
    "allow_failure, success_codes, hook file filters, action inputs, quoted or variable flags, negation, background "
    "jobs) are not read, so the outcome means 'named', not 'enforced in CI'.")


def repository_files(root: str) -> List[str]:
    """The tracked paths, or every path under a folder that is not a git repository (links not followed)."""
    try:
        return inventory.list_files(root)
    except SystemExit:
        pass
    found: List[str] = []
    for base, folders, names in os.walk(root):
        folders[:] = sorted(name for name in folders if name not in SKIPPED_DIRS)
        found += [os.path.relpath(os.path.join(base, name), root).replace(os.sep, "/") for name in sorted(names)]
        if len(found) > WALK_LIMIT:
            break
    return sorted(found)


def nested_configs(root: str, files: List[str]) -> List[str]:
    """Ruff configuration files below the root: ruff uses the nearest one for the files under it."""
    found = []
    for path in files:
        folder, _, name = path.rpartition("/")
        if not folder or inventory.classify_path(path) in ("vendored", "generated", "fixture", "sensitive"):
            continue
        if name in ("ruff.toml", ".ruff.toml"):
            found.append(path)
        elif name == "pyproject.toml" and b"[tool.ruff" in (inventory.read_file(root, path) or b""):
            found.append(path)
    return found


def place(found: Optional[dict]) -> str:
    if not found:
        return ""
    return f"{found['file']}:{found['line']}" if found.get("line") else str(found["file"])


def evidence(rule: dict) -> str:
    """The facts a card line and an export note both say, from a rule's config and automation."""
    codes = ", ".join(item["code"] for item in rule["codes"])
    text = f"your ruff configuration selects {codes} ({place(rule['config'])})"
    if rule["outcome"] == "enforced-and-run":
        text += f" and your automation names a ruff check ({place(rule['automation'][0])})"
    return text


def card_line(rule: dict) -> Optional[str]:
    if rule["outcome"] == "enforced-and-run":
        return f"Redundancy: {evidence(rule)}; an instruction line may add text without adding enforcement."
    if rule["outcome"] == "enforced-by-config":
        return (f"Redundancy: {evidence(rule)}; {NO_AUTOMATION}, so nothing here shows the rule is checked on every change.")
    return None


def blocked_by(settings: _ruffconf.Settings, codes: List[str]) -> Tuple[List[_ruffconf.PerFileIgnore], List[_ruffconf.PerFileIgnore]]:
    """(per-file ignores that name the codes but touch no source file, those that may touch one)."""
    harmless, blocking = [], []
    for ignore in settings.per_file_ignores:
        if not set(ignore.codes) & set(codes):
            continue
        classes = inventory.classify_path(detect.placeholder_path(ignore.pattern))
        (harmless if not ignore.negated and classes in SOURCE_FREE else blocking).append(ignore)
    return harmless, blocking


def empty_rule(check: dict, outcome: str, note: str, codes: Optional[List[dict]] = None) -> dict:
    return {"id": check["id"], "tool": check["tool"], "refs": list(check["refs"]), "outcome": outcome, "codes": codes or [],
            "config": None, "automation": [], "exceptions": [], "card_line": None, "note": note}


def unknown_rule(check: dict, message: str) -> dict:
    """A rule ruff could not be asked about: nothing is known of its codes."""
    codes = [{"code": ref, "enabled": None, "selected_by_config": None, "enabled_by_ruff_default": None} for ref in check["refs"]]
    return empty_rule(check, "unknown", message, codes)


def undecided(rule: dict, kind: str, message: str, causes: List[dict]) -> dict:
    """The rule as unknown, with what ruff did say about its codes kept, and the cause recorded."""
    causes.append({"kind": kind, "check": rule["id"], "message": message})
    return {**rule, "outcome": "unknown", "note": message, "automation": [], "exceptions": [], "card_line": None}


def judge_rule(check: dict, root: str, exe: str, timeout: int, settings: _ruffconf.Settings, default: set,
               chain: List[str], scan: _automation.Scan, causes: List[dict]) -> dict:
    codes: List[str] = []
    for ref in check["refs"]:
        codes += sorted(_ruffconf.expand(exe, root, ref, timeout) or {ref})
    configured = bool(chain) and settings.config_path is not None
    cache: Dict[str, Set[str]] = {}

    def covered(selector: str, code: str) -> bool:
        """Whether ruff's own expansion of the selector holds the code; a plain prefix test when ruff cannot expand it."""
        if selector == "ALL":
            return True
        if selector not in cache:
            try:
                cache[selector] = _ruffconf.expand(exe, root, selector, timeout)
            except _ruffconf.RuffFailure:
                return _ruffconf.covers(selector, code)
        return code in cache[selector]

    rows, lines = [], []
    for code in codes:
        enabled, by_default = code in settings.enabled, code in default
        line = _ruffconf.find_selector(root, chain, code, covered) if configured and enabled else None
        rows.append({"code": code, "enabled": enabled, "selected_by_config": bool(configured and enabled and (line or not by_default)),
                     "enabled_by_ruff_default": by_default})
        lines.append(line)
    rule = empty_rule(check, "not-enforced", "the repository's ruff configuration does not select it", rows)
    selected = [row["selected_by_config"] for row in rows]
    if any(selected):
        first = next(line for line, chosen in zip(lines, selected) if chosen)
        rule["config"] = first or {"file": chain[0], "line": None, "selector": None}
    if not selected or not all(selected):
        if any(row["enabled_by_ruff_default"] for row in rows):
            rule["note"] += "; ruff's own default selection enables it when no configuration names it"
        return rule
    harmless, blocking = blocked_by(settings, codes)
    if blocking:
        names = ", ".join(sorted({f"{ignore.pattern}" for ignore in blocking}))
        message = (f"ruff ignores {', '.join(codes)} for files matching {names}, which may include source files; "
                   "this screen does not work out which files that covers")
        return undecided(rule, "per-file-ignored", message, causes)
    rule["exceptions"] = [{"pattern": ignore.pattern, "codes": [c for c in ignore.codes if c in codes],
                           **_ruffconf.find_pattern(root, chain, ignore.pattern)} for ignore in harmless]
    if scan.runs:
        rule.update(outcome="enforced-and-run", automation=list(scan.runs),
                    note=f"selected by the ruff configuration and named by the repository's automation. {LIMIT}")
    elif scan.unreadable or scan.altered:
        if scan.unreadable:
            kind, message = "automation-unreadable", "automation files that could not be read: " + ", ".join(scan.unreadable)
        else:
            kind = "automation-overridden"
            message = ("automation runs ruff check with options that change what it checks or whether its failure counts "
                       f"({place(scan.altered[0])}), so a file cannot say whether this rule is checked")
        return undecided(rule, kind, message, causes)
    else:
        rule.update(outcome="enforced-by-config", note="selected by the ruff configuration; no automation that names a ruff check was found")
    rule["card_line"] = card_line(rule)
    return rule


def group_reasons(causes: List[dict]) -> List[dict]:
    grouped: Dict[Tuple[str, str], dict] = {}
    for cause in causes:
        entry = grouped.setdefault((cause["kind"], cause["message"]),
                                   {"kind": cause["kind"], "tool": "ruff", "checks": [], "message": cause["message"]})
        entry["checks"].append(cause["check"])
    return sorted(grouped.values(), key=lambda entry: (REASON_ORDER.index(entry["kind"]), entry["checks"][:1], entry["message"]))


def screen(root: str, checks: List[dict], timeout: int = 60, which: Callable[[str], Optional[str]] = shutil.which) -> dict:
    """The report for `checks`, each {id, tool, refs}; see the module docstring for its fields."""
    files = repository_files(root)
    scan = _automation.scan(root, files)
    ruff_checks = [check for check in checks if check["tool"] == "ruff"]
    ruff = {"status": "not-needed", "version": "", "config_file": None}
    causes: List[dict] = []
    rules: Dict[str, dict] = {check["id"]: empty_rule(check, "not-covered", NOT_COVERED) for check in checks if check["tool"] != "ruff"}
    if ruff_checks:
        exe = which("ruff")
        try:
            if exe is None:
                raise _ruffconf.RuffFailure("tool-missing", "ruff is not installed (not found on PATH), so the repository's ruff configuration could not be resolved")
            ruff["version"] = _ruffconf.version(exe, root, timeout)
            settings = _ruffconf.resolve(exe, root, timeout)
            default = _ruffconf.defaults(exe, root, timeout)
            ruff["status"] = "ok"
            relative = _ruffconf.inside(root, settings.config_path) if settings.config_path else None
            ruff["config_file"] = relative
            chain = _ruffconf.config_chain(root, settings.config_path) if relative else []
            nested = nested_configs(root, files)
            for check in ruff_checks:
                if nested:
                    message = ("ruff configuration files in subfolders (" + ", ".join(nested[:3]) + ") apply to the files under them "
                               "and are not resolved by this screen")
                    causes.append({"kind": "nested-config", "check": check["id"], "message": message})
                    rules[check["id"]] = unknown_rule(check, message)
                else:
                    rules[check["id"]] = judge_rule(check, root, exe, timeout, settings, default, chain, scan, causes)
        except _ruffconf.RuffFailure as failure:
            ruff["status"] = "missing" if failure.kind == "tool-missing" else "failed"
            causes.clear()  # what was judged before ruff failed is not kept: one cause for every ruff rule
            for check in ruff_checks:
                causes.append({"kind": failure.kind, "check": check["id"], "message": str(failure)})
                rules[check["id"]] = unknown_rule(check, str(failure))
    ordered = [rules[check["id"]] for check in checks]
    counts = {name: sum(rule["outcome"] == name for rule in ordered) for name in OUTCOMES}
    reasons = group_reasons(causes)
    status = "inconclusive" if counts["unknown"] else "findings" if any(counts[name] for name in ENFORCED) else "clean"
    return {"status": status, "reasons": reasons, "root": root, "ruff": ruff,
            "automation": {"files_read": scan.files_read, "runs": scan.runs, "altered": scan.altered},
            "counts": counts, "rules": ordered}


def ledger_checks(rules: List[dict]) -> List[dict]:
    """Screen inputs from ledger rules: the detection a rule was accepted with names its tool and codes."""
    return [{"id": rule["id"], "tool": rule["detection"]["method"], "refs": detect.split_refs(rule["detection"].get("ref", ""))}
            for rule in rules if rule["detection"]["method"] == "ruff" and detect.split_refs(rule["detection"].get("ref", ""))]


def export_notes(root: str, rules: List[dict], timeout: int = 60) -> List[str]:
    """The lines an export prints on standard error about exported ruff-backed rules, as `note: ...` lines."""
    checks = ledger_checks(rules)
    if not checks:
        return []
    report = screen(root, checks, timeout)
    lines = []
    for rule in report["rules"]:
        if rule["outcome"] == "enforced-and-run":
            lines.append(f"note: redundancy: {rule['id']}: {evidence(rule)}; its exported line may add text without adding "
                         "enforcement. It is exported as you asked.")
    down = [reason for reason in report["reasons"] if reason["kind"] in RUFF_DOWN]
    for reason in down[:1]:
        lines.append(f"note: redundancy screen did not run: {reason['message']}")
    for reason in report["reasons"]:
        if reason["kind"] not in RUFF_DOWN + ("no-files",):  # a repository with no Python file has nothing to screen
            lines.append(f"note: redundancy screen could not decide for {', '.join(reason['checks'])}: {reason['message']}")
    return lines


def main(argv: List[str]) -> int:
    parser = argparse.ArgumentParser(description="Say whether a catalog rule is already enforced by the repository's own ruff setup.")
    parser.add_argument("root", nargs="?", default=".")
    parser.add_argument("--checks", nargs="+", required=True, metavar="FILE", help="catalog files, as for detect.py")
    parser.add_argument("--rule", action="append", default=[], metavar="ID", help="screen only this rule id; repeat for more")
    parser.add_argument("--timeout", type=int, default=60, help="seconds allowed per ruff run")
    args = parser.parse_args(argv)
    if not os.path.isdir(args.root):
        print(f"redundancy: {args.root} is not a folder", file=sys.stderr)
        return STATUS_EXIT["inconclusive"]
    try:
        checks = detect.load_checks(args.checks)
    except SystemExit as stop:
        print(stop.code if isinstance(stop.code, str) else "redundancy: could not load the checks", file=sys.stderr)
        return STATUS_EXIT["inconclusive"]
    known = {check["id"] for check in checks}
    missing = [rule_id for rule_id in args.rule if rule_id not in known]
    if missing:
        print(f"redundancy: not in the checks files: {', '.join(missing)}", file=sys.stderr)
        return STATUS_EXIT["inconclusive"]
    if args.rule:
        checks = [check for check in checks if check["id"] in args.rule]
    try:
        report = screen(args.root, checks, args.timeout)
    except Exception as error:  # a crash must not exit 1, which means findings
        print(f"redundancy: could not finish: {type(error).__name__}: {error}", file=sys.stderr)
        return STATUS_EXIT["inconclusive"]
    print(json.dumps(report, indent=2))
    return STATUS_EXIT[report["status"]]


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
