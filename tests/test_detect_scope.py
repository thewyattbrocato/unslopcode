"""detect.py honours the catalog's scope.paths and scope.exclude (glob language: see the
detect.py docstring). The globs are tested as a table, and the effect on counts with a
shimmed ruff so no real tool is needed."""
import unittest
from pathlib import Path

from helpers import SKILL
from test_detect import DetectCase
import detect

# (pattern, path, expected): one row per rule of the glob language.
GLOBS = [
    # suffix globs and `**/` at any depth, including the root
    ("**/*.d.ts", "types/index.d.ts", True),
    ("**/*.d.ts", "index.d.ts", True),
    ("**/*.d.ts", "a/b/c/index.d.ts", True),
    ("**/*.d.ts", "src/index.ts", False),
    ("**/*.test.*", "src/a.test.ts", True),
    ("**/*.test.*", "src/a.tests.ts", False),
    # no implicit any-depth: a pattern without `**` is anchored at the root
    ("*.py", "a.py", True),
    ("*.py", "src/a.py", False),
    ("src/*.py", "src/a.py", True),
    ("src/*.py", "src/deep/a.py", False),
    # a directory pattern: `dir/**` matches below it, not the directory itself
    ("scripts/**", "scripts/run.py", True),
    ("scripts/**", "scripts/a/b/run.py", True),
    ("scripts/**", "scripts", False),
    ("scripts/**", "src/scripts/run.py", False),
    ("**/test/**", "test/a.ts", True),
    ("**/test/**", "pkg/test/a.ts", True),
    ("**/test/**", "pkg/test/deep/a.ts", True),
    ("**/test/**", "pkg/tests/a.ts", False),
    ("**/test/**", "pkg/contest/a.ts", False),
    # `**` in the middle matches zero or more directories
    ("a/**/b.ts", "a/b.ts", True),
    ("a/**/b.ts", "a/x/y/b.ts", True),
    ("a/**/b.ts", "x/a/b.ts", False),
    # a trailing slash means the directory and everything under it
    ("docs/", "docs/a/b.md", True),
    ("docs/", "docs.md", False),
    # leading ./ and / are ignored
    ("./src/*.ts", "src/a.ts", True),
    ("/src/*.ts", "src/a.ts", True),
    # `?` is one character, never `/`; `*` never crosses `/`
    ("a?.ts", "ab.ts", True),
    ("a?.ts", "a/.ts", False),
    ("a*.ts", "a/b.ts", False),
    # `**` inside a longer segment acts as `*`; nothing else is special; case matters
    ("a**b.ts", "axxb.ts", True),
    ("a**b.ts", "a/b.ts", False),
    ("[ab].ts", "a.ts", False),
    ("[ab].ts", "[ab].ts", True),
    ("*.TS", "a.ts", False),
    ("a.ts", "aXts", False),
    (".github/**", ".github/workflows/ci.yml", True),
]


class GlobLanguage(unittest.TestCase):
    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_glob_table(self):
        for pattern, path, expected in GLOBS:
            with self.subTest(pattern=pattern, path=path):
                self.assertIs(detect.glob_match(pattern, path), expected)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_exclude_wins_over_paths_and_nothing_declared_filters_nothing(self):
        scope = {"paths": ["**/*.ts"], "exclude": ["**/*.d.ts", "**/examples/**"]}
        self.assertTrue(detect.in_scope(scope, "src/a.ts"))
        self.assertFalse(detect.in_scope(scope, "types/a.d.ts"))
        self.assertFalse(detect.in_scope(scope, "examples/a.ts"))
        self.assertFalse(detect.in_scope(scope, "src/a.js"))
        for path in ("a.d.ts", "src/a.py", "examples/x.md", ".hidden"):
            self.assertTrue(detect.in_scope({"paths": [], "exclude": []}, path), path)
        self.assertTrue(detect.in_scope({"paths": [], "exclude": ["**/*.d.ts"]}, "src/a.js"))
        self.assertFalse(detect.in_scope({"paths": [], "exclude": ["**/*.d.ts"]}, "src/a.d.ts"))


