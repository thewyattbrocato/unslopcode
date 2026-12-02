"""detect.py runs an ast-grep rule once per language of the suffixes the check covers, so
.tsx, .jsx, .mjs and .cjs files are scanned, not only the files of the rule's own language.
The shim tests need no tool; the real-tool tests skip when ast-grep is not on PATH."""
import itertools
import re
import shutil
import sys
import unittest
from pathlib import Path
from unittest import mock

from gitrepo import RepoCase
from helpers import SKILL
from test_detect import DetectCase
import toolskip
import detect
import miniyaml

CATALOG = SKILL / "assets" / "catalog"
MARKER = re.compile(r"(//|/\*).*\bHIT\b")
BOTH = {"languages": ["typescript", "javascript"], "paths": ["**/*.ts", "**/*.js"]}


class Mapping(DetectCase):
    def rule(self, language="TypeScript"):
        text = f"id: r\nlanguage: {language}\nrule:\n  kind: debugger_statement\n"
        (self.scratch / "rule.yml").write_text(text)
        return text

    def runs(self):
        """(language, used the rule file as written) for each ast-grep call, in order."""
        found = []
        for argv in self.argv_log("ast-grep"):
            if argv[1] == "--rule":
                found.append((detect.rule_text_and_language(argv[2])[1], True))
            else:
                found.append((detect.RULE_LANGUAGE.search(argv[2]).group(1), False))
        return found

    def run_detect(self, scope, **extra):
        root = self.repo({"src/a.ts": "x\n"})
        self.shim("ast-grep", [], code=1)
        checks = self.checks({"id": "ts-a-001", "method": "ast-grep", "ref": "rule.yml", "scope": scope, **extra})
        self.rule()
        return detect.detect(root, checks)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_typescript_and_javascript_run_the_rule_in_all_three_languages(self):
        result = self.run_detect(BOTH)
        self.assertEqual(result["checks"][0]["hits"], 0)
        self.assertEqual(sorted(self.runs()), [("JavaScript", False), ("Tsx", False), ("TypeScript", True)])

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_trailing_yaml_comment_on_the_language_line_is_read(self):
        for line in ("language: TypeScript # comment", "language: 'TypeScript'  # a # b", "language: TypeScript   "):
            with self.subTest(line=line):
                (self.bin / "ast-grep.argv").unlink(missing_ok=True)
                root = self.repo({"src/a.ts": "x\n"})
                self.shim("ast-grep", [], code=1)
                checks = self.checks({"id": "ts-a-001", "method": "ast-grep", "ref": "rule.yml", "scope": BOTH})
                (self.scratch / "rule.yml").write_text(f"id: r\n{line}\nrule:\n  kind: debugger_statement\n")
                detect.detect(root, checks)
                self.assertEqual(sorted(self.runs()), [("JavaScript", False), ("Tsx", False), ("TypeScript", True)])

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_language_in_a_value_or_after_a_hash_without_a_space_is_not_a_language_line(self):
        self.assertIsNone(detect.RULE_LANGUAGE.search("language: TypeScript#not-a-comment\n"))
        self.assertIsNone(detect.RULE_LANGUAGE.search("  language: TypeScript\n"))

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_typescript_only_check_never_runs_as_javascript(self):
        self.run_detect({"languages": ["typescript"], "paths": ["**/*.ts", "**/*.tsx"]})
        self.assertEqual(sorted(self.runs()), [("Tsx", False), ("TypeScript", True)])

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_javascript_only_check_with_a_typescript_rule_file_swaps_the_language(self):
        self.run_detect({"languages": ["javascript"], "paths": ["**/*.js"]})
        self.assertEqual(self.runs(), [("JavaScript", False)])

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_the_swapped_rule_differs_from_the_rule_file_only_in_its_language_line(self):
        self.run_detect(BOTH)
        original = self.rule()
        swapped = [argv[2] for argv in self.argv_log("ast-grep") if argv[1] == "--inline-rules"]
        self.assertEqual(len(swapped), 2)
        for text in swapped:
            language = detect.RULE_LANGUAGE.search(text).group(1)
            self.assertEqual(text, original.replace("language: TypeScript", f"language: {language}"))

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_without_scope_languages_the_rule_file_runs_as_written(self):
        for scope in (None, {"paths": ["**/*.ts"]}):
            with self.subTest(scope=scope):
                (self.bin / "ast-grep.argv").unlink(missing_ok=True)
                self.run_detect(scope)
                self.assertEqual(self.runs(), [("TypeScript", True)])

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_python_rule_runs_as_written(self):
        root = self.repo({"src/a.py": "x\n"})
        self.shim("ast-grep", [], code=1)
        checks = self.checks({"id": "py-a-001", "method": "ast-grep", "ref": "rule.yml",
                              "scope": {"languages": ["python"], "paths": ["**/*.py"]}})
        self.rule("Python")
        detect.detect(root, checks)
        self.assertEqual(self.runs(), [("Python", True)])

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_the_counter_rule_is_mapped_the_same_way(self):
        root = self.repo({"src/a.ts": "x\n"})
        self.shim("ast-grep", [], code=1)
        checks = self.checks({"id": "ts-a-001", "method": "ast-grep", "ref": "rule.yml", "counter": "good.yml", "scope": BOTH})
        self.rule()
        (self.scratch / "good.yml").write_text("id: g\nlanguage: TypeScript\nrule:\n  kind: debugger_statement\n")
        detect.detect(root, checks)
        counter_runs = [argv for argv in self.argv_log("ast-grep") if "good.yml" in " ".join(argv) or "id: g" in " ".join(argv)]
        self.assertEqual(len(counter_runs), 3)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_failing_language_run_skips_the_check_and_names_the_language(self):
        root = self.repo({"src/a.ts": "x\n"})
        self.shim("ast-grep", "oops", code=2)
        checks = self.checks({"id": "ts-a-001", "method": "ast-grep", "ref": "rule.yml", "scope": BOTH})
        self.rule()
        result = detect.detect(root, checks)
        self.assertEqual(result["checks"], [])
        self.assertRegex(result["skipped"][0]["reason"], r"rule run as \w+")


