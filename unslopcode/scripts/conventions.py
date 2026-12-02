"""Find the practices a repository follows and print the facts for a repo-convention card.

    conventions.py [ROOT] [--scope PATH] [--practices FILE ...] [--detect FILE] [--ledger FILE]
                   [--only ID] [--emit-rule ID] [--max-commits N] [--max-bytes N]
                   [--max-files N] [--timeout SECONDS] [--today DATE]

Prints one JSON object. Read-only, standard library only, no network. For each practice in
assets/conventions.yaml (and any file given with --practices) it counts the sites that do the
thing one way and the sites that do it another way, in the working tree; names a few sample
sites as path:line; counts the distinct authors who added lines in that way within the newest
commits, and the share of sites added in that way in the newer half of those commits against
the older half; and lists the hits of related checks from a detect.py result given with
--detect. It never calls a practice good: a practice is `consistent`, `split`, or has too few
sites or files, and a consistent practice is proposed only when the history read holds at least
MIN_WINDOW_COMMITS commits, MIN_AUTHORS authors each added MIN_AUTHOR_SITES or more sites in that
way, at least MIN_PRACTICE_COMMITS commits by those authors added a site in that way, and the share
is not falling. A practice that fails any of these, or has no history, is
reported with its reason and is not proposed. These thresholds, and the grade RC of a rule that rests on a
repository's practice, are in _grades.py. Each practice carries a `corroboration`: `strong` (the proposal
holds and the trend is known), `thin` (it holds and the trend is not measurable) or `none` (it is not
proposed); only `strong` has `supports` true.

What the numbers are. A site is a file name or one line matched by a regular expression, not
parsed code, so a line in a comment or a string counts. History counts lines added or changed
in the commits scanned, not lines that survive. Authors are counted by commit email as the
repository's .mailmap maps it, so one person with two emails counts twice. The scan is bounded: --max-files
files are read (above that, an even sample of them), --max-commits commits without merges,
--max-bytes of patch text, and each cap that applies is reported. Without git, with no
commits, or in a partial clone (whose older patches would have to be fetched) the tree facts
are printed and author spread and trend are said to be unknown. Files git does not track are not
counted; their number is printed. In a shallow clone the boundary commits are left out, since they
look like they added everything. Files that cannot be read (a symlink, a file over 2 MiB, a binary
file, a permission error, a missing file) are counted by reason, never skipped silently. Files in
the inventory classes sensitive, vendored, generated and fixture are never opened, and their patches
are not read from git either; neither are patches of files in languages no practice reads. The
history is attributed only to files that are in the tree today and that the tree scan counted: for a
practice over lines, a file whose text it opened (a file it could not read, left out of the sample, or
found generated earns its author no credit); for a practice over names, a file whose path it counted. git is started
through _safegit: no program named in the repository's config runs, nothing is fetched or written.

--emit-rule ID prints a rule file for a proposed practice, for `ledger.py set --rule`.
"""
from __future__ import annotations

import argparse
import datetime
import json
import math
import os
import re
import stat
import sys
from collections import Counter, defaultdict
from pathlib import Path
from typing import Dict, List, NamedTuple, Optional, Set, Tuple

import _githistory
import _grades
import _practices
import _safegit
import inventory
import ledger
import miniyaml
from _grades import MIN_AUTHOR_SITES, REPO_CONVENTION_GRADE, REPO_CONVENTION_LABEL, TREND_MIN, TREND_STEP_PERCENT
from _practices import Practice

MAX_COMMITS = 1000
COMMIT_CAP_LIMIT = 2_000_000_000  # `git log -n` takes a C int, and the history read adds one and the shallow boundary to the cap
DATE_FORM = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}")
MAX_BYTES = 64 * 1024 * 1024
MAX_FILES = 20000
WALK_LIMIT = 500000
TIMEOUT = 120
MAX_LINE = _githistory.MAX_LINE
SAMPLES = 3
STORED_SITES = 2000
SHOWN_VARIANTS = 6
EXAMPLES = 5
MAX_DAY_STAMP = 253402300799  # 9999-12-31T23:59:59Z
DISCLAIMER = "This records how consistent the practice is here, not that it is good."
MEANING = ("consistent means most sites in this repository do it one way; it says nothing about "
           "whether that way is good, and a repository can be consistently wrong")
