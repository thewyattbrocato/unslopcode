"""Export accepted rules from the ledger into a managed block of AGENTS.md.

    export.py [--repo DIR] [--file LEDGER] [--include-model-judged ID ...] [--user-packs DIR] [--date DATE]
              [--write [--with-claude-md]]

Without --write nothing is changed: the unified diff goes to stdout (empty when
the files are already current, which stderr then says) and notes go to stderr. --write applies the
AGENTS.md change; the CLAUDE.md import line is applied only with
--with-claude-md as well. Exit status is 1 when the export is refused.

Only accepted rules are exported. Enforced rules share one line that runs the
ledger's check command; each instructed rule is one line; advisory rules are
not exported, with one exception: an accepted model-judged rule (detection.method
llm-review) is exported as one line marked unchecked when its id is given with
--include-model-judged, and never otherwise. A pick that would pass
budget.instructed_max or about 2000 tokens (characters / 4) in the block is
refused, so the whole export is refused and no tool-checked rule is dropped to
make room. A pick is not remembered: give it again on each export to keep the
line. Text outside the block is never altered. An accepted enforced rule
whose detection.method is script is refused unless its detection.ref names a
file in the repository (the project's own copy of the check script) and the
check command has a command that runs that file with python (`python3 PATH ...`,
after any VAR=value words; commands are split at ; && || | and parentheses): the
project must be able to run the check without the skill.

A rule an org pack requires (see _packs.py and references/org-packs.md) is exported first, before the budget is
applied. It must be accepted in the ledger, or waived while a waiver stands (--date is the day waivers are judged by;
a waiver stands through its expiry day); a required rule that is neither is refused by name, and an accepted required
rule of tier advisory, which would never be exported, is refused too. A required model-judged rule is exported as its
one unchecked line without a pick. Required lines go in id order after the enforced line and before the other prose
lines. When the required rules alone pass budget.instructed_max, or the block limit of about 2000 tokens, the export
is refused and says by how much; no required rule is ever dropped to make room.

A file that holds more than one managed block is refused, so the export never leaves two blocks.

Redundancy notes. For each exported rule that a ruff rule backs, the export asks redundancy.py's screen (read-only; it
starts ruff, and git to list the tracked files) whether the repository's ruff configuration already selects it and
its own automation names a ruff check. A rule that is both gets one `note: redundancy: <id>: ...` line on stderr after the diff, and is exported
as before: nothing is blocked or dropped. A screen that cannot run prints one `note: redundancy screen did not run`
line and changes nothing.
"""
from __future__ import annotations

import argparse
import datetime
import difflib
import math
import os
import re
import shlex
import sys
from pathlib import Path
from typing import Dict, FrozenSet, List, NamedTuple, Optional, Sequence, Tuple

import _nodecheck
import _packs
import ledger
import redundancy
from _config import BLOCK_BEGIN, BLOCK_END, LEDGER_DIR

AGENTS = "AGENTS.md"
CLAUDE = "CLAUDE.md"
IMPORT_LINE = "@AGENTS.md"
IMPORT_PATTERN = re.compile(r"^@(\./)?AGENTS\.md[ \t]*$", re.MULTILINE)
LINE_WARNING = 200
UNCHECKED = "[unchecked: model-judged, no tool verifies it]"
BLOCK_MAX_TOKENS = 2000  # the same estimate the skill's own SKILL.md budget uses: characters / 4, rounded up
RULE_ID = re.compile(r"[a-z][a-z0-9]*(-[a-z][a-z0-9]*)+-[0-9]{3}")
HEADER = f"Generated from `{LEDGER_DIR}/rules.yaml`. Edit the ledger and export again; edits inside this block are overwritten."
BACKTICKED = re.compile(r"`([^`\n]+)`")
PATH_CHARS = re.compile(r"[\w./@+-]+")
FILE_SUFFIX = re.compile(r"[\w-]\.[A-Za-z][A-Za-z0-9]{0,4}$")
PYTHON = re.compile(r"python(3(\.\d+)?)?")
ASSIGNMENT = re.compile(r"[A-Za-z_]\w*=\S*")
LONG_OPTION_WITH_VALUE = "--check-hash-based-pycs"  # the only long option that runs a file: it takes the next word