class ScopeInDetect(DetectCase):
    def ruff(self, root, *sites):
        self.shim("ruff", [self.ruff_item(root, path, "E722", line) for path, line in sites])

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_excluded_paths_do_not_become_hits(self):
        root = self.repo({"src/a.py": "x\n", "types/b.py": "x\n", "examples/c.py": "x\n", "src/d.py": "x\n"})
        self.ruff(root, ("src/a.py", 1), ("types/b.py", 1), ("examples/c.py", 2), ("src/d.py", 3))
        checks = self.checks({"id": "py-a-001", "method": "ruff", "ref": "E722",
                              "scope": {"paths": ["**/*.py"], "exclude": ["types/**", "**/examples/**"]}})
        (check,) = detect.detect(root, checks)["checks"]
        self.assertEqual((check["diagnostics"], check["out_of_scope"], check["hits"]), (4, 2, 2))
        self.assertEqual(check["sites"], [{"file": "src/a.py", "line": 1}, {"file": "src/d.py", "line": 3}])
        self.assertEqual(check["excluded"], {})

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_paths_limit_which_files_count(self):
        root = self.repo({"src/a.py": "x\n", "src/b.pyi": "x\n", "README.md": "x\n"})
        self.ruff(root, ("src/a.py", 1), ("src/b.pyi", 1), ("README.md", 1))
        checks = self.checks({"id": "py-a-001", "method": "ruff", "ref": "E722", "scope": {"paths": ["**/*.py"]}})
        (check,) = detect.detect(root, checks)["checks"]
        self.assertEqual((check["out_of_scope"], check["hits"]), (2, 1))

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_no_scope_declared_means_no_filtering(self):
        root = self.repo({"types/a.d.ts": "x\n", "examples/b.py": "x\n"})
        self.ruff(root, ("types/a.d.ts", 1), ("examples/b.py", 1))
        for scope in (None, {"paths": [], "exclude": []}):
            with self.subTest(scope=scope):
                (check,) = detect.detect(root, self.checks(
                    {"id": "py-a-001", "method": "ruff", "ref": "E722", "scope": scope}))["checks"]
                self.assertEqual((check["out_of_scope"], check["hits"]), (0, 2))

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_scope_is_per_check_when_two_checks_share_one_tool_run(self):
        root = self.repo({"src/a.py": "x\n", "scripts/b.py": "x\n"})
        self.shim("ruff", [self.ruff_item(root, "src/a.py", "E722", 1), self.ruff_item(root, "scripts/b.py", "E722", 1)])
        result = detect.detect(root, self.checks(
            {"id": "py-a-001", "method": "ruff", "ref": "E722", "scope": {"exclude": ["scripts/**"]}},
            {"id": "py-b-001", "method": "ruff", "ref": "E722"}))
        self.assertEqual({c["id"]: (c["hits"], c["out_of_scope"]) for c in result["checks"]},
                         {"py-a-001": (1, 1), "py-b-001": (2, 0)})

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_counts_add_up(self):
        root = self.repo({"src/a.py": "x\n", "tests/t.py": "x\n", "gen/g.py": "# @generated\n", "docs/d.py": "x\n"})
        self.ruff(root, ("src/a.py", 1), ("src/a.py", 2), ("tests/t.py", 1), ("gen/g.py", 1), ("docs/d.py", 1))
        (check,) = detect.detect(root, self.checks(
            {"id": "py-a-001", "method": "ruff", "ref": "E722", "scope": {"exclude": ["docs/**"]}}))["checks"]
        self.assertEqual(check["diagnostics"], check["out_of_scope"] + sum(check["excluded"].values()) + check["hits"])
        self.assertEqual((check["out_of_scope"], check["excluded"], check["hits"]), (1, {"generated": 1, "test": 1}, 2))

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_counter_example_outside_the_scope_does_not_count(self):
        root = self.repo({"src/a.py": "x\n", "types/ok.py": "x\n"})
        self.ruff(root, ("src/a.py", 1))
        self.shim("ast-grep", [{"file": "types/ok.py", "range": {"start": {"line": 0}}, "ruleId": "g"}], code=1)
        (check,) = detect.detect(root, self.checks(
            {"id": "py-a-001", "method": "ruff", "ref": "E722", "counter": "good.yml", "scope": {"exclude": ["types/**"]}}))["checks"]
        self.assertIsNone(check["counter_example"])

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_scope_that_is_not_a_list_of_globs_is_refused_with_a_message(self):
        good = "- id: py-a-001\n  severity: high\n  detection:\n    method: ruff\n    ref: E722\n"
        cases = {
            "scope must be a mapping": "  scope: nope\n",
            "scope.paths must be a list": "  scope:\n    paths: \"**/*.py\"\n",
            "scope.exclude must be a list": "  scope:\n    exclude:\n      - 3\n",
        }
        for needle, scope in cases.items():
            with self.subTest(needle):
                path = self.scratch / "bad.yaml"
                path.write_text(good + scope)
                with self.assertRaises(SystemExit) as raised:
                    detect.load_checks([str(path)])
                self.assertIn(needle, str(raised.exception))