LANGUAGE_SHIM = """#!{python}
import json, re, sys
if sys.argv[1:] == ["--version"]:
    print("ast-grep 1.0.0")
    sys.exit(0)
inline = re.search(r"^language: (\\w+)", sys.argv[3], re.M) if sys.argv[2] == "--inline-rules" else None
language = inline.group(1) if inline else "TypeScript"
if language in {broken!r}:
    sys.stderr.write("Error: Cannot parse rule\\n" + "Kind `type_assertion` is invalid.\\n")
    sys.exit({code})
hit = [{{"file": "src/a.ts", "ruleId": "r", "range": {{"start": {{"line": 4}}}}}}] if language == "TypeScript" else []
sys.stdout.write(json.dumps(hit))
sys.exit(1 if hit else 0)
"""


class CompileFailures(DetectCase):
    """A run for a language the rule does not compile in is skipped only when the check's paths never reach it."""

    def run_detect(self, paths, broken, code=8):
        root = self.repo({"src/a.ts": "x\n"})
        shim = self.bin / "ast-grep"
        shim.write_text(LANGUAGE_SHIM.format(python=sys.executable, broken=set(broken), code=code))
        shim.chmod(0o755)
        checks = self.checks({"id": "ts-a-001", "method": "ast-grep", "ref": "rule.yml",
                              "scope": {"languages": ["typescript", "javascript"], "paths": paths}})
        (self.scratch / "rule.yml").write_text("id: r\nlanguage: TypeScript\nrule:\n  kind: debugger_statement\n")
        return detect.detect(root, checks)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_compile_failure_in_a_language_the_paths_cannot_reach_is_skipped(self):
        result = self.run_detect(["**/*.ts", "**/*.mts"], ["Tsx", "JavaScript"])
        self.assertEqual(result["tools"]["ast-grep"]["status"], "ok")
        self.assertEqual(result["skipped"], [])
        self.assertEqual([(c["id"], c["hits"]) for c in result["checks"]], [("ts-a-001", 1)])

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_compile_failure_in_a_language_the_paths_reach_still_fails(self):
        result = self.run_detect(["**/*.ts", "**/*.tsx"], ["Tsx"])
        self.assertEqual(result["tools"]["ast-grep"]["status"], "failed")
        self.assertEqual(result["checks"], [])
        self.assertRegex(result["skipped"][0]["reason"], r"exited 8.*rule run as Tsx")

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_check_without_paths_reaches_every_language_and_still_fails(self):
        result = self.run_detect([], ["JavaScript"])
        self.assertEqual(result["checks"], [])
        self.assertRegex(result["skipped"][0]["reason"], r"rule run as JavaScript")

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_failure_of_the_rules_own_language_is_never_skipped(self):
        result = self.run_detect(["**/*.js"], ["TypeScript"])
        self.assertEqual(result["checks"], [])
        self.assertRegex(result["skipped"][0]["reason"], r"exited 8.*rule run as TypeScript")

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_only_a_rule_compile_error_is_tolerated_not_other_exit_codes(self):
        result = self.run_detect(["**/*.ts"], ["Tsx"], code=2)
        self.assertEqual(result["checks"], [])
        self.assertRegex(result["skipped"][0]["reason"], r"exited 2.*rule run as Tsx")