class ExportError(Exception):
    def __init__(self, problems):
        self.problems = [problems] if isinstance(problems, str) else list(problems)
        super().__init__("\n".join(self.problems))


class Change(NamedTuple):
    name: str
    old: Optional[str]
    new: str

    @property
    def changed(self) -> bool:
        return self.old != self.new


def exported_rules(data: dict) -> List[dict]:
    """The accepted rules the block lists without a pick. A model-judged rule is never one of them, whatever its tier
    says: the ledger already refuses that tier (ledger.cross_checks), and this holds the line if that check is missed."""
    return sorted(
        (rule for rule in data["rules"] if rule["status"] == "accepted" and rule["detection"]["method"] != "llm-review"),
        key=lambda rule: rule["id"],
    )


def named_paths(instruction: str) -> List[str]:
    """Backticked tokens that read as a file or directory path (no spaces, globs or URLs)."""
    tokens = BACKTICKED.findall(instruction)
    return [t for t in tokens if PATH_CHARS.fullmatch(t) and ("/" in t or FILE_SUFFIX.search(t))]


def exists_in_repo(root: Path, token: str) -> bool:
    relative = Path(token)
    return not relative.is_absolute() and ".." not in relative.parts and (root / relative).exists()


def script_argument(options: List[str]) -> Optional[str]:
    """The file the interpreter would run, read the way it reads its command line: options first, then
    the script. None when the line runs no file: -c and -m take code or a module name, -h, -V and the
    long options print or are refused, and an option that takes a value (-W, -X) swallows the next word."""
    index = 0
    while index < len(options):
        word = options[index]
        index += 1
        if word == "--":
            break
        if word == "-":
            return None  # the program is read from standard input
        if not word.startswith("-"):
            return word
        if word.startswith("--"):
            if word != LONG_OPTION_WITH_VALUE:
                return None  # --help and --version print, and the interpreter refuses any other long option
            index += 1
            continue
        for position, letter in enumerate(word[1:], 1):
            if letter in "cmhV?":
                return None
            if letter in "WX":
                index += position == len(word) - 1  # no value in the same word: the next word is the value
                break
    return options[index] if index < len(options) else None


def runs_python_file(argv: List[str], wanted: str) -> bool:
    """True when one command, after its VAR=value words, is python with `wanted` as the file it runs."""
    while argv and ASSIGNMENT.fullmatch(argv[0]):
        argv = argv[1:]
    if not argv or not PYTHON.fullmatch(os.path.basename(argv[0])):
        return False
    script = script_argument(argv[1:])
    return script is not None and os.path.normpath(script) == wanted


def runs_script(command: str, ref: str) -> bool:
    """True when a command of the line runs the file `ref` with python; naming the path (echo, cat, an
    argument of another program, a comment) does not run it."""
    reader = shlex.shlex(command, posix=True, punctuation_chars=True)
    reader.whitespace_split = True
    try:
        words = list(reader)
    except ValueError:
        return False
    commands: List[List[str]] = [[]]
    for word in words:
        if all(char in "();&|<>" for char in word):
            commands.append([])
        else:
            commands[-1].append(word)
    wanted = os.path.normpath(ref)
    return any(runs_python_file(argv, wanted) for argv in commands)


def prose_line(rule: dict, judged: bool) -> str:
    return f"- {UNCHECKED} {rule['instruction']} ({rule['id']})" if judged else f"- {rule['instruction']} ({rule['id']})"


