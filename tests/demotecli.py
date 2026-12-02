"""Fixtures and a command-line runner for the demote tests.

Not a test module: test_demote_trigger.py, test_demote_move.py, test_demote_hostile.py and test_demote_mutants.py use it.
Two ways to build a repository. `lived` is the realistic order: the rule is accepted, `export.py --write` writes the
managed block, the user's later decisions are recorded with `ledger.py set`, and `export.py --write` runs again, so the
block no longer carries the line of a rule that was skipped. `build` is the quick one: it exports, then replaces the ledger
by the one under test, so the block still carries the line the ledger no longer exports. Everything under test runs
through the command line.
"""
# Assisted-by: Claude Code (agent worker), approved by the project owner
from __future__ import annotations

import json
import shlex
import subprocess
from pathlib import Path
from typing import List, Optional, Sequence, Tuple

from exportcli import CliCase  # first: it puts the skill's scripts on sys.path
import _config
import ledger
from samples import rule

BEGIN = _config.BLOCK_BEGIN.encode()
END = _config.BLOCK_END.encode()
DEFAULT_SKILL = Path(".claude/skills/demoted-rules/SKILL.md")


def history_for(steps: Sequence[Tuple[str, str]]) -> Tuple[List[dict], str, dict, dict]:
    """(history, status, decision, counts) a ledger would hold after these (date, outcome) decisions.

    An outcome is accepted, skipped, deviated (a skip that keeps the repository's convention) or deferred; each one
    after the first enters a different status from the one before, so each is one counted decision.
    """
    history, previous, counts = [], None, {"accepted": 0, "skipped": 0, "deferred": 0, "deviations": 0}

    def named(outcome):
        return "skipped (deviation)" if outcome == "deviated" else outcome

    for date, outcome in steps:
        summary = f"added as {named(outcome)}" if previous is None else f"status {named(previous)} -> {named(outcome)}"
        history.append({"date": date, "summary": summary})
        status = "skipped" if outcome == "deviated" else outcome
        counts[status] += 1
        counts["deviations"] += outcome == "deviated"
        previous = outcome
    date, last = steps[-1]
    status = "skipped" if last == "deviated" else last
    decision = {"date": date}
    if last == "deviated":
        decision["deviation"] = {"reason": "the repository keeps its own convention"}
    if last == "deferred":
        decision["revisit_after"] = "2027-06-01"
    return history, status, decision, counts


def rule_after(rule_id: str, steps: Sequence[Tuple[str, str]], instruction: Optional[str] = None, **overrides) -> dict:
    """An instructed rule whose decisions are `steps`; the ledger's own counting rule is applied to build its counts."""
    history, status, decision, counts = history_for(steps)
    assert ledger.history_counts(history) == counts
    fields = dict(
        id=rule_id, tier="instructed", detection={"method": "script"}, status=status, decision=decision,
        history=history, counts=counts, title=f"Title of {rule_id}",
        instruction=instruction or f"Instruction for {rule_id}.", rationale=f"Because of {rule_id}.",
    )
    fields.update(overrides)
    return rule(**fields)


def accepted_copy(entry: dict) -> dict:
    """The same rule as the user had it when it was exported: accepted once, nothing since."""
    return {**entry, "status": "accepted", "decision": {"date": "2026-10-01"},
            "history": [{"date": "2026-10-01", "summary": "added as accepted"}],
            "counts": {"accepted": 1, "skipped": 0, "deferred": 0, "deviations": 0}}


EARLY_SKIPS = [("2026-11-01", "accepted"), ("2026-11-02", "skipped"), ("2026-11-03", "deferred"),
               ("2026-11-04", "skipped"), ("2026-11-05", "deferred"), ("2026-11-05", "skipped")]


