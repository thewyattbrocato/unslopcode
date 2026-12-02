"""The sites a rule's tool reports, and what the tool says about each site's fix. Used by fixplan.py.

Nothing here changes a file, and no tool is run with a flag that fixes: ruff gets --no-fix, eslint and ast-grep print
a fix and apply it only when asked, and they are not asked. Every function turns one tool's report into the same
shape, a list of diagnostics:

    {"file", "line", "rule", "safe": bool, "why": str, "edits": [[first_line, last_line, added_lines], ...]}

`safe` is true only when the tool itself marks the fix safe, as the reference says: ruff's own label, an eslint rule on
SAFE_ESLINT_FIXES or one the catalog marks `fix: safe`, an ast-grep rewrite the catalog marks `fix: safe`. A label this
script does not know, a missing label and a missing fix are all unsafe, and so is a ruff or eslint fix that only inserts text (an
empty range to replace), with every other site of its file: the apply step refuses a change with no old line, and the tool would
make that change while it fixed the file. `edits` are the original lines each edit
touches and how many lines it adds; they are an estimate for sizing a batch and the span the apply step's changed-lines check allows.
"""
from __future__ import annotations

import bisect
import os
import re
import shutil
import sys
import tempfile
from pathlib import Path
from typing import Dict, List, Optional, Tuple

import detect
import inventory

Diagnostic = dict
# eslint rules whose automatic fix is documented to be limited to cases that keep the program's behaviour. eslint
# labels a fix only as a fix or a suggestion, never as safe or unsafe, so a rule is trusted by name or not at all.
SAFE_ESLINT_FIXES = frozenset({"no-extra-boolean-cast", "no-useless-rename", "no-var", "prefer-const"})
ESLINT_LINE_BREAK = re.compile(r"\r\n|[\r\n  ]")
INSERTS = ("the fix only inserts text, and a line inserted by a tool cannot be told from one the user saved there, "
           "so the apply step refuses it and the site is left to the user")


def added_lines(text: str) -> int:
    return len(text.splitlines())


def leave_files_with_insertions(diagnostics: List[Diagnostic]) -> List[Diagnostic]:
    """A tool run on a file applies every fix of its rules there, the insertion the plan refused as well; so no site of such a file is safe."""
    files = {item["file"] for item in diagnostics if item["why"].endswith(INSERTS)}
    for item in diagnostics:
        if item["safe"] and item["file"] in files:
            item["safe"], item["why"] = False, f"the tool would also apply a fix in this file that only inserts text: {INSERTS}"
    return diagnostics


def merge(diagnostics: List[Diagnostic]) -> List[Diagnostic]:
    """One diagnostic per file:line site. A site is safe only when every diagnostic on it is."""
    sites: Dict[Tuple[str, int], Diagnostic] = {}
    for item in diagnostics:
        key = (item["file"], item["line"])
        site = sites.get(key)
        if site is None:
            sites[key] = {**item, "edits": [list(edit) for edit in item["edits"]], "rules": [item["rule"]]}
            continue
        site["rules"] = sorted(set(site["rules"]) | {item["rule"]})
        site["edits"] += [list(edit) for edit in item["edits"] if list(edit) not in site["edits"]]
        if site["safe"] and not item["safe"]:
            site["safe"], site["why"] = False, item["why"]
    result = []
    for key in sorted(sites):
        site = sites[key]
        site["rule"] = ",".join(site.pop("rules"))
        result.append(site)
    return result


# ---- ruff ---------------------------------------------------------------------------------------------------------

def ruff_edit(edit: dict) -> List[int]:
    start, end = edit["location"], edit["end_location"]
    last = end["row"] - 1 if end["row"] > start["row"] and end["column"] == 1 else end["row"]
    return [start["row"], last, added_lines(edit.get("content") or "")]


def ruff_fix(fix: object) -> Tuple[bool, str, List[List[int]]]:
    if not isinstance(fix, dict):
        return False, "ruff offers no fix for this site", []
    label = fix.get("applicability")
    edits = fix.get("edits")
    try:
        spans = [ruff_edit(edit) for edit in edits] if isinstance(edits, list) and edits else []
    except (KeyError, TypeError):
        spans = []
    if label == "safe":
        if any(isinstance(edit, dict) and edit.get("location") == edit.get("end_location") for edit in edits or []):
            return False, f"ruff marks the fix safe, but {INSERTS}", spans
        return True, "ruff marks the fix safe", spans
    if label == "unsafe":
        return False, "ruff marks the fix unsafe", spans
    if label == "display_only":
        return False, "ruff shows this fix for display only and does not apply it", spans
    return False, "ruff gave a fix safety label this script does not know, so it is treated as unsafe", spans