def body_lines(data: dict, picked: Sequence[dict] = (), required: FrozenSet[str] = frozenset()) -> List[str]:
    """The block's lines: the enforced line, then the required prose lines, then the other instructed and picked ones.

    `picked` holds the model-judged rules to export (each one unchecked); `required` the ids a pack requires, whose prose
    lines come first, in id order.
    """
    rules = exported_rules(data)
    lines = []
    if any(rule["tier"] == "enforced" for rule in rules):
        command = data["export"].get("check_command", "")
        lines.append(f"- Before finishing, run `{command}`; it covers every enforced rule.")
    prose = [(rule, False) for rule in rules if rule["tier"] == "instructed"] + [(rule, True) for rule in picked]
    first = sorted((item for item in prose if item[0]["id"] in required), key=lambda item: item[0]["id"])
    rest = [item for item in prose if item[0]["id"] not in required]
    lines += [prose_line(rule, judged) for rule, judged in first + rest]
    return lines


def approx_tokens(text: str) -> int:
    return math.ceil(len(text) / 4)


def pick_problem(data: dict, root: Path, pick: str, picked: List[dict], required: FrozenSet[str] = frozenset()) -> Optional[str]:
    """Why `pick` cannot be exported after the rules already picked, or None; on None it is added to `picked`."""
    if not RULE_ID.fullmatch(pick):
        return f"{pick}: a pick names one rule id such as agent-test-001, not a pattern, a list or 'all'"
    rule = ledger.find_rule(data, pick)
    if rule is None:
        return f"{pick}: not in the ledger"
    if rule["detection"]["method"] != "llm-review":
        return f"{pick}: not a model-judged rule; an accepted tool-checked rule is exported without a pick"
    if rule["status"] != "accepted":
        return f"{pick}: status is {rule['status']}; only an accepted model-judged rule can be picked"
    for token in named_paths(rule["instruction"]):
        if not exists_in_repo(root, token):
            return f"{pick}: instruction names `{token}`, which does not exist in {root}"
    prose = len([r for r in exported_rules(data) if r["tier"] == "instructed"]) + len(picked) + 1
    limit = data["budget"]["instructed_max"]
    if prose > limit:
        return (
            f"{pick}: over the prose budget: it would be prose line {prose} and budget.instructed_max is {limit}; "
            "raise budget.instructed_max or retire a rule, and no tool-checked rule is dropped to make room"
        )
    size = approx_tokens(render_block(body_lines(data, [*picked, rule], required)))
    if size > BLOCK_MAX_TOKENS:
        return (
            f"{pick}: over the block budget: the managed block would be about {size} tokens (characters / 4) "
            f"and the limit is {BLOCK_MAX_TOKENS}; shorten or retire a rule, and no tool-checked rule is dropped to make room"
        )
    picked.append(rule)
    return None


def pick_refusals(data: dict, root: Path, picks: Sequence[str], required_judged: Sequence[dict] = (),
                  required: FrozenSet[str] = frozenset()) -> Tuple[List[dict], List[str]]:
    """The model-judged rules to export, in id order, and a problem for each pick that cannot be.

    `required_judged` are the accepted model-judged rules a pack requires: they are exported without a pick, come first,
    and a pick that names one adds nothing.
    """
    picked: List[dict] = list(required_judged)
    problems = []
    for pick in sorted(set(picks) - {rule["id"] for rule in required_judged}):
        problem = pick_problem(data, root, pick, picked, required)
        if problem:
            problems.append(problem)
    return picked, problems


def script_refusals(data: dict, root: Path) -> List[str]:
    """Each accepted enforced script check needs its own copy in the repository, run by the check command."""
    problems = []
    command = data["export"].get("check_command", "")
    for rule in exported_rules(data):
        detection = rule["detection"]
        if rule["tier"] != "enforced" or detection["method"] != "script":
            continue
        ref = detection.get("ref", "")
        if isinstance(ref, str) and ref.endswith(_nodecheck.SUFFIX):
            problems.append(f"{rule['id']}: a Node check is run by detect and cannot be an enforced rule; "
                            "accept it as instructed or advisory")
        elif not ref or not exists_in_repo(root, ref) or not (root / ref).is_file():
            problems.append(
                f"{rule['id']}: enforced script check {ref or '(no detection.ref)'} is not in the repository; "
                "copy the script there so the project can run it without the skill"
            )
        elif not runs_script(command, ref):
            problems.append(f"{rule['id']}: export.check_command does not run {ref}; it needs a command such as `python3 {ref} .`")
    return problems