class Reach(unittest.TestCase):
    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_which_languages_a_paths_list_can_reach(self):
        cases = [
            (["**/*.ts", "**/*.mts", "**/*.cts"], {"TypeScript"}),
            (["**/*.ts", "**/*.tsx"], {"TypeScript", "Tsx"}),
            (["**/*.ts", "**/*.js"], {"TypeScript", "JavaScript"}),
            (["**/*.jsx", "src/**/y.mjs"], {"JavaScript"}),
            (["*.tsx"], {"Tsx"}),
            (["**/*.test.*", "**/__tests__/**"], {"TypeScript", "Tsx", "JavaScript"}),
            (["**/*.ts?"], {"Tsx"}),
            (["**/test_*.py"], set()),
            ([], {"TypeScript", "Tsx", "JavaScript"}),
        ]
        for paths, expected in cases:
            with self.subTest(paths=paths):
                reached = {language for language in ("TypeScript", "Tsx", "JavaScript")
                           if detect.paths_reach_language({"paths": paths}, language)}
                self.assertEqual(reached, expected)


# (glob, ast-grep language, can a file of that language match it, a path that does). The first group
# is globs a wildcard-before-the-suffix check used to call unreachable though a file can match.
TS, TSX, JS = "TypeScript", "Tsx", "JavaScript"
REACH = [
    ("**/*.?s", TS, True, "src/x.ts"), ("**/*.?s", JS, True, "src/x.js"), ("**/*.?s", TSX, False, None),
    ("**/*ts", TS, True, "src/x.mts"), ("**/*ts", TSX, False, None), ("**/*ts", JS, False, None),
    ("**/*s", TS, True, "src/x.ts"), ("**/*s", JS, True, "src/x.cjs"), ("**/*s", TSX, False, None),
    ("**/*x", TSX, True, "src/x.tsx"), ("**/*x", JS, True, "src/x.jsx"), ("**/*x", TS, False, None),
    ("**/*sx", TSX, True, "src/x.tsx"), ("**/*sx", JS, True, "src/x.jsx"), ("**/*sx", TS, False, None),
    ("**/*.*s", TS, True, "src/x.ts"), ("**/*.*s", JS, True, "src/x.mjs"), ("**/*.*s", TSX, False, None),
    ("**/*.?sx", TSX, True, "src/x.tsx"), ("**/*.?sx", JS, True, "src/x.jsx"), ("**/*.?sx", TS, False, None),
    ("**/*.t?x", TSX, True, "src/x.tsx"), ("**/*.t?x", JS, False, None), ("**/*.t?x", TS, False, None),
    ("**/??.ts", TS, True, "src/ab.ts"), ("**/??.ts", TSX, False, None), ("**/??.ts", JS, False, None),
    ("**/*.?js", JS, True, "src/x.mjs"), ("**/*.?js", TS, False, None), ("**/*.?js", TSX, False, None),
    # globs the older check also decided correctly
    ("**/*.ts", TS, True, "src/x.ts"), ("**/*.ts", TSX, False, None), ("**/*.ts", JS, False, None),
    ("**/*.tsx", TSX, True, "src/x.tsx"), ("**/*.tsx", TS, False, None),
    ("**/*.ts*", TS, True, "src/x.ts"), ("**/*.ts*", TSX, True, "src/x.tsx"), ("**/*.ts*", JS, True, "src/x.ts.js"),
    ("**/*.ts?", TSX, True, "src/x.tsx"), ("**/*.ts?", TS, False, None), ("**/*.ts?", JS, False, None),
    ("**/*.d.ts", TS, True, "types/a.d.ts"), ("**/*.d.ts", TSX, False, None),
    ("**/*.mts", TS, True, "src/x.mts"), ("**/*.cts", TS, True, "src/x.cts"), ("**/*.cjs", JS, True, "src/x.cjs"),
    ("**/*.test.*", TS, True, "src/a.test.ts"), ("**/*.test.*", TSX, True, "src/a.test.tsx"),
    ("**/*.test.*", JS, True, "src/a.test.js"),
    ("**/*Component.tsx", TSX, True, "src/Component.tsx"), ("**/*Component.tsx", TS, False, None),
    ("**/*.tsx.ts", TS, True, "src/x.tsx.ts"), ("**/*.tsx.ts", TSX, False, None),
    ("**/*.t*", JS, True, "src/x.t.js"), ("**/x.*", TSX, True, "src/x.tsx"), ("**/x.ts", JS, False, None),
    ("src/**", TS, True, "src/a/b.ts"), ("**/tests/**", JS, True, "tests/a.js"), ("**/*.ts/", TSX, True, "a.ts/b.tsx"),
    ("/**/x.ts", TS, True, "a/x.ts"), ("/**/x.ts", TSX, False, None), ("a/**/b/*.ts", TS, True, "a/x/b/c.ts"),
    ("a/**/b/*.ts", JS, False, None), ("*.tsx", TSX, True, "x.tsx"), ("*.tsx", TS, False, None),
    # no character classes or braces: these are literal characters, so no suffix can match
    ("**/*.[jt]s", TS, False, None), ("**/*.[jt]s", JS, False, None),
    ("**/*.{ts,tsx}", TS, False, None), ("**/*.{ts,tsx}", TSX, False, None),
]