PRUNE = inventory.VENDORED_DIRS | inventory.GENERATED_DIRS | inventory.SENSITIVE_DIRS | {".git"}
HISTORY_PRUNE = PRUNE | inventory.FIXTURE_DIRS  # directories whose patches are never asked of git


class Tally:
    """Sites of one practice, by variant."""

    def __init__(self) -> None:
        self.sites: Counter = Counter()
        self.files: Dict[str, Set[int]] = defaultdict(set)
        self.samples: Dict[str, List[Tuple[str, int]]] = defaultdict(list)
        self.ignored = 0

    def add(self, variant: str, index: int, path: str, line: int) -> None:
        self.sites[variant] += 1
        self.files[variant].add(index)
        if len(self.samples[variant]) < STORED_SITES:
            self.samples[variant].append((path, line))


class Scan:
    """What happened to the files the scan wanted to read."""

    def __init__(self) -> None:
        self.reasons: Counter = Counter()
        self.examples: Dict[str, List[str]] = defaultdict(list)
        self.read = 0
        self.long_lines = 0
        self.eligible = 0
        self.sampled = False
        self.paths = 0
        self.walk_truncated = False
        self.dirs_unreadable = 0
        self.untracked: Optional[int] = None
        self.generated: Set[str] = set()
        self.read_paths: Set[str] = set()

    def skip(self, reason: str, path: str) -> None:
        if reason == "generated_by_header":
            self.generated.add(path)
        self.reasons[reason] += 1
        if len(self.examples[reason]) < EXAMPLES:
            self.examples[reason].append(path)


# ----------------------------------------------------------------------------- the file tree

def walk_paths(root: str, scope: Optional[str], scan: Scan) -> List[str]:
    """Every file under `root` for a directory that is not a git work tree; never follows a symlink."""
    start = os.path.join(root, scope) if scope else root
    found: List[str] = []

    def unreadable(_error: OSError) -> None:
        scan.dirs_unreadable += 1

    for current, names, files in os.walk(start, followlinks=False, onerror=unreadable):
        names[:] = sorted(name for name in names if name.lower() not in PRUNE)
        for name in sorted(files) + [n for n in names if os.path.islink(os.path.join(current, n))]:
            found.append(os.path.relpath(os.path.join(current, name), root).replace(os.sep, "/"))
            if len(found) >= WALK_LIMIT:
                scan.walk_truncated = True
                return sorted(set(found))
        names[:] = [n for n in names if not os.path.islink(os.path.join(current, n))]
    return sorted(set(found))


def normalize_scope(root: str, scope: Optional[str]) -> Tuple[Optional[str], bool]:
    """The scope as a path relative to the repository root with no `.`, `..` or trailing slash, and whether it is a
    directory; (None, True) for the whole root. One spelling, for the tree filter and for the history pathspec."""
    if not scope:
        return None, True
    base = os.path.realpath(root)
    target = os.path.realpath(os.path.join(base, scope))
    relative = os.path.relpath(target, base).replace(os.sep, "/")
    return (None, True) if relative == "." else (relative, os.path.isdir(target))


def tracked_case(files: List[str], scope: Optional[str]) -> Optional[str]:
    """`scope` spelled as git lists it. On a case-insensitive filesystem `app` opens the directory git lists as `App`;
    the tree filter and the history pathspec must both use the listed spelling, or one of them finds nothing."""
    if not scope:
        return scope
    names = set(files)
    names.update(path[:i] for path in files for i, char in enumerate(path) if char == "/")
    if scope in names:
        return scope
    matches = {name for name in names if name.lower() == scope.lower()}
    return matches.pop() if len(matches) == 1 else scope


def list_paths(root: str, scope: Optional[str], have_git: bool, scan: Scan) -> Tuple[List[str], str, Optional[str], List[str]]:
    """(paths in scope, mode, scope as the listing spells it, every tracked path)."""
    if have_git:
        try:
            files = inventory.list_files(root)
        except SystemExit:
            files = None
        if files is not None:
            scope = tracked_case(files, scope)
            return [p for p in files if not scope or p == scope or p.startswith(scope + "/")], "git", scope, files
    return walk_paths(root, scope, scan), "walk", scope, []


def path_classes(root: str, paths: List[str], mode: str, tracked: List[str]) -> Dict[str, str]:
    """The inventory class of each path; a path with no special class is source. `tracked` is every tracked path,
    so a .gitattributes outside the scope still marks files inside it."""
    if mode == "git":
        found = inventory.path_classes(root, paths, tracked)
    else:
        found = {path: inventory.classify_path(path) for path in paths}
    return {path: found[path] or "source" for path in paths}