def ruff_report(exe: str, root: str, check: dict, scope: Optional[str], timeout: int, isolated: bool,
                targets: Optional[List[str]] = None) -> List[Diagnostic]:
    """What one ruff run reports: with the repository's own settings, or with `--isolated` on ruff's own defaults.

    `targets` names the files to look at (written from `root`) instead of the scope; they follow `--`, so a name that
    starts with a dash is a file and not an option.
    """
    argv = [exe, "check", "--select", ",".join(sorted(set(check["refs"]))), "--output-format", "json",
            "--no-cache", "--no-fix", "--exit-zero", *(["--isolated"] if isolated else []),
            *(["--", *targets] if targets else [scope or "."])]
    found: List[Diagnostic] = []
    for item in detect.run_json(argv, root, timeout, (0,)):
        code = item.get("code")
        if not code or not code.startswith(tuple(check["refs"])):
            continue
        safe, why, edits = ruff_fix(item.get("fix"))
        if item.get("cell") is not None:
            safe, why = False, "the diagnostic is in a notebook cell, whose lines are not the file's lines"
        found.append({"file": detect.relative_path(root, item["filename"]), "line": item["location"]["row"],
                      "column": item["location"].get("column"), "rule": code, "safe": safe, "why": why, "edits": edits})
    return found


def ruff_diagnostics(exe: str, root: str, check: dict, scope: Optional[str], timeout: int,
                     targets: Optional[List[str]] = None) -> List[Diagnostic]:
    """The sites ruff reports under the repository's settings, each judged by ruff's own defaults as well.

    A repository's settings can name rules whose fixes ruff then calls safe (`extend-safe-fixes`), so a label read under
    them is not trusted. A fix is safe only when ruff says so on its own defaults too, the label the apply command
    (which runs `--isolated`) acts on, and the edit span is the one from that run. A site ruff reports only under the
    repository's settings, whose fix this plan cannot judge, is unsafe.
    """
    defaults: Dict[Tuple[str, int, object, str], Diagnostic] = {}
    for item in ruff_report(exe, root, check, scope, timeout, True, targets):
        defaults.setdefault((item["file"], item["line"], item["column"], item["rule"]), item)
    found: List[Diagnostic] = []
    for item in ruff_report(exe, root, check, scope, timeout, False, targets):
        own = defaults.get((item["file"], item["line"], item["column"], item["rule"]))
        if own is None:
            item["safe"], item["why"] = False, "ruff on its own defaults does not report this site, so its fix cannot be judged"
        else:
            item["safe"] = own["safe"] and item["safe"]
            item["why"], item["edits"] = (item["why"] if own["safe"] else own["why"]), own["edits"]
        item.pop("column")
        found.append(item)
    return found


# ---- eslint -------------------------------------------------------------------------------------------------------

def utf16_line_starts(text: str) -> List[int]:
    """The offset, in UTF-16 code units as eslint counts, at which each line of `text` starts."""
    starts, position, last = [0], 0, 0
    for found in ESLINT_LINE_BREAK.finditer(text):
        position += sum(2 if ord(char) > 0xFFFF else 1 for char in text[last:found.end()])
        last = found.end()
        starts.append(position)
    return starts


def eslint_fix_lines(text: Optional[str], fix: dict, reported: Tuple[int, int]) -> List[int]:
    start, end = fix["range"]
    replacement = fix.get("text") or ""
    if text is None:
        return [reported[0], reported[1], added_lines(replacement)]
    starts = utf16_line_starts(text)
    first = bisect.bisect_right(starts, start)
    last = bisect.bisect_right(starts, end - 1) if end > start else first
    return [min(first, reported[0]), max(last, reported[1]), added_lines(replacement)]