class ReachTable(unittest.TestCase):
    def suffixes(self, language):
        return [suffix for suffix, name in detect.AST_GREP_LANGUAGE.items() if name == language]

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_every_row_has_the_real_answer(self):
        for pattern, language, expected, _ in REACH:
            with self.subTest(pattern=pattern, language=language):
                self.assertIs(detect.paths_reach_language({"paths": [pattern]}, language), expected)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_reaching_row_names_a_path_that_glob_match_accepts(self):
        for pattern, language, expected, witness in REACH:
            if expected:
                with self.subTest(pattern=pattern, language=language, witness=witness):
                    self.assertTrue(detect.glob_match(pattern, witness))
                    self.assertTrue(witness.rstrip("/").endswith(tuple(self.suffixes(language))) or pattern.endswith("/")
                                    or pattern.endswith("**"), witness)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_non_reaching_row_has_no_matching_name_among_all_short_ones(self):
        for pattern, language, expected, _ in REACH:
            if expected:
                continue
            with self.subTest(pattern=pattern, language=language):
                letters = sorted({char for char in pattern if char not in "*?/"} | set("".join(self.suffixes(language))) | {"x"})
                for length in range(1, 6):
                    for chars in itertools.product(letters, repeat=length):
                        name = "".join(chars)
                        if name.endswith(tuple(self.suffixes(language))):
                            for prefix in ("", "src/", "a/b/"):
                                self.assertFalse(detect.glob_match(pattern, prefix + name), prefix + name)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_glob_the_search_cannot_decide_counts_as_reaching(self):
        self.assertFalse(detect.paths_reach_language({"paths": ["**/*.ts"]}, TSX))
        with mock.patch.object(detect, "REACH_STATE_LIMIT", 1):
            self.assertTrue(detect.paths_reach_language({"paths": ["**/*.ts"]}, TSX))
            self.assertTrue(detect.paths_reach_language({"paths": ["**/*.tsx"]}, TS))