def read_text(root: str, path: str, scan: Scan) -> Optional[str]:
    """The file's text, or None after counting why it was not read."""
    full = os.path.join(root, path)
    try:
        info = os.lstat(full)
    except OSError:
        scan.skip("missing_or_unreadable", path)
        return None
    if stat.S_ISLNK(info.st_mode):
        scan.skip("symlink", path)
    elif not stat.S_ISREG(info.st_mode):
        scan.skip("not_a_regular_file", path)
    elif info.st_size > inventory.MAX_BYTES:
        scan.skip("over_2_mib", path)
    else:
        data = inventory.read_file(root, path)
        if data is None:
            scan.skip("missing_or_unreadable", path)
        elif b"\0" in data[:8192]:
            scan.skip("binary", path)
        elif inventory.GENERATED_HEADER.search(data[:inventory.HEADER_BYTES]):
            scan.skip("generated_by_header", path)
        else:
            return data.decode("utf-8", "replace")
    return None


def scan_tree(root: str, practices: List[Practice], paths: List[str], classes: Dict[str, str],
              max_files: int, scan: Scan) -> Dict[str, Tally]:
    tallies = {practice.id: Tally() for practice in practices}
    by_language: Dict[Optional[str], List[Practice]] = defaultdict(list)
    for practice in practices:
        for language in practice.languages:
            by_language[language].append(practice)
    wanted: List[Tuple[int, str, List[Practice]]] = []
    scan.paths = len(paths)
    for index, path in enumerate(paths):
        path_class = classes[path]
        if path_class not in ("source", "test"):
            continue
        language = _practices.extension_language(path)
        applicable = [p for p in by_language.get(language, []) if _practices.reads_file(p, path, language, path_class)]
        lines = [p for p in applicable if p.over == "lines"]
        for practice in applicable:
            if practice.over == "paths":
                variant, ignored = _practices.classify(practice, _practices.subject_of(practice, path))
                tallies[practice.id].ignored += ignored
                if variant:
                    tallies[practice.id].add(variant, index, path, 1)
        if lines:
            wanted.append((index, path, lines))
    scan.eligible = len(wanted)
    if len(wanted) > max_files:
        scan.sampled = True
        wanted = [wanted[i * len(wanted) // max_files] for i in range(max_files)]
    for index, path, lines in wanted:
        text = read_text(root, path, scan)
        if text is None:
            continue
        scan.read += 1
        scan.read_paths.add(path)
        for number, raw in enumerate(text.split("\n"), start=1):
            if len(raw) > MAX_LINE:
                scan.long_lines += 1
                continue
            line = raw.rstrip("\r")
            for practice in lines:
                variant, ignored = _practices.classify(practice, line)
                tallies[practice.id].ignored += ignored
                if variant:
                    tallies[practice.id].add(variant, index, path, number)
    return tallies


# ----------------------------------------------------------------------------- the history

class Window:
    """The commits scanned, newest first, with what each one added by practice and variant."""

    def __init__(self) -> None:
        self.authors: List[str] = []
        self.counts: List[Dict[str, Counter]] = []
        self.stamps: List[int] = []
        self.stopped = _githistory.Stopped("", 0)


def history_specs(practices: List[Practice], scope: Optional[str], scope_is_dir: bool) -> List[str]:
    """The pathspecs `git log` reads: the languages the practices read, minus the classes that are never read."""
    languages = {language for practice in practices for language in practice.languages}
    extensions = {ext for ext, language in inventory.LANGUAGES.items() if language in languages}
    names = [".env*", *inventory.GENERATED_NAME_GLOBS, *(f"*.generated{ext}" for ext in sorted(extensions))]
    return _githistory.pathspecs(scope, scope_is_dir, extensions, sorted(HISTORY_PRUNE - {".git"}), names)


def scan_history(root: str, specs: List[str], practices: List[Practice], probe: _githistory.Probe,
                 counted: Dict[str, str], read: Set[str], max_commits: int, max_bytes: int, timeout: float) -> Window:
    """`counted` maps each path the tree scan counts by name to its class, and `read` is the set of files whose text
    it opened; history of any other path is not attributed, so no author is credited for a file the tree did not see."""
    window = Window()
    by_language: Dict[Optional[str], List[Practice]] = defaultdict(list)
    for practice in practices:
        for language in practice.languages:
            by_language[language].append(practice)
    cache: Dict[str, Tuple[List[Practice], List[Practice]]] = {}

    def applicable(path: str) -> Tuple[List[Practice], List[Practice]]:
        if path not in cache:
            path_class = counted.get(path)
            language = _practices.extension_language(path)
            found = [p for p in by_language.get(language, []) if path_class and _practices.reads_file(p, path, language, path_class)]
            cache[path] = ([p for p in found if p.over == "paths"],
                           [p for p in found if p.over == "lines" and path in read])
        return cache[path]

    done: List[_githistory.Stopped] = []
    for event in _githistory.events(root, specs, max_commits, max_bytes, timeout, probe.boundary, done):
        if event[0] == "commit":
            window.authors.append(event[2])
            window.stamps.append(event[3])
            window.counts.append(defaultdict(Counter))
        elif event[0] == "path":
            for practice in applicable(event[1])[0]:
                variant, _ = _practices.classify(practice, _practices.subject_of(practice, event[1]))
                if variant:
                    window.counts[-1][practice.id][variant] += 1
        else:
            for practice in applicable(event[1])[1]:
                variant, _ = _practices.classify(practice, event[2])
                if variant:
                    window.counts[-1][practice.id][variant] += 1
    window.stopped = done[-1] if done else _githistory.Stopped("", 0)
    if window.stopped.reason in ("bytes", "time", "git") and window.authors:
        window.authors.pop()
        window.stamps.pop()
        window.counts.pop()
    return window


def trend_of(window: Window, practice_id: str, follow: str) -> dict:
    """Follower share among the sites added in the newer half of the commits against the older half."""
    size = len(window.counts)
    half = size // 2
    if half == 0:
        return {"direction": "unknown", "why": "fewer than 2 commits were scanned"}

    def part(commits: List[Dict[str, Counter]]) -> dict:
        total = sum(sum(c[practice_id].values()) for c in commits)
        follow_count = sum(c[practice_id][follow] for c in commits)
        return {"commits": len(commits), "sites": total, "followers": follow_count,
                "percent": round(100 * follow_count / total) if total else None}

    newer, older = part(window.counts[:half]), part(window.counts[size - half:])
    result = {"older": older, "newer": newer, "direction": "unknown"}
    if min(newer["sites"], older["sites"]) < TREND_MIN:
        result["why"] = f"fewer than {TREND_MIN} sites were added in one half of the commits scanned"
        return result
    # newer share minus older share, as an exact comparison with TREND_STEP_PERCENT
    gap = (newer["followers"] * older["sites"] - older["followers"] * newer["sites"]) * 100
    step = TREND_STEP_PERCENT * older["sites"] * newer["sites"]
    result["direction"] = "rising" if gap >= step else "falling" if -gap >= step else "steady"
    return result


def author_counts(window: Window, practice_id: str, follow: str) -> dict:
    """Distinct authors who added a following site (`following`), a breaking one, and `substantial`: those who
    added at least MIN_AUTHOR_SITES following sites across the window. `practice_commits` is the number of commits
    that added a following site and were authored by a substantial author: the commits that carry the practice."""
    followed: Counter = Counter()
    breaking = set()
    for author, counts in zip(window.authors, window.counts):
        for variant, number in counts[practice_id].items():
            if variant == follow:
                followed[author] += number
            elif number:
                breaking.add(author)
    followed = Counter({author: number for author, number in followed.items() if number})
    substantial = {author for author, number in followed.items() if number >= MIN_AUTHOR_SITES}
    carrying = sum(1 for author, counts in zip(window.authors, window.counts)
                   if author in substantial and counts[practice_id][follow])
    return {"following": len(followed), "breaking": len(breaking), "in_window": len(set(window.authors)),
            "substantial": len(substantial), "practice_commits": carrying}


# ----------------------------------------------------------------------------- the verdict

def spread_samples(sites: List[Tuple[str, int]]) -> List[dict]:
    """Up to SAMPLES sites, one per file first, in path order."""
    picked: List[Tuple[str, int]] = []
    seen: Set[str] = set()
    for path, line in sites:
        if path not in seen:
            seen.add(path)
            picked.append((path, line))
        if len(picked) == SAMPLES:
            break
    for site in sites:
        if len(picked) == SAMPLES:
            break
        if site not in picked:
            picked.append(site)
    return [{"file": path, "line": line} for path, line in sorted(picked)]


def tool_hits(practice: Practice, detect: Optional[dict]) -> Optional[list]:
    if not practice.related_checks:
        return []
    if detect is None:
        return None
    ran = {check["id"]: check for check in detect.get("checks", []) if isinstance(check, dict) and "id" in check}
    skipped = {item["id"]: item for item in detect.get("skipped", []) if isinstance(item, dict) and "id" in item}
    # a check a reason of an inconclusive detect run names ran without reading everything, so its count is not a clean zero
    unsure = {check_id for reason in detect.get("reasons", []) if isinstance(reason, dict)
              for check_id in reason.get("checks", []) if isinstance(check_id, str)}
    hits = []
    for check_id in practice.related_checks:
        if check_id in ran:
            hits.append({"check": check_id, "tool": ran[check_id].get("tool"), "hits": ran[check_id].get("hits"),
                         **({"inconclusive": True} if check_id in unsure else {})})
        elif check_id in skipped:
            hits.append({"check": check_id, "skipped": skipped[check_id].get("reason", "")})
        else:
            hits.append({"check": check_id, "not_run": True})
    return hits


def verdict_of(practice: Practice, tally: Tally) -> Tuple[str, Optional[str], str]:
    """(verdict, followed variant, reason). The followed variant is the one with most sites."""
    total = sum(tally.sites.values())
    if total == 0:
        return "no-sites", None, "no site of this practice was found"
    follow = sorted(tally.sites, key=lambda name: (-tally.sites[name], name))[0]
    files = set().union(*tally.files.values())
    if total < practice.min_sites:
        return "too-few-sites", follow, f"only {total} sites; at least {practice.min_sites} are needed to call it a practice"
    if len(files) < practice.min_files:
        return "too-few-files", follow, f"the sites are in only {len(files)} file(s); at least {practice.min_files} are needed"
    if tally.sites[follow] * 100 < practice.min_share * total:
        return "split", follow, f"no one way reaches {practice.min_share}% of the sites"
    in_files = len(tally.files[follow])
    if in_files < practice.min_files:
        return "too-few-files", follow, (f"the way most sites do it is in only {in_files} file(s); "
                                         f"at least {practice.min_files} are needed")
    if in_files * 100 < practice.min_share * len(files):
        return "split", follow, (f"the way most sites do it is in only {in_files} of {len(files)} files that show the "
                                 f"practice; at least {practice.min_share}% of them are needed")
    return "consistent", follow, ""


def variant_rows(practice: Practice, tally: Tally, total: int) -> Tuple[List[dict], Optional[dict]]:
    names = sorted(tally.sites, key=lambda name: (-tally.sites[name], name))
    if practice.by == "variants":
        names += [v.name for v in practice.variants if v.name not in tally.sites]
    rows = [{"name": name, "sites": tally.sites[name], "files": len(tally.files[name]),
             "percent": round(100 * tally.sites[name] / total) if total else 0} for name in names[:SHOWN_VARIANTS]]
    rest = names[SHOWN_VARIANTS:]
    more = {"variants": len(rest), "sites": sum(tally.sites[n] for n in rest)} if rest else None
    return rows, more


def judge(practice: Practice, tally: Tally, window: Optional[Window], history_note: str, detect: Optional[dict],
          decided: Dict[str, str], untracked: Optional[int] = None) -> dict:
    verdict, follow, reason = verdict_of(practice, tally)
    total = sum(tally.sites.values())
    result: dict = {"id": practice.id, "title": practice.title, "verdict": verdict, "proposed": False,
                    "reason": reason, "ignored": tally.ignored}
    if follow is None:
        if untracked:
            result["reason"] += f"; {untracked} untracked file(s) were not counted"
        return result
    rows, more = variant_rows(practice, tally, total)
    broken = [site for name, sites in sorted(tally.samples.items()) if name != follow for site in sites]
    follow_sites = tally.sites[follow]
    break_sites = total - follow_sites
    result.update({
        "practice": follow, "phrase": _practices.phrase_of(practice, follow),
        "sites": {"total": total, "follow": follow_sites, "break": break_sites,
                  "files_follow": len(tally.files[follow]),
                  "files_break": len(set().union(*(f for n, f in tally.files.items() if n != follow)))},
        "share_percent": round(100 * follow_sites / total),
        "variants": rows, "more_variants": more,
        "samples": {"follow": spread_samples(tally.samples[follow]), "break": spread_samples(sorted(broken))},
        "tool_hits": tool_hits(practice, detect),
    })
    if window is None:
        result.update(authors=None, trend=None)
    else:
        result["authors"] = author_counts(window, practice.id, follow)
        result["trend"] = trend_of(window, practice.id, follow)
    authors, trend = result["authors"], result["trend"]
    if practice.id in decided:
        result["reason"] = f"already in the ledger as {decided[practice.id]}"
        return result
    commits = len(window.counts) if window else 0
    found = _grades.corroborate(verdict, reason, history_note, commits, authors, trend)
    result["corroboration"] = {"level": found.level, "because": found.because, "supports": _grades.supports(found.level),
                               "line": _grades.card_line(found.level, found.because)}
    result["proposed"] = found.level != "none"
    if found.reason:
        result["reason"] = found.reason
    return result


# ----------------------------------------------------------------------------- the rule file

def limits_of(scan: Scan, window: Optional[Window], probe: _githistory.Probe, max_commits: int) -> List[str]:
    """What the numbers rest on beyond the tree and the window: every cap or gap that applies, as plain sentences."""
    found = []
    if scan.sampled:
        found.append(f"only an even sample of {scan.read} of {scan.eligible} files was read")
    if window is not None:
        if window.stopped.reason == "commits":
            found.append(f"the history was capped at {max_commits} commits and is longer")
        elif window.stopped.reason in ("bytes", "time"):
            found.append(f"the history read stopped at the {window.stopped.reason} cap")
        if probe.shallow:
            found.append("a shallow clone: the history ends at its boundary")
    if scan.untracked:
        found.append(f"{scan.untracked} untracked file(s) were not counted")
    return found


def shorten(path: str, keep: int = 100) -> str:
    return path if len(path) <= keep else path[:keep - 1] + "…"


def rule_draft(result: dict, practice: Practice, window: Optional[Window], today: str, scope: Optional[str] = None,
               scope_is_dir: bool = True, limits: Optional[List[str]] = None) -> dict:
    sites = result["sites"]
    commits = len(window.counts) if window else 0
    where = "in this repository" if not scope else f"under {shorten(scope)}"
    if scope and re.search(r"[*?\[]", scope):  # a rule path has no escape: the name is written as it is, and a wildcard in it matches more
        limits = ["the scope path holds a wildcard character, which a rule path reads as a pattern, so it may match other directories",
                  *(limits or [])]
    # the sentence that says what the counts do not show comes first: a cut at the length limit must never remove it
    text = (DISCLAIMER + " "
            f"{sites['follow']} of {sites['total']} sites {where} do this ({result['share_percent']}%), in "
            f"{sites['files_follow']} files, added by {result['authors']['substantial']} authors (of "
            f"{result['authors']['following']} who added any) in {result['authors']['practice_commits']} of the last {commits} commits."
            + (f" Limits: {'; '.join(limits)}." if limits else ""))
    paths = ["**"] if not scope else [f"{scope}/**" if scope_is_dir else scope]
    return {
        "id": practice.id, "version": 1, "title": practice.title[:80], "status": "proposed", "tier": "instructed",
        "severity": "low", "scope": {"paths": paths, "languages": list(practice.languages)},
        "instruction": practice.instruction.replace("{variant}", result["phrase"])[:200],
        "rationale": text[:600],
        "sources": [{"kind": "repo-convention", "ref": f"{sites['follow']} of {sites['total']} sites {where}"[:200],
                     "note": f"{REPO_CONVENTION_LABEL}: its consistency here, not evidence that the practice is good."}],
        "evidence_grade": REPO_CONVENTION_GRADE, "corroboration": result["corroboration"]["level"],
        "last_verified": today, "origin": "repo",
        "detection": {"method": "script", "ref": f"conventions.py {practice.id}",
                      "baseline": sites["break"], "last_count": sites["break"]},
    }


def load_detect(path: str) -> dict:
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError) as error:
        raise _practices.DataError(f"--detect {path}: cannot be read as a detect.py result ({error.__class__.__name__})") from None
    if not isinstance(data, dict) or not isinstance(data.get("checks"), list):
        raise _practices.DataError(f"--detect {path}: not a detect.py result (no checks list)")
    return data


def decided_ids(path: Optional[str], today: str) -> Dict[str, str]:
    """Ids the ledger already holds, by status; a deferred rule whose revisit date has passed is not held."""
    if not path:
        return {}
    data = ledger.load_valid(Path(path))
    held = {}
    for rule in data["rules"]:
        revisit = rule.get("decision", {}).get("revisit_after")
        if rule["status"] == "deferred" and revisit and revisit <= today:
            continue
        held[rule["id"]] = rule["status"]
    return held


def history_summary(probe: _githistory.Probe, window: Optional[Window], caps: dict) -> dict:
    result: dict = {"available": window is not None, "shallow": probe.shallow, "note": probe.note, **caps}
    if window is not None:
        stamps = [s for s in window.stamps if 0 < s <= MAX_DAY_STAMP]  # a date git can hold but no calendar can show is left out
        day = lambda s: datetime.datetime.fromtimestamp(s, datetime.timezone.utc).strftime("%Y-%m-%d")  # noqa: E731
        result.update({
            "commits_scanned": len(window.counts), "authors_in_window": len(set(window.authors)),
            "newest": day(max(stamps)) if stamps else None, "earliest": day(min(stamps)) if stamps else None,
            "bytes_scanned": window.stopped.bytes_read,
            "stopped_by": window.stopped.reason or None,
            "more_commits_exist": window.stopped.reason == "commits",
        })
        if probe.shallow:
            result["note"] = ("shallow clone: history ends at the boundary commits, whose patches are ignored; "
                              "author spread and trend cover only the commits present")
    return result


class Outcome(NamedTuple):
    output: dict
    practices: Dict[str, Practice]
    results: Dict[str, dict]
    window: Optional[Window]
    today: str
    scope: Optional[str]
    scope_is_dir: bool
    limits: List[str]


def run(args) -> Outcome:
    root = os.path.abspath(args.root)
    today = args.today or datetime.date.today().isoformat()
    practices = _practices.load([_practices.DEFAULT_DATA] + [Path(p) for p in args.practices])
    if args.only:
        practices = [p for p in practices if p.id == args.only]
        if not practices:
            raise _practices.DataError(f"--only {args.only}: no practice has this id")
    scan = Scan()
    scope, scope_is_dir = normalize_scope(root, args.scope)
    probe = _githistory.probe(root)
    if not probe.available:
        ran = _safegit.run(root, "--version")
        if ran.code == -1:  # git itself did not run: say that, not that it could not read the repository
            probe = probe._replace(note=ran.err)
    paths, mode, scope, tracked = list_paths(root, scope, probe.available and probe.commits, scan)
    if mode == "git":
        scan.untracked = _githistory.untracked_count(root, scope)
    classes = path_classes(root, paths, mode, tracked)
    modules = _practices.local_modules([p for p in paths if classes[p] in ("source", "test")])
    practices = [_practices.bind_local(p, modules) for p in practices]
    tallies = scan_tree(root, practices, paths, classes, args.max_files, scan)
    window = None
    if mode == "git" and probe.commits and not probe.partial:
        counted = {p: classes[p] for p in paths if classes[p] in ("source", "test") and p not in scan.generated}
        specs = history_specs(practices, scope, scope_is_dir)
        window = scan_history(root, specs, practices, probe, counted, scan.read_paths, args.max_commits, args.max_bytes, args.timeout)
        if window.stopped.reason == "git":
            window, probe = None, probe._replace(note="git log failed")
    note = probe.note or ("no git history here" if mode == "walk" else "")
    detect = load_detect(args.detect) if args.detect else None
    decided = decided_ids(args.ledger, today)
    judged = [judge(p, tallies[p.id], window, note, detect, decided, scan.untracked) for p in practices]
    judged.sort(key=lambda r: (not r["proposed"], -r.get("sites", {}).get("total", 0), r["id"]))
    caps = {"commit_cap": args.max_commits, "byte_cap": args.max_bytes, "timeout_seconds": args.timeout}
    limits = limits_of(scan, window, probe, args.max_commits)
    output = {
        "root": root, "scope": args.scope, "meaning": MEANING, "mode": mode,
        "evidence_grade": {"grade": REPO_CONVENTION_GRADE, "label": REPO_CONVENTION_LABEL},
        "limits": limits,
        "scan": {
            "paths": scan.paths, "files_to_read": scan.eligible, "files_read": scan.read, "file_cap": args.max_files,
            "sampled": scan.sampled, "walk_truncated": scan.walk_truncated, "directories_unreadable": scan.dirs_unreadable,
            "untracked_not_counted": scan.untracked,
            "not_read": dict(sorted(scan.reasons.items())), "not_read_examples": dict(sorted(scan.examples.items())),
            "long_lines_skipped": scan.long_lines,
        },
        "history": history_summary(probe._replace(note=note), window, caps),
        "proposals": [r["id"] for r in judged if r["proposed"]],
        "practices": judged,
    }
    return Outcome(output, {p.id: p for p in practices}, {r["id"]: r for r in judged}, window, today, scope, scope_is_dir, limits)


def valid_date(text: str) -> bool:
    """Whether `text` is a calendar date written exactly YYYY-MM-DD (year 1 to 9999)."""
    if not DATE_FORM.fullmatch(text):
        return False
    try:
        datetime.date.fromisoformat(text)
    except ValueError:
        return False
    return True


def main(argv: List[str]) -> int:
    parser = argparse.ArgumentParser(description="Measure the practices a repository follows (read-only, no network).")
    parser.add_argument("root", nargs="?", default=".")
    parser.add_argument("--scope", help="measure only files under this path inside the repository")
    parser.add_argument("--practices", nargs="+", default=[], metavar="FILE", help="more practice definitions")
    parser.add_argument("--detect", metavar="FILE", help="a detect.py result, for the hits of related checks")
    parser.add_argument("--ledger", metavar="FILE", help="skip practices whose id the ledger already holds")
    parser.add_argument("--only", metavar="ID", help="measure this practice only")
    parser.add_argument("--emit-rule", metavar="ID", help="print a rule file for this proposed practice")
    parser.add_argument("--max-commits", type=int, default=MAX_COMMITS, help="newest commits to scan, merges excluded")
    parser.add_argument("--max-bytes", type=int, default=MAX_BYTES, help="patch text to read from git, in bytes")
    parser.add_argument("--max-files", type=int, default=MAX_FILES, help="files to read; above this an even sample is read")
    parser.add_argument("--timeout", type=float, default=TIMEOUT, help="seconds allowed for reading history")
    parser.add_argument("--today", help="today's date, YYYY-MM-DD (for tests)")
    args = parser.parse_args(argv)
    for name in ("max_commits", "max_bytes", "max_files"):
        if getattr(args, name) < 1:
            parser.error(f"--{name.replace('_', '-')} must be at least 1")
    if args.max_commits > COMMIT_CAP_LIMIT:
        parser.error(f"--max-commits must be at most {COMMIT_CAP_LIMIT}, the most commits git can count")
    if args.today is not None and not valid_date(args.today):
        parser.error(f"--today {args.today!r} is not a date: write it as YYYY-MM-DD")
    if not (math.isfinite(args.timeout) and args.timeout > 0):
        parser.error("--timeout must be a positive number of seconds")
    if not os.path.isdir(args.root):
        parser.error(f"{args.root} is not a directory")
    problem = inventory.scope_problem(args.root, args.scope) if args.scope else None
    if problem:
        parser.error(problem)
    try:
        sys.stdout.reconfigure(errors="backslashreplace")
        outcome = run(args)
        if args.emit_rule:
            result = outcome.results.get(args.emit_rule)
            if result is None or not result["proposed"]:
                why = "it is not a known practice" if result is None else result["reason"] or result["verdict"]
                print(f"conventions.py: {args.emit_rule} is not proposed: {why}", file=sys.stderr)
                return 1
            draft = rule_draft(result, outcome.practices[args.emit_rule], outcome.window, outcome.today, outcome.scope,
                               outcome.scope_is_dir, outcome.limits)
            sys.stdout.write(miniyaml.dumps(draft))
            return 0
        print(json.dumps(outcome.output, indent=2))
        return 0
    except (_practices.DataError, ledger.LedgerError) as error:
        for problem in error.problems:
            print(f"conventions.py: {problem}", file=sys.stderr)
        return 2
    except Exception as error:  # noqa: BLE001  a hostile repository must end in a message, not a traceback
        print(f"conventions.py: stopped by {error.__class__.__name__}: {error}", file=sys.stderr)
        return 3


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
