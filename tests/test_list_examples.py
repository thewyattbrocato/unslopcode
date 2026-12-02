"""listcheck.py: no keep_when statement may apply to a worked example of a drop_when statement.

Every test runs the listcheck command line on a copy of this repository, the shipped catalog as it is or with one
defect planted in an applies.json. The expectations are the three outcomes the tool exists to tell apart: a drop
example no keep predicate touches passes; a keep predicate widened to cover a drop example, a drop predicate that does
not describe its own example, and a predicate list that does not line up with the entry's lists each fail and name
the statement. The script-method entries also run their real detector (a standard-library check script, so no tool
has to be installed); the ruff and ast-grep entries run it where the tool is on PATH.
"""
import json
import unittest

from helpers import TempTree
import toolskip

CATALOG = ("assets", "catalog")


class ListCheck(TempTree):
    def applies_path(self, language, rule_id):
        return self.skill.joinpath(*CATALOG, language, rule_id, "applies.json")

    def edit(self, language, rule_id, change):
        path = self.applies_path(language, rule_id)
        spec = json.loads(path.read_text(encoding="utf-8"))
        change(spec)
        path.write_text(json.dumps(spec), encoding="utf-8")

    def listcheck(self, *args):
        return self.run_script("listcheck.py", *args)

    def failures(self, done):
        return [line for line in done.stdout.splitlines() if ": fail:" in line]


class ShippedCatalog(ListCheck):
    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_every_drop_example_is_untouched_by_every_keep_predicate(self):
        done = self.listcheck("--no-detector")
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertEqual(self.failures(done), [])
        checked = [line for line in done.stdout.splitlines() if "drop examples checked" in line]
        self.assertGreaterEqual(len(checked), 40, done.stdout)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_the_script_rules_agree_with_their_real_detector_on_every_drop_example(self):
        done = self.listcheck("--method", "script")
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertIn("py-err-005: ok: 2 drop examples checked", done.stdout)
        self.assertIn("py-init-001: ok: 1 drop examples checked", done.stdout)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    @toolskip.skip_unless_on_path("node")
    def test_the_node_script_rule_agrees_with_its_real_detector_on_every_drop_example(self):
        done = self.listcheck("--method", "script")
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertRegex(done.stdout, r"ts-merge-001: ok: \d+ drop examples checked")

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    @toolskip.skip_unless_on_path("ruff")
    def test_the_ruff_rules_agree_with_ruff_on_every_drop_example(self):
        done = self.listcheck("--method", "ruff")
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    @toolskip.skip_unless_on_path("ast-grep")
    def test_the_ast_grep_rules_agree_with_ast_grep_on_every_drop_example(self):
        done = self.listcheck("--method", "ast-grep")
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)


class PlantedDefects(ListCheck):
    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_keep_predicate_widened_to_cover_a_drop_example_fails_and_names_both_statements(self):
        self.edit("python", "py-err-002", lambda spec: spec["keep"].__setitem__(0, "(?s)."))
        done = self.listcheck("--no-detector", "python")
        self.assertEqual(done.returncode, 1, done.stdout + done.stderr)
        (line,) = self.failures(done)
        self.assertTrue(line.startswith("py-err-002:"), line)
        self.assertIn("keep_when 1 also applies to the example of drop_when 1", line)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_drop_predicate_that_does_not_describe_its_example_fails(self):
        self.edit("python", "py-err-003", lambda spec: spec["drop"][1].update(applies="no such text"))
        done = self.listcheck("--no-detector", "python")
        self.assertEqual(done.returncode, 1, done.stdout + done.stderr)
        (line,) = self.failures(done)
        self.assertIn("drop_when 2 does not apply to its own example", line)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_keep_predicates_that_describe_nothing_fail(self):
        def never(spec):
            spec["keep"] = [f"(?!){number}" for number, _ in enumerate(spec["keep"])]
        self.edit("python", "py-err-002", never)
        done = self.listcheck("--no-detector", "python")
        self.assertEqual(done.returncode, 1, done.stdout + done.stderr)
        (line,) = self.failures(done)
        self.assertIn("no keep predicate applies to the match fixture", line)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_predicate_list_that_does_not_line_up_with_the_entrys_lists_fails(self):
        self.edit("python", "py-err-002", lambda spec: spec["drop"].pop())
        done = self.listcheck("--no-detector", "python")
        self.assertEqual(done.returncode, 1, done.stdout + done.stderr)
        (line,) = self.failures(done)
        self.assertIn("1 drop examples for 2 drop_when statements", line)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_an_entry_with_a_drop_when_and_no_applies_json_fails(self):
        self.applies_path("python", "py-err-002").unlink()
        done = self.listcheck("--no-detector", "python")
        self.assertEqual(done.returncode, 1, done.stdout + done.stderr)
        (line,) = self.failures(done)
        self.assertTrue(line.startswith("py-err-002: fail: applies.json"), line)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_pattern_that_does_not_compile_fails(self):
        self.edit("python", "py-err-002", lambda spec: spec["keep"].__setitem__(1, "(unclosed"))
        done = self.listcheck("--no-detector", "python")
        self.assertEqual(done.returncode, 1, done.stdout + done.stderr)
        self.assertEqual(len(self.failures(done)), 1, done.stdout)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_two_keep_statements_that_carry_the_same_predicate_fail(self):
        self.edit("python", "py-err-002", lambda spec: spec["keep"].__setitem__(1, spec["keep"][0]))
        done = self.listcheck("--no-detector", "python")
        self.assertEqual(done.returncode, 1, done.stdout + done.stderr)
        (line,) = self.failures(done)
        self.assertTrue(line.startswith("py-err-002:"), line)
        self.assertIn("the same predicate", line)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_second_keep_predicate_widened_to_cover_a_drop_example_fails(self):
        path = self.skill.joinpath(*CATALOG, "typescript", "fixtures", "ts-type-004", "applies.json")
        spec = json.loads(path.read_text(encoding="utf-8"))
        spec["keep"][1] = "(?s)."
        path.write_text(json.dumps(spec), encoding="utf-8")
        done = self.listcheck("--no-detector", "typescript")
        self.assertEqual(done.returncode, 1, done.stdout + done.stderr)
        (line,) = self.failures(done)
        self.assertIn("ts-type-004", line)
        self.assertIn("keep_when 2 also applies to the example of drop_when", line)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_detector_that_disagrees_with_the_stated_outcome_fails(self):
        self.edit("python", "py-err-005", lambda spec: spec["drop"][1].update(flagged=True))
        done = self.listcheck("--method", "script", "python")
        self.assertEqual(done.returncode, 1, done.stdout + done.stderr)
        (line,) = self.failures(done)
        self.assertIn("py-err-005", line)
        self.assertIn("drop_when 2: the detector does not report the example, expected a report", line)


if __name__ == "__main__":
    unittest.main()