class FailClosed(DetectCase):
    def run_detect(self, paths):
        root = self.repo({"src/a.ts": "x\n"})
        shim = self.bin / "ast-grep"
        shim.write_text(LANGUAGE_SHIM.format(python=sys.executable, broken={"Tsx"}, code=8))
        shim.chmod(0o755)
        checks = self.checks({"id": "ts-a-001", "method": "ast-grep", "ref": "rule.yml",
                              "scope": {"languages": ["typescript", "javascript"], "paths": paths}})
        (self.scratch / "rule.yml").write_text("id: r\nlanguage: TypeScript\nrule:\n  kind: debugger_statement\n")
        return detect.detect(root, checks)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_glob_with_a_wildcard_before_the_suffix_does_not_hide_a_compile_failure(self):
        for pattern in ("**/*sx", "**/*.?sx", "**/*.t?x", "**/*x"):
            with self.subTest(pattern=pattern):
                result = self.run_detect([pattern])
                self.assertEqual(result["checks"], [])
                self.assertRegex(result["skipped"][0]["reason"], r"exited 8.*rule run as Tsx")

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_an_undecided_glob_does_not_hide_a_compile_failure_either(self):
        with mock.patch.object(detect, "REACH_STATE_LIMIT", 1):
            result = self.run_detect(["**/*.ts", "**/*.mts"])
        self.assertEqual(result["checks"], [])
        self.assertRegex(result["skipped"][0]["reason"], r"rule run as Tsx")