class DemoteCase(CliCase):
    """A repository folder with a real AGENTS.md block and the skill's scripts to run on it."""

    def build(self, rules: Sequence[dict], before: bytes = b"# Team notes\n\nKeep it short.\n", after: bytes = b"\n## Tail\n\nLast words.\n",
              crlf: bool = False, export_args: Sequence[str] = (), **ledger_changes) -> None:
        """Export the rules as the user had them, then put the ledger under test in place."""
        from samples import ledger as make_ledger
        self.put_ledger(make_ledger(*[accepted_copy(entry) for entry in rules]))
        (self.root / "AGENTS.md").write_bytes(before)
        done = self.export("--write", *export_args)
        assert done.returncode == 0, done.stderr
        agents = self.root / "AGENTS.md"
        agents.write_bytes(agents.read_bytes() + after)
        if crlf:
            agents.write_bytes(agents.read_bytes().replace(b"\n", b"\r\n"))
        data = make_ledger(*rules)
        data.update(ledger_changes)
        self.put_ledger(data)

    def lived(self, rules: Sequence[dict], steps: Sequence[Tuple[str, str]], rule_id: str = "py-flow-001",
              before: bytes = b"# Team notes\n\nKeep it short.\n", after: bytes = b"\n## Tail\n\nLast words.\n") -> None:
        """accept, export --write, the user's later decisions with ledger.py set, export --write again.

        `steps` are (date, outcome) for rule_id, the first one being the acceptance that was exported; `rules` are the other
        rules in the ledger, accepted throughout.
        """
        from samples import ledger as make_ledger
        assert steps[0][1] == "accepted"
        first = rule_after(rule_id, steps[:1])
        self.put_ledger(make_ledger(first, *[accepted_copy(entry) for entry in rules]))
        (self.root / "AGENTS.md").write_bytes(before)
        self.assertEqual(self.export("--write").returncode, 0)
        agents = self.root / "AGENTS.md"
        agents.write_bytes(agents.read_bytes() + after)
        path = str(self.root / ledger.DEFAULT_FILE)
        for date, outcome in steps[1:]:
            extra = {"deferred": ["--revisit-after", "2027-06-01"], "deviated": ["--deviation", "the repository keeps its own convention"]}
            status = "skipped" if outcome == "deviated" else outcome
            done = self.cli("ledger.py", "--file", path, "set", rule_id, status, "--date", date, *extra.get(outcome, []))
            self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(self.export("--write").returncode, 0)

    def candidates(self, *args: str) -> dict:
        done = self.cli("demote.py", "candidates", "--repo", str(self.root), "--json", *args)
        self.assertEqual(done.returncode, 0, done.stderr)
        return json.loads(done.stdout)

    def offered(self) -> List[str]:
        return [entry["id"] for entry in self.candidates()["candidates"]]

    def move(self, rule_id: str, *args: str) -> subprocess.CompletedProcess:
        return self.cli("demote.py", "move", rule_id, "--repo", str(self.root), *args)

    def promote(self, rule_id: str, *args: str) -> subprocess.CompletedProcess:
        return self.cli("demote.py", "promote", rule_id, "--repo", str(self.root), *args)

    def undo_command(self, moved: subprocess.CompletedProcess) -> List[str]:
        """The undo command exactly as the move printed it, split the way a shell would."""
        lines = [line for line in moved.stdout.decode().splitlines() if line.startswith("undo: ")]
        self.assertEqual(len(lines), 1, moved.stdout.decode())
        return shlex.split(lines[0][len("undo: "):])

    def skill_text(self, path: Path = DEFAULT_SKILL) -> str:
        return (self.root / path).read_bytes().decode("utf-8")

    def ledger_rule(self, rule_id: str) -> dict:
        return ledger.find_rule(ledger.load_valid(self.root / ledger.DEFAULT_FILE), rule_id)

    def tree(self) -> dict:
        """Every file under the repository (and its bytes) except the version-control folder: the whole-tree oracle."""
        found = {}
        for path in sorted(self.root.rglob("*")):
            if path.is_file() and ".git" not in path.parts:
                found[str(path.relative_to(self.root))] = path.read_bytes()
        return found

    def assert_nothing_changed(self, before: dict) -> None:
        self.assertEqual(self.tree(), before)


def outside_block(data: bytes) -> bytes:
    """The bytes of an AGENTS.md outside its managed block, the block's two markers included in the cut."""
    return data[: data.index(BEGIN)] + data[data.index(END) + len(END):]


def block_lines(data: bytes) -> List[bytes]:
    """The lines of the managed block, as bytes split on \\n (a \\r stays with its line)."""
    return data[data.index(BEGIN): data.index(END) + len(END)].split(b"\n")