def refusals(data: dict, root: Path, required_judged: int = 0, skip_budget: bool = False) -> List[str]:
    rules = exported_rules(data)
    problems = []
    instructed = [rule for rule in rules if rule["tier"] == "instructed"]
    limit = data["budget"]["instructed_max"]
    if len(instructed) + required_judged > limit and not skip_budget:
        problems.append(
            f"over the prose budget: {len(instructed)} accepted instructed rules, budget.instructed_max is {limit}; "
            "retire, defer or make some advisory"
            if not required_judged else
            f"over the prose budget: {len(instructed) + required_judged} prose lines ({len(instructed)} accepted instructed rules and "
            f"{required_judged} required model-judged rules), budget.instructed_max is {limit}; retire, defer or make some advisory"
        )
    if any(rule["tier"] == "enforced" for rule in rules) and "check_command" not in data["export"]:
        problems.append("accepted enforced rules need export.check_command, the one command that runs every check")
    elif any(rule["tier"] == "enforced" for rule in rules) and "`" in data["export"]["check_command"]:
        problems.append(
            "export.check_command contains a backtick, which would end the code span of the exported line; "
            "write the command substitution as $(...)"
        )
    for rule in instructed:
        for token in named_paths(rule["instruction"]):
            if not exists_in_repo(root, token):
                problems.append(f"{rule['id']}: instruction names `{token}`, which does not exist in {root}")
    return problems + script_refusals(data, root)


def render_block(lines: List[str]) -> str:
    return "\n".join([BLOCK_BEGIN, HEADER, *([""] + lines if lines else []), BLOCK_END])


def block_span(text: str):
    """(start, end) of the managed block in text, or None when it has no markers."""
    begin, end = BLOCK_BEGIN, BLOCK_END
    if begin not in text and end not in text:
        return None
    begins, ends = text.count(begin), text.count(end)
    if begins != 1 or ends != 1 or text.index(begin) > text.index(end):
        raise ExportError(
            f"{AGENTS}: the managed-block markers are not exactly one begin followed by one end "
            f"({begins} begin, {ends} end); fix or remove them by hand"
        )
    return text.index(begin), text.index(end) + len(end)


def newline_of(text: str) -> str:
    return "\r\n" if "\r\n" in text else "\n"


def splice(text: Optional[str], block: str) -> str:
    """text with its managed block replaced by block, or block appended when it has none."""
    if text is None:
        return block + "\n"
    newline = newline_of(text)
    block = block.replace("\n", newline)
    span = block_span(text)
    if span:
        return text[: span[0]] + block + text[span[1]:]
    if not text:
        return block + newline
    separator = "" if text.endswith(newline * 2) else newline if text.endswith(newline) else newline * 2
    return text + separator + block + newline


def with_import(text: Optional[str]) -> str:
    if text is None:
        return IMPORT_LINE + "\n"
    if IMPORT_PATTERN.search(text):
        return text
    newline = newline_of(text)
    return text + ("" if not text or text.endswith(newline) else newline) + IMPORT_LINE + newline


def read_text(path: Path) -> Optional[str]:
    try:
        return path.read_bytes().decode("utf-8")
    except FileNotFoundError:
        return None
    except UnicodeDecodeError:
        raise ExportError(f"{path.name}: not valid UTF-8") from None
    except OSError as error:
        raise ExportError(f"{path.name}: cannot read it: {error.strerror or error}") from None