@toolskip.skip_unless_on_path("ast-grep")
class RealAstGrep(RepoCase):
    """Real ast-grep on temporary repositories, through detect.py's own runner."""

    @staticmethod
    def catalog_check(check_id):
        (check,) = [c for c in detect.load_checks([str(CATALOG / "typescript.yaml")]) if c["id"] == check_id]
        return check

    def scan(self, root, check_id):
        check = self.catalog_check(check_id)
        found = detect.ast_grep_scan(shutil.which("ast-grep"), root, check["rule_file"], None, 120, check["scope"])
        return sorted(path for path, _, _ in found if detect.in_scope(check["scope"], path))

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_every_javascript_and_typescript_suffix_is_scanned(self):
        suffixes = [".ts", ".tsx", ".mts", ".cts", ".js", ".jsx", ".mjs", ".cjs"]
        root = self.repo({f"src/a{suffix}": "function f() {\n  debugger;\n}\n" for suffix in suffixes})
        self.assertEqual(self.scan(root, "ts-dbg-001"), sorted(f"src/a{suffix}" for suffix in suffixes))

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_tsx_and_jsx_markup_parses_in_its_own_grammar(self):
        markup = "const view = <div>hi</div>;\ndebugger;\n"
        root = self.repo({"src/view.tsx": markup, "src/view.jsx": markup})
        self.assertEqual(self.scan(root, "ts-dbg-001"), ["src/view.jsx", "src/view.tsx"])

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_typescript_only_rule_scans_ts_and_tsx_but_not_javascript(self):
        root = self.repo({"src/a.ts": "let x: any = 1;\n", "src/b.tsx": "let x: any = 1;\n", "src/c.js": "let x: any = 1;\n"})
        self.assertEqual(self.scan(root, "ts-type-001"), ["src/a.ts", "src/b.tsx"])

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_an_empty_catch_in_a_module_javascript_file_is_found(self):
        root = self.repo({"src/a.mjs": "try { f(); } catch (e) {}\n", "src/b.cjs": "try { f(); } catch (e) {}\n"})
        self.assertEqual(self.scan(root, "ts-err-001"), ["src/a.mjs", "src/b.cjs"])

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_detect_counts_tsx_hits_and_applies_the_catalog_scope(self):
        root = self.repo({"src/a.tsx": "let x: any = 1;\n", "types/b.d.ts": "let x: any = 1;\n", "src/c.test.ts": "let x: any = 1;\n"})
        (check,) = detect.detect(root, [self.catalog_check("ts-type-001")])["checks"]
        self.assertEqual((check["hits"], check["out_of_scope"], check["diagnostics"]), (1, 2, 3))
        self.assertEqual(check["sites"], [{"file": "src/a.tsx", "line": 1}])

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_an_angle_bracket_rule_runs_in_a_typescript_only_repository(self):
        root = self.repo({"src/app.ts": "interface C { a: string }\nexport const c = <C>{};\nexport const d = {} as C;\n"})
        result = detect.detect(root, [self.catalog_check("ts-type-007")])
        self.assertEqual(result["tools"]["ast-grep"]["status"], "ok")
        self.assertEqual(result["skipped"], [])
        (check,) = result["checks"]
        self.assertEqual(sorted(site["line"] for site in check["sites"]), [2, 3])

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_rule_whose_paths_reach_tsx_still_scans_tsx_files(self):
        root = self.repo({"src/app.ts": "export const a = JSON.parse(t);\n", "src/view.tsx": "export const b = JSON.parse(t);\n"})
        result = detect.detect(root, [self.catalog_check("ts-type-006")])
        self.assertEqual(result["tools"]["ast-grep"]["status"], "ok")
        (check,) = result["checks"]
        self.assertEqual(check["hits"], 2)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_rule_that_cannot_compile_for_a_language_its_paths_reach_fails(self):
        root = self.repo({"src/app.ts": "export const d = {} as C;\n"})
        check = self.catalog_check("ts-type-007")
        check["scope"] = {**check["scope"], "paths": [*check["scope"]["paths"], "**/*.tsx"]}
        result = detect.detect(root, [check])
        self.assertEqual(result["tools"]["ast-grep"]["status"], "failed")
        self.assertEqual(result["checks"], [])
        self.assertRegex(result["skipped"][0]["reason"], r"type_assertion.*rule run as Tsx")

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_every_ast_grep_catalog_entry_compiles_for_each_language_its_paths_reach(self):
        root = self.repo({"src/a.ts": "export const x = 1;\n", "src/a.py": "x = 1\n"})
        exe = shutil.which("ast-grep")
        for catalog in sorted(CATALOG.glob("*.yaml")):
            entries = miniyaml.loads(catalog.read_text(encoding="utf-8"))
            entries = entries["entries"] if isinstance(entries, dict) else entries
            for number, entry in enumerate(entries, 1):
                if entry["detection"]["method"] != "ast-grep":
                    continue
                check = detect.parse_check(entry, catalog, number)
                for rule_file in filter(None, (check["rule_file"], check["counter_file"])):
                    with self.subTest(check["id"], rule=Path(rule_file).name):
                        declared = detect.rule_text_and_language(rule_file)[1]
                        for language in detect.ast_grep_languages(check["scope"], declared) or [declared]:
                            if language != declared and not detect.paths_reach_language(check["scope"], language):
                                continue
                            # a rule that does not compile here raises ToolFailure: only an unreachable language is waved through
                            detect.ast_grep_scan(exe, root, rule_file, None, 120, check["scope"])

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_detect_finds_exactly_the_marked_lines_of_every_catalog_fixture(self):
        entries = miniyaml.loads((CATALOG / "typescript.yaml").read_text(encoding="utf-8"))
        for entry in entries:
            if entry["detection"]["method"] != "ast-grep":
                continue
            check = self.catalog_check(entry["id"])
            folder = CATALOG / entry["detection"]["tests"]
            place = "test" if check["targets_tests"] else "src"
            files, expected = {}, set()
            for fixture in sorted(folder.iterdir()):
                if not fixture.is_file() or not fixture.name.startswith(("match", "nomatch")):
                    continue  # drops/ and applies.json belong to listcheck, not to this match/nomatch check
                relative = f"{place}/{fixture.name}"
                files[relative] = fixture.read_text(encoding="utf-8")
                expected |= {(relative, number) for number, line in enumerate(files[relative].splitlines(), 1)
                             if MARKER.search(line)}
            with self.subTest(entry["id"]):
                root = self.repo(files)
                found = detect.ast_grep_scan(shutil.which("ast-grep"), root, check["rule_file"], None, 120, check["scope"])
                got = {(path, line) for path, line, _ in found if detect.in_scope(check["scope"], path)}
                self.assertEqual(got, expected)


if __name__ == "__main__":
    unittest.main()
