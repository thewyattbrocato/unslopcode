import contextlib
import io
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import helpers  # noqa: F401  (puts the skill's scripts on sys.path)
import catalog
import ledger
import miniyaml
import toolskip
from samples import counts


class CatalogCopy(unittest.TestCase):
    """Each test gets a private copy of the catalog directory to damage."""

    def setUp(self):
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.root = Path(scratch.name) / "catalog"
        shutil.copytree(catalog.CATALOG_DIR, self.root)

    def edit(self, change):
        data = catalog.load("python", self.root)
        change(data)
        catalog.catalog_path("python", self.root).write_text(miniyaml.dumps(data), encoding="utf-8")

    def entry(self, data, rule_id):
        return next(entry for entry in data["entries"] if entry["id"] == rule_id)

    def assertProblem(self, fragment):
        found = catalog.problems("python", self.root)
        self.assertTrue(any(fragment in problem for problem in found), found)


class ShippedCatalog(unittest.TestCase):
    def test_python_catalog_is_well_formed(self):
        self.assertEqual(catalog.problems("python"), [])

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_entries_validate_as_ledger_rules(self):
        entries = catalog.load("python")["entries"]
        self.assertTrue(10 <= len(entries) <= 35, len(entries))
        self.assertEqual(ledger.validate({**ledger.empty_ledger(), "rules": entries}), [])

    def test_every_entry_has_fixtures_on_both_sides(self):
        for entry in catalog.load("python")["entries"]:
            with self.subTest(entry["id"]):
                match, nomatch = catalog.fixtures(entry, catalog.CATALOG_DIR)
                self.assertTrue(catalog.marked_lines(match))
                self.assertFalse(catalog.marked_lines(nomatch))

    def test_bare_verify_checks_only_catalogs_with_a_language_key(self):
        # Agent-written test.
        self.assertEqual(catalog.languages(), ["python"])
        with mock.patch.object(catalog.shutil, "which", return_value=None), \
                contextlib.redirect_stdout(io.StringIO()) as output:
            self.assertEqual(catalog.main(["verify"]), 0)
        self.assertNotIn("fail", output.getvalue())


class MalformedEntries(CatalogCopy):
    def test_source_without_url(self):
        self.edit(lambda d: [s.pop("url") for s in self.entry(d, "py-err-001")["sources"]])
        self.assertProblem("py-err-001: no source has a url")

    def test_missing_nomatch_fixture(self):
        (self.root / "python" / "py-err-001" / "nomatch.py").unlink()
        self.assertProblem("py-err-001: python/py-err-001: expected one nomatch.* file, found 0")

    def test_match_fixture_without_markers(self):
        path = self.root / "python" / "py-err-001" / "match.py"
        path.write_text(path.read_text().replace("  # hit", ""))
        self.assertProblem("py-err-001: match.py: no line ends with a `# hit` marker")

    def test_marker_in_nomatch_fixture(self):
        path = self.root / "python" / "py-err-001" / "nomatch.py"
        path.write_text(path.read_text().replace("except FileNotFoundError:", "except FileNotFoundError:  # hit"))
        self.assertProblem("py-err-001: nomatch.py: a must-not-match file cannot carry")

    def test_entry_that_is_already_decided(self):
        self.edit(lambda d: self.entry(d, "py-err-001").update(
            status="accepted", decision={"date": "2026-11-07"}, counts=counts(accepted=1)))
        self.assertProblem("py-err-001: a catalog entry has status proposed and origin built-in")

    def test_model_judged_entry_marked_enforced(self):
        self.edit(lambda d: self.entry(d, "py-err-001")["detection"].update(method="llm-review"))
        self.assertProblem("a model-judged rule can only be advisory")

    def test_ast_grep_rule_with_wrong_id(self):
        path = self.root / "python" / "py-test-001" / "rule.yml"
        path.write_text(path.read_text().replace("id: py-test-001", "id: py-test-999"))
        self.assertProblem("py-test-001: detection.ref: rule.yml is missing or does not declare id py-test-001")

    def test_non_canonical_text(self):
        path = catalog.catalog_path("python", self.root)
        path.write_text(path.read_text().replace("language: python", 'language: "python"'))
        self.assertProblem("not in canonical form")

    def test_wrong_language(self):
        self.edit(lambda d: d.update(language="ruby"))
        self.assertProblem("language is 'ruby', expected 'python'")