def eslint_diagnostics(exe: str, root: str, check: dict, scope: Optional[str], timeout: int,
                       marked_safe: bool, targets: Optional[List[str]] = None) -> List[Diagnostic]:
    rules = [arg for ref in sorted(set(check["refs"])) for arg in ("--rule", f"{ref}: error")]
    argv = ([exe, "--format", "json", "--no-cache", *rules, "--", *targets] if targets
            else [exe, scope or ".", "--format", "json", "--no-cache", *rules])
    found: List[Diagnostic] = []
    for report in detect.run_json(argv, root, timeout, (0, 1)):
        path = detect.relative_path(root, report["filePath"])
        texts: Dict[str, Optional[str]] = {}
        for message in report["messages"]:
            rule = message.get("ruleId")
            if rule not in check["refs"]:
                continue
            fix = message.get("fix")
            reported = (message["line"], message.get("endLine") or message["line"])
            edits: List[List[int]] = []
            if isinstance(fix, dict) and isinstance(fix.get("range"), list) and len(fix["range"]) == 2:
                if path not in texts:
                    texts[path] = source_text(root, path)
                edits = [eslint_fix_lines(texts[path], fix, reported)]
                if fix["range"][0] == fix["range"][1]:
                    safe, why = False, f"eslint's fix is for a rule that may be safe, but {INSERTS}"
                elif marked_safe or rule in SAFE_ESLINT_FIXES:
                    safe, why = True, ("the catalog marks the fix safe" if marked_safe else "eslint rule is on the skill's safe-fix list")
                else:
                    safe, why = False, ("eslint gives its automatic fixes no safety label and this rule is not on the safe-fix "
                                        "list, so the fix is treated as unsafe")
            elif message.get("suggestions"):
                safe, why = False, "eslint offers only a suggestion, which can change behaviour"
            else:
                safe, why = False, "eslint offers no fix for this site"
            found.append({"file": path, "line": message["line"], "rule": rule, "safe": safe, "why": why, "edits": edits})
    return found


def source_text(root: str, path: str) -> Optional[str]:
    """The text of a tracked source file as eslint saw it (no byte order mark), or None when it may not be read."""
    if inventory.classify_path(path) == "sensitive":
        return None
    raw = inventory.read_file(root, path)
    return None if raw is None else raw.decode("utf-8", "replace").lstrip("\ufeff")


# ---- ast-grep -----------------------------------------------------------------------------------------------------

EMPTY_CONFIG = "ruleDirs: []\n"


def byte_line(data: bytes, offset: int) -> int:
    return data.count(b"\n", 0, offset) + 1


def ast_grep_edit(data: Optional[bytes], match: dict) -> List[int]:
    offsets = match["replacementOffsets"]
    replacement = match.get("replacement") or ""
    start, end = offsets["start"], offsets["end"]
    if data is None:
        line = match["range"]["start"]["line"] + 1
        return [line, max(line, match["range"]["end"]["line"] + 1), added_lines(replacement)]
    first = byte_line(data, start)
    return [first, byte_line(data, end - 1) if end > start else first, added_lines(replacement)]


def ast_grep_diagnostics(exe: str, root: str, check: dict, scope: Optional[str], timeout: int,
                         marked_safe: bool) -> List[Diagnostic]:
    """Matches of the check's rule file. A rewrite counts as safe only when the catalog marks it so.

    The tool is given a config of the skill's own, since ast-grep otherwise reads sgconfig.yml from the repository,
    and that file may name a library for ast-grep to load.
    """
    text, declared = detect.rule_text_and_language(check["rule_file"])
    languages = detect.ast_grep_languages(check["scope"], declared)
    runs = [(None, ["--rule", check["rule_file"]])] if not languages else [
        (language, ["--rule", check["rule_file"]] if language == declared else
         ["--inline-rules", detect.RULE_LANGUAGE.sub(f"language: {language}", text, count=1)])
        for language in languages]
    found: List[Diagnostic] = []
    with tempfile.TemporaryDirectory() as folder:
        config = Path(folder) / "sgconfig.yml"
        config.write_text(EMPTY_CONFIG, encoding="utf-8")
        for language, rule_args in runs:
            argv = [exe, "scan", "--config", str(config), *rule_args, "--json=compact", scope or "."]
            try:
                matches = detect.run_json(argv, root, timeout, (0, 1))
            except detect.ToolFailure as error:
                if (language and language != declared and error.code == detect.AST_GREP_RULE_ERROR
                        and not detect.paths_reach_language(check["scope"], language)):
                    continue
                raise detect.ToolFailure(f"{error} (rule run as {language})" if language else str(error), error.code) from None
            for match in matches:
                path = detect.relative_path(root, match["file"])
                line = match["range"]["start"]["line"] + 1
                if match.get("replacement") is None or not isinstance(match.get("replacementOffsets"), dict):
                    found.append({"file": path, "line": line, "rule": match.get("ruleId", ""), "safe": False,
                                  "why": "the rule has no rewrite, so there is no fix", "edits": []})
                    continue
                raw = None if inventory.classify_path(path) == "sensitive" else inventory.read_file(root, path)
                edit = ast_grep_edit(raw, match)
                safe = marked_safe
                found.append({"file": path, "line": line, "rule": match.get("ruleId", ""), "safe": safe,
                              "why": ("the catalog marks this rewrite safe" if safe
                                      else "the catalog does not mark this rewrite safe, so it is treated as unsafe"),
                              "edits": [edit]})
    return found


# ---- project-written script checks -----------------------------------------------------------------------------------