class TestTargeting(DetectCase):
    """A check whose scope.paths all name test files counts test files as its hits."""
    TEST_SCOPE = {"paths": ["**/test_*.py", "**/*_test.py"]}

    def ruff(self, root, *sites):
        self.shim("ruff", [self.ruff_item(root, path, "E722", line) for path, line in sites])

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_which_scopes_target_tests(self):
        cases = [
            (["**/test_*.py", "**/*_test.py"], True),
            (["**/*.test.*", "**/*.spec.*", "**/__tests__/**", "**/test/**", "**/tests/**"], True),
            (["tests/", "./spec/**"], True),
            (["**/conftest.py"], True),
            (["**/*.py"], False),
            (["**/*.py", "**/test_*.py"], False),  # mixed: not about tests only
            (["src/**"], False),
            (["**/fixtures/**"], False),  # a fixture is not a test file
            ([], False),
        ]
        for paths, expected in cases:
            with self.subTest(paths=paths):
                self.assertIs(detect.targets_tests({"paths": paths, "exclude": []}), expected)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_the_catalogs_test_checks_are_exactly_the_ones_aimed_at_tests(self):
        catalogs = [str(SKILL / "assets" / "catalog" / name) for name in ("python.yaml", "typescript.yaml")]
        targeted = {check["id"] for check in detect.load_checks(catalogs) if check["targets_tests"]}
        self.assertEqual(targeted, {"py-test-001", "py-test-002", "py-test-003", "ts-test-001", "ts-test-002"})

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_test_only_check_gets_hits_from_test_files(self):
        root = self.repo({"tests/test_a.py": "x\n", "pkg/b_test.py": "x\n", "src/app.py": "x\n"})
        self.ruff(root, ("tests/test_a.py", 3), ("pkg/b_test.py", 5), ("src/app.py", 1))
        checks = self.checks({"id": "py-test-001", "severity": "high", "method": "ruff", "ref": "E722", "scope": self.TEST_SCOPE})
        (check,) = detect.detect(root, checks)["checks"]
        self.assertEqual((check["hits"], check["out_of_scope"], check["excluded"]), (2, 1, {}))
        self.assertTrue(check["targets_tests"])
        self.assertEqual(check["sites"], [{"file": "pkg/b_test.py", "line": 5}, {"file": "tests/test_a.py", "line": 3}])

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_other_checks_still_exclude_test_files(self):
        root = self.repo({"tests/test_a.py": "x\n", "src/app.py": "x\n"})
        self.ruff(root, ("tests/test_a.py", 3), ("src/app.py", 1))
        (check,) = detect.detect(root, self.checks(
            {"id": "py-a-001", "method": "ruff", "ref": "E722", "scope": {"paths": ["**/*.py"]}}))["checks"]
        self.assertEqual((check["hits"], check["excluded"], check["targets_tests"]), (1, {"test": 1}, False))

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_test_only_checks_still_skip_vendored_generated_and_fixture_files(self):
        root = self.repo({
            "tests/test_a.py": "x\n", "tests/fixtures/test_f.py": "x\n", "vendor/test_v.py": "x\n",
            "tests/generated/test_g.py": "x\n",
        })
        self.ruff(root, ("tests/test_a.py", 1), ("tests/fixtures/test_f.py", 1), ("vendor/test_v.py", 1), ("tests/generated/test_g.py", 2))
        (check,) = detect.detect(root, self.checks(
            {"id": "py-test-001", "method": "ruff", "ref": "E722", "scope": self.TEST_SCOPE}))["checks"]
        self.assertEqual((check["hits"], check["excluded"]), (1, {"fixture": 1, "generated": 1, "vendored": 1}))

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_counter_example_in_a_test_file_counts_for_a_test_only_check(self):
        root = self.repo({"tests/test_a.py": "x\n", "tests/test_ok.py": "x\n"})
        self.ruff(root, ("tests/test_a.py", 1))
        self.shim("ast-grep", [{"file": "tests/test_ok.py", "range": {"start": {"line": 6}}, "ruleId": "g"}], code=1)
        (check,) = detect.detect(root, self.checks(
            {"id": "py-test-001", "method": "ruff", "ref": "E722", "counter": "good.yml", "scope": self.TEST_SCOPE}))["checks"]
        self.assertEqual(check["counter_example"], {"file": "tests/test_ok.py", "line": 7})