class FixtureRuns(CatalogCopy):
    def run_method(self, method):
        if shutil.which(method) is None:
            self.skipTest(toolskip.reason(method))
        entries = [e for e in catalog.load("python")["entries"] if e["detection"]["method"] == method]
        for entry in entries:
            with self.subTest(entry["id"]):
                self.assertEqual(catalog.verify_entry(entry)[0], "ok", catalog.verify_entry(entry)[1])

    def test_ruff_entries_pass_their_fixtures(self):
        self.run_method("ruff")

    def test_ast_grep_entries_pass_their_fixtures(self):
        self.run_method("ast-grep")

    def test_sleep_rule_skips_files_not_named_like_tests(self):
        # Agent-written test: py-test-002's files: glob keeps production sleeps out.
        if shutil.which("ast-grep") is None:
            self.skipTest(toolskip.reason("ast-grep"))
        entry = self.entry(catalog.load("python", self.root), "py-test-002")
        match, _ = catalog.fixtures(entry, self.root)
        folder = match.parent
        for name, expected in (("test_poller.py", catalog.marked_lines(match)), ("poller.py", set())):
            with self.subTest(name):
                target = folder / name
                shutil.copy(match, target)
                self.assertEqual(catalog._ast_grep_lines(entry, target, self.root), expected)

    def test_a_marked_line_the_tool_does_not_report_fails(self):
        if shutil.which("ruff") is None:
            self.skipTest(toolskip.reason("ruff"))
        path = self.root / "python" / "py-err-001" / "match.py"
        path.write_text(path.read_text().replace("    try:", "    try:  # hit"))
        outcome, detail = dict((i, (o, d)) for i, o, d in catalog.verify("python", self.root))["py-err-001"]
        self.assertEqual(outcome, "fail")
        self.assertIn("expected lines [2, 5], reported [5]", detail)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_line_the_tool_reports_that_the_must_match_fixture_does_not_mark_fails(self):
        if shutil.which("ruff") is None:
            self.skipTest(toolskip.reason("ruff"))
        path = self.root / "python" / "py-err-001" / "match.py"
        path.write_text(path.read_text() + "\n\ndef again(path):\n    try:\n        return 1\n    except:\n        return 2\n")
        outcome, detail = dict((i, (o, d)) for i, o, d in catalog.verify("python", self.root))["py-err-001"]
        self.assertEqual(outcome, "fail")
        self.assertIn("expected lines [5], reported [5, 12]", detail)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_line_the_tool_reports_on_the_must_not_match_fixture_fails(self):
        if shutil.which("ruff") is None:
            self.skipTest(toolskip.reason("ruff"))
        path = self.root / "python" / "py-err-001" / "nomatch.py"
        path.write_text(path.read_text() + "\n\ndef again(path):\n    try:\n        return 1\n    except:\n        return 2\n")
        outcome, detail = dict((i, (o, d)) for i, o, d in catalog.verify("python", self.root))["py-err-001"]
        self.assertEqual(outcome, "fail")
        self.assertIn("nomatch.py: reported lines [12], expected none", detail)

    def test_missing_tools_are_skipped_not_installed(self):
        with mock.patch.object(catalog.shutil, "which", return_value=None):
            results = catalog.verify("python", self.root)
        methods = {e["id"]: e["detection"]["method"] for e in catalog.load("python", self.root)["entries"]}
        # A script entry needs no installed tool, so it is verified even when every tool is missing.
        self.assertEqual({rule_id: outcome for rule_id, outcome, _ in results},
                         {rule_id: "ok" if methods[rule_id] == "script" else "skip" for rule_id in methods})


if __name__ == "__main__":
    unittest.main()