def required_plan(data: dict, required: Dict[str, List[_packs.Requirement]], today: str) -> Tuple[List[str], List[dict], FrozenSet[str]]:
    """(problems, the accepted required model-judged rules, the ids of every required rule that is held to the block).

    A required rule is held to the block unless a waiver stands. One that is not accepted is a problem named with its
    pack and reason, and so is an accepted one of tier advisory that is not model-judged (it would never be exported).
    """
    problems: List[str] = []
    judged: List[dict] = []
    binds = set()
    for rule_id in sorted(required):
        entry = ledger.find_rule(data, rule_id)
        reqs = _packs.held(required[rule_id], entry, today)
        if not reqs:
            continue
        binds.add(rule_id)
        if entry is None or entry["status"] != "accepted":
            problems.append(_packs.refusal(rule_id, reqs, entry, today, "left out of the export without being accepted"))
        elif entry["tier"] == "advisory" and entry["detection"]["method"] != "llm-review":
            problems.append(f"{rule_id}: required by {_packs.describe(reqs)} but accepted as advisory, which is never exported; "
                            "accept it as instructed or enforced, or record a waiver")
        elif entry["tier"] == "advisory":
            judged.append(entry)
    return problems, judged, frozenset(binds)


def required_overage(data: dict, held: FrozenSet[str], judged: Sequence[dict]) -> List[str]:
    """Why the required rules alone do not fit: the prose lines over budget.instructed_max, the tokens over the block limit."""
    rules = [rule for rule in exported_rules(data) if rule["id"] in held and rule["tier"] == "instructed"]
    limit = data["budget"]["instructed_max"]
    problems = []
    if len(rules) + len(judged) > limit:
        problems.append(
            f"the required rules alone need {len(rules) + len(judged)} prose lines and budget.instructed_max is {limit}: over by "
            f"{len(rules) + len(judged) - limit}; no required rule is dropped, so raise budget.instructed_max or record a waiver")
    only = {**data, "rules": [rule for rule in data["rules"] if rule["id"] in held and rule["tier"] != "advisory"]}
    size = approx_tokens(render_block(body_lines(only, judged, held)))
    if size > BLOCK_MAX_TOKENS:
        problems.append(
            f"the required rules alone make the managed block about {size} tokens (characters / 4) and the limit is "
            f"{BLOCK_MAX_TOKENS}: over by {size - BLOCK_MAX_TOKENS} tokens; no required rule is dropped, so shorten one or record a waiver")
    return problems


def build_changes(root: Path, data: dict, picks: Sequence[str] = (), required: Optional[Dict[str, List[_packs.Requirement]]] = None,
                  today: Optional[str] = None) -> Tuple[Optional[Change], Optional[Change]]:
    """The AGENTS.md change and the CLAUDE.md import change; both are None when there is nothing to
    export, because an import of an AGENTS.md this run does not write could point at no file."""
    required_problems, required_judged, held = required_plan(data, required or {}, today or datetime.date.today().isoformat())
    overage = [] if required_problems else required_overage(data, held, required_judged)
    picked, pick_problems = pick_refusals(data, root, picks, required_judged, held)
    problems = required_problems + overage + refusals(data, root, len(required_judged), bool(overage)) + pick_problems
    if problems:
        raise ExportError(problems)
    lines = body_lines(data, picked, held)
    if any(marker in line for line in lines for marker in (BLOCK_BEGIN, BLOCK_END)):
        raise ExportError("an exported line contains a block marker")
    block = render_block(lines)
    agents, claude = read_text(root / AGENTS), read_text(root / CLAUDE)
    exportable = bool(lines) or (agents is not None and block_span(agents) is not None)
    if not exportable:
        return None, None
    return Change(AGENTS, agents, splice(agents, block)), Change(CLAUDE, claude, with_import(claude))


def unified_diff(change: Change) -> str:
    old = (change.old or "").splitlines(True)
    new = change.new.splitlines(True)
    before = f"a/{change.name}" if change.old is not None else "/dev/null"
    out = []
    for line in difflib.unified_diff(old, new, before, f"b/{change.name}"):
        out.append(line if line.endswith("\n") else line + "\n\\ No newline at end of file\n")
    return "".join(out)