class CatalogScopes(unittest.TestCase):
    """The shipped catalog's scopes, with the nested paths a root-anchored glob would miss."""
    CATALOGS = [str(SKILL / "assets" / "catalog" / name) for name in ("python.yaml", "typescript.yaml")]

    def scope(self, entry_id):
        (check,) = [c for c in detect.load_checks(self.CATALOGS) if c["id"] == entry_id]
        return check["scope"]

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_py_debug_001_leaves_out_scripts_examples_and_docs_at_any_depth(self):
        scope = self.scope("py-debug-001")
        for path in ("scripts/run.py", "pkg/scripts/b.py", "tools/scripts/g.py", "src/docs/f.py",
                     "src/examples/d.py", "examples/a.py", "docs/conf.py", "pkg/cli.py", "pkg/__main__.py"):
            with self.subTest(path=path):
                self.assertFalse(detect.in_scope(scope, path))
        for path in ("src/app.py", "pkg/scripting.py", "pkg/script/a.py", "src/documents/a.py"):
            with self.subTest(path=path):
                self.assertTrue(detect.in_scope(scope, path))

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_ts_type_001_leaves_out_every_declaration_file_suffix(self):
        scope = self.scope("ts-type-001")
        for path in ("types/a.d.ts", "types/a.d.mts", "types/a.d.cts", "a.d.cts", "pkg/deep/a.d.mts",
                     "src/a.test.ts", "src/__tests__/a.ts", "pkg/test/a.ts"):
            with self.subTest(path=path):
                self.assertFalse(detect.in_scope(scope, path))
        for path in ("src/a.ts", "src/a.tsx", "src/a.mts", "src/a.cts", "src/d.ts.ts"):
            with self.subTest(path=path):
                self.assertTrue(detect.in_scope(scope, path))

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_no_enforced_entry_has_a_scope_its_check_command_cannot_carry(self):
        """The command in the ledger guide runs a tool over the whole repository, so an enforced
        entry must not exclude anything or aim at tests only; such an entry is instructed."""
        enforced = [(c["id"], c["scope"]) for c in detect.load_checks(self.CATALOGS)
                    if c["id"] in self.enforced_ids()]
        self.assertTrue(enforced)
        for entry_id, scope in enforced:
            with self.subTest(entry=entry_id):
                self.assertEqual(scope["exclude"], [])
                self.assertFalse(detect.targets_tests(scope))

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_no_enforced_ast_grep_entry_is_run_in_more_languages_than_its_repo_copy_scans(self):
        """The repo copy of an ast-grep rule runs in the rule file's own language, while detect runs the
        rule once per ast-grep language the scope reaches (TypeScript, Tsx and JavaScript for a TypeScript
        rule), so an enforced entry must not make detect reach beyond the one declared language."""
        enforced = [c for c in detect.load_checks(self.CATALOGS)
                    if c["id"] in self.enforced_ids() and c["tool"] == "ast-grep"]
        for check in enforced:
            with self.subTest(entry=check["id"]):
                _, declared = detect.rule_text_and_language(check["rule_file"])
                self.assertIn(detect.ast_grep_languages(check["scope"], declared), ([], [declared]))

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_that_language_check_fails_for_a_typescript_rule_whose_scope_reaches_more(self):
        both = {"paths": [], "exclude": [], "languages": ["typescript", "javascript"]}
        self.assertEqual(detect.ast_grep_languages(both, "TypeScript"), ["JavaScript", "Tsx", "TypeScript"])
        self.assertNotIn(detect.ast_grep_languages(both, "TypeScript"), ([], ["TypeScript"]))
        typescript_only = {"paths": [], "exclude": [], "languages": ["typescript"]}
        self.assertEqual(detect.ast_grep_languages(typescript_only, "TypeScript"), ["Tsx", "TypeScript"])

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_the_eight_typescript_entries_that_were_demoted_are_instructed(self):
        enforced = self.enforced_ids()
        for entry_id in ("ts-err-001", "ts-err-002", "ts-type-004", "ts-dead-002", "ts-dbg-001",
                         "ts-sec-001", "ts-sec-002", "ts-sec-003"):
            with self.subTest(entry=entry_id):
                self.assertNotIn(entry_id, enforced)

    def enforced_ids(self):
        found = set()
        for path in self.CATALOGS:
            items = detect.miniyaml.loads(Path(path).read_text(encoding="utf-8"))
            items = items["entries"] if isinstance(items, dict) else items
            found |= {item["id"] for item in items if item["tier"] == "enforced"}
        return found


if __name__ == "__main__":
    unittest.main()