def script_diagnostics(exe: str, root: str, check: dict, scope: Optional[str], timeout: int) -> List[Diagnostic]:
    found = detect.script_run(exe, root, [check], scope, timeout)
    return [{"file": path, "line": line, "rule": check["id"], "safe": False,
             "why": "a project-written check has no fix", "edits": []} for path, line, _ in found[check["id"]]]


def valid_edits(edits: object) -> bool:
    """Whether every edit is [first, last, added] whole numbers with 1 <= first <= last and added >= 0.

    A tool's report is not trusted for the sizes a cap is counted in: a span that runs backwards counts as negative lines
    and would make room under a cap for more than the cap allows.
    """
    return isinstance(edits, list) and all(
        isinstance(edit, (list, tuple)) and len(edit) == 3 and all(type(number) is int for number in edit)
        and 1 <= edit[0] <= edit[1] and edit[2] >= 0 for edit in edits)


def changed_lines(edits: List[List[int]]) -> int:
    """Lines a reviewer would see changed: each original line touched, plus each line added (0 for edits that are not valid)."""
    if not valid_edits(edits):
        return 0
    return sum(last - first + 1 + added for first, last, added in edits)


def locate(tool: str, root: str, tracked: List[str], allow_repo_code: bool) -> Tuple[Optional[str], str, str]:
    """(executable, version, note); the executable is None when the tool must not or cannot run.

    eslint is looked up on the PATH only and runs only when the caller allows it to load the repository's config, since
    the config is code of the repository and its own node_modules copy of eslint is too.
    """
    if tool == "script":
        return sys.executable, "", ""
    if tool == "eslint":
        if not detect.has_eslint_config(root, tracked):
            return None, "", "the repository has no eslint config at its root"
        if not allow_repo_code:
            return None, "", ("eslint would load the repository's own config, which is repository code; "
                              "rerun with --allow-repo-code once the user has agreed")
        names = ["eslint"]
    elif tool == "ast-grep":
        names = ["ast-grep", "sg"]
    else:
        names = [tool]
    inside = False
    for name in names:
        found = shutil.which(name)
        exe = os.path.realpath(found) if found else None
        if exe and any(detect.at_or_below(Path(exe), Path(base)) for base in (root, detect.repository_top(root))):
            inside = True  # a PATH entry that points into the repository is the repository's program, not a tool
            continue
        version = detect.tool_version(exe) if exe else ""
        if exe and (tool != "ast-grep" or "ast-grep" in version):
            return exe, version, ""
    where = "on the PATH" if tool == "eslint" else "installed"
    return None, "", f"{tool} is not {where}; this script never installs tools" + (
        " and never runs the repository's own copy" if tool == "eslint" else "") + (
        f" ({tool} was found only inside the repository, and a program of the repository is not run)" if inside else "")


def read_marks(paths: List[str]) -> Dict[str, str]:
    """`detection.fix` of each catalog entry that has one, keyed by id; only `safe` is a valid value."""
    marks: Dict[str, str] = {}
    for path in paths:
        try:
            items = detect.miniyaml.loads(Path(path).read_text(encoding="utf-8"))
        except (OSError, detect.miniyaml.YamlError) as error:
            raise SystemExit(f"{path}: {error}")
        if isinstance(items, dict) and isinstance(items.get("entries"), list):
            items = items["entries"]
        for item in items if isinstance(items, list) else []:
            detection = item.get("detection") if isinstance(item, dict) else None
            if isinstance(detection, dict) and "fix" in detection:
                if detection["fix"] != "safe":
                    raise SystemExit(f"{path}: detection.fix of {item.get('id')} must be safe, the only mark there is")
                marks[str(item.get("id"))] = "safe"
    return marks


def diagnostics_for(tool: str, exe: str, root: str, check: dict, scope: Optional[str], timeout: int,
                    marked_safe: bool, targets: Optional[List[str]] = None) -> List[Diagnostic]:
    """The tool's diagnostics. A report of a shape this script does not know is a tool failure, never a crash.

    `targets`, for ruff and eslint, limits the run to those files (written from `root`) instead of the scope.
    """
    try:
        if tool == "ruff":
            return leave_files_with_insertions(ruff_diagnostics(exe, root, check, scope, timeout, targets))
        if tool == "eslint":
            return leave_files_with_insertions(eslint_diagnostics(exe, root, check, scope, timeout, marked_safe, targets))
        if tool == "ast-grep":
            return ast_grep_diagnostics(exe, root, check, scope, timeout, marked_safe)
        return script_diagnostics(exe, root, check, scope, timeout)
    except (KeyError, TypeError, ValueError, AttributeError, IndexError):
        raise detect.ToolFailure(f"{tool} printed a report in a shape this script does not know") from None