def write_atomic(root: Path, change: Change) -> None:
    path = root / change.name
    if path.is_symlink():
        raise ExportError(f"{change.name}: refusing to write through a symlink")
    try:
        ledger.write_atomic(path, change.new.encode("utf-8"))
    except OSError as error:
        raise ExportError(f"{change.name}: cannot write it: {error.strerror or error}") from None


def redundancy_notes(root: Path, data: dict) -> None:
    """Say on stderr which exported ruff-backed rules the repository already enforces and runs. Nothing is dropped or
    blocked: the rule stays in the block, and a screen that cannot run says so and changes nothing."""
    exported = [rule for rule in exported_rules(data) if rule["tier"] in ("enforced", "instructed")]
    try:
        lines = redundancy.export_notes(str(root), exported)
    except Exception as error:  # the screen is a courtesy: whatever goes wrong in it never stops an export
        lines = [f"note: redundancy screen did not run: {type(error).__name__}: {error}"]
    for line in lines:
        print(line, file=sys.stderr)


def run(args) -> int:
    root = Path(args.repo).resolve()
    data = ledger.load_valid(Path(args.file) if args.file else root / ledger.DEFAULT_FILE)
    today = _packs.valid_day(args.date) if args.date else datetime.date.today().isoformat()
    packs = _packs.load(root, Path(args.user_packs) if args.user_packs else None).raise_for_problems()
    agents, claude = build_changes(root, data, args.include_model_judged, packs.required, today)
    for change in (agents, claude):
        if change:
            sys.stdout.write(unified_diff(change))
    if agents is None:
        print("nothing to export: no accepted enforced or instructed rules; no CLAUDE.md import proposed", file=sys.stderr)
    elif agents.new.count("\n") + 1 > LINE_WARNING:
        print(f"warning: {AGENTS} would be over {LINE_WARNING} lines; long files are followed less reliably", file=sys.stderr)
    if agents is not None:
        redundancy_notes(root, data)
    applying = [c for c in (agents, claude if args.with_claude_md else None) if c and c.changed]
    if args.write:
        for change in applying:
            write_atomic(root, change)
            print(f"wrote {change.name}", file=sys.stderr)
    elif (agents and agents.changed) or (claude and claude.changed):
        print("dry run: nothing written; rerun with --write to apply", file=sys.stderr)
    if claude and claude.changed and not (args.write and args.with_claude_md):
        print(f"{CLAUDE} import proposed above; apply it with --write --with-claude-md", file=sys.stderr)
    if agents is not None and not agents.changed and not (claude and claude.changed):
        print(f"up to date: {AGENTS} already holds what this export writes; nothing to change", file=sys.stderr)
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="export.py", description=__doc__.split("\n")[0])
    parser.add_argument("--repo", default=".", help="repository root (default: current directory)")
    parser.add_argument("--file", help="ledger path (default: <repo>/<ledger dir>/rules.yaml)")
    parser.add_argument(
        "--include-model-judged", action="append", default=[], metavar="ID",
        help="also export this accepted model-judged rule as one line marked unchecked; repeat for more; "
             "only for an id the user named, never by default or in an accept-all",
    )
    parser.add_argument("--user-packs", metavar="DIR", help="also read the org packs in this user-level folder")
    parser.add_argument("--date", metavar="DATE", help="the day waivers are judged by, YYYY-MM-DD (default: today)")
    parser.add_argument("--write", action="store_true", help="apply the AGENTS.md change; the default is a dry-run diff")
    parser.add_argument("--with-claude-md", action="store_true", help="with --write, also add the CLAUDE.md import")
    return parser


def main(argv: list) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.with_claude_md and not args.write:
        parser.error("--with-claude-md needs --write")
    try:
        return run(args)
    except (ledger.LedgerError, ExportError, _packs.PackError) as error:
        for problem in error.problems:
            print(f"refused: {problem}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
