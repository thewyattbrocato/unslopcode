"""selfcheck.py gates: an enforced Python entry needs its spot check, and a repository that adopts the skill still passes.

Both run the selfcheck command on a copy of this repository.
"""
import json
import re

from helpers import OPTIONAL_DOCS, TempTree
import _config
import ledger
from samples import ledger as make_ledger, rule

SPOTCHECK = "docs/results/spotcheck.json"


class EnforcedNeedsASpotCheck(TempTree):
    def enforce(self, rule_id):
        path = self.skill / "assets" / "catalog" / "python.yaml"
        text = path.read_text(encoding="utf-8")
        block = re.search(rf"  - id: {rule_id}\n(.*?)(?=\n  - id: |\Z)", text, re.S).group(0)
        self.assertIn("    tier: instructed", block)
        path.write_text(text.replace(block, block.replace("    tier: instructed", "    tier: enforced")), encoding="utf-8")

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_an_entry_made_enforced_without_a_spot_check_fails_the_command(self):
        self.enforce("py-time-001")
        done = self.run_script("selfcheck.py")
        self.assertEqual(done.returncode, 1)
        self.assertIn("py-time-001", done.stderr)
        self.assertIn(SPOTCHECK, done.stderr)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_the_entries_that_are_enforced_today_pass(self):
        self.assertEqual(self.run_script("selfcheck.py").returncode, 0)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_naming_the_entry_in_prose_is_not_a_spot_check(self):
        self.enforce("py-time-001")
        doc = self.root / "docs" / "python-catalog-spotcheck.md"
        doc.write_text("| py-time-001 | DTZ | 0 | 0 | - | - |\n", encoding="utf-8")
        self.assertIn("py-time-001", self.run_script("selfcheck.py").stderr)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_results_row_for_the_entry_satisfies_the_check(self):
        self.enforce("py-time-001")
        doc = self.root / SPOTCHECK
        data = json.loads(doc.read_text(encoding="utf-8"))
        doc.write_text(json.dumps({"spot_checked": data["spot_checked"] + ["py-time-001"]}), encoding="utf-8")
        done = self.run_script("selfcheck.py")
        self.assertEqual(done.returncode, 0, done.stderr)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_missing_spot_check_document_fails_while_entries_are_enforced(self):
        (self.root / SPOTCHECK).unlink()
        done = self.run_script("selfcheck.py")
        self.assertEqual(done.returncode, 1)
        self.assertIn(SPOTCHECK, done.stderr)


class AdoptingTheSkill(TempTree):
    """The repository that holds the skill runs the skill on itself: a ledger directory and a managed block appear."""

    def adopt(self):
        ledger.save(self.root / _config.LEDGER_DIR / "rules.yaml", make_ledger(
            rule(id="py-err-001"),
            rule(id="py-flow-001", tier="instructed", instruction="Prefer early returns.", detection={"method": "script"})))
        done = self.run_script("export.py", "--repo", str(self.root), "--write", "--with-claude-md")
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertIn(_config.BLOCK_BEGIN, (self.root / "AGENTS.md").read_text(encoding="utf-8"))

    def selfcheck(self):
        return self.run_script("selfcheck.py")

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_the_ledger_directory_and_the_exported_block_pass(self):
        self.adopt()
        done = self.selfcheck()
        self.assertEqual(done.returncode, 0, done.stderr)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_the_name_anywhere_else_still_fails(self):
        name = _config.NAME
        plants = {
            "the reference": ("docs/REFERENCE.md", lambda text: text + f"\nSee {name} for more.\n"),
            "AGENTS.md before the block": ("AGENTS.md", lambda text: f"Use {name} here.\n\n" + text),
            "AGENTS.md after the block": ("AGENTS.md", lambda text: text + f"\nAlso {name}.\n"),
            "CLAUDE.md": ("CLAUDE.md", lambda text: text + f"\nAbout {name}.\n"),
            "a script": (f"{self.skill.name}/scripts/detect.py", lambda text: text + f"\n# {name}\n"),
        }
        for label, (relative, change) in plants.items():
            if relative in OPTIONAL_DOCS and not (self.root / relative).exists():
                continue  # a contributor document this tree leaves out
            with self.subTest(label):
                self.adopt()
                path = self.root / relative
                original = path.read_text(encoding="utf-8")
                path.write_text(change(original), encoding="utf-8")
                done = self.selfcheck()
                self.assertEqual(done.returncode, 1, done.stdout)
                self.assertIn(relative, done.stderr)
                path.write_text(original, encoding="utf-8")

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_ledger_directory_that_is_not_at_the_top_still_fails(self):
        self.adopt()
        nested = self.root / "docs" / _config.LEDGER_DIR
        nested.mkdir()
        (nested / "rules.yaml").write_text("x: 1\n", encoding="utf-8")
        done = self.selfcheck()
        self.assertEqual(done.returncode, 1)
        self.assertIn("path contains the product name", done.stderr)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_block_that_is_not_closed_exempts_nothing(self):
        self.adopt()
        path = self.root / "AGENTS.md"
        path.write_text(path.read_text(encoding="utf-8").replace(_config.BLOCK_END, ""), encoding="utf-8")
        self.assertEqual(self.selfcheck().returncode, 1)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_second_block_in_the_same_file_is_not_exempt(self):
        self.adopt()
        path = self.root / "AGENTS.md"
        text = path.read_text(encoding="utf-8")
        path.write_text(text + "\n" + text, encoding="utf-8")
        self.assertEqual(self.selfcheck().returncode, 1)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_the_markers_in_a_file_other_than_agents_or_claude_md_fail(self):
        self.adopt()
        (self.root / "docs" / "notes.md").write_text(f"{_config.BLOCK_BEGIN}\nx\n{_config.BLOCK_END}\n", encoding="utf-8")
        self.assertEqual(self.selfcheck().returncode, 1)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_the_markers_in_a_nested_agents_or_claude_md_or_in_the_reference_fail(self):
        self.adopt()
        block = f"{_config.BLOCK_BEGIN}\nx\n{_config.BLOCK_END}\n"
        for relative in ("docs/AGENTS.md", "docs/CLAUDE.md", "sub/AGENTS.md", "docs/REFERENCE.md"):
            with self.subTest(relative):
                path = self.root / relative
                path.parent.mkdir(exist_ok=True)
                original = path.read_text(encoding="utf-8") if path.exists() else None
                path.write_text((original or "") + block, encoding="utf-8")
                done = self.selfcheck()
                self.assertEqual(done.returncode, 1, done.stdout)
                self.assertIn(relative, done.stderr)
                if original is None:
                    path.unlink()
                else:
                    path.write_text(original, encoding="utf-8")
