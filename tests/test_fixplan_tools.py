"""eslint and ast-grep plans: which fixes count as safe, and what the plan refuses to run.

Shim cases print the JSON the pinned tools print, so they need no tool. The real-tool cases are skipped without
eslint or ast-grep on PATH.
"""
# Assisted-by: Claude Code (agent worker), approved by the project owner
import os
import stat
import unittest
from pathlib import Path

from fixplan_support import FixCase, have, hash_tree, oracle_plan, plan_batches

ESLINT_CONFIG = "module.exports = [{ files: ['**/*.js'], rules: {} }];\n"
MANIFEST = '{"name": "x", "scripts": {"test": "jest"}}\n'
PYTEST = "[project]\nname = 'x'\nversion = '1'\n"


def eslint_report(root, path, *messages):
    return [{"filePath": os.path.join(root, path), "messages": list(messages), "errorCount": len(messages)}]


def message(rule, line, fix=None, suggestions=None):
    found = {"ruleId": rule, "severity": 2, "message": "m", "line": line, "column": 1, "endLine": line, "endColumn": 5}
    if fix:
        found["fix"] = fix
    if suggestions:
        found["suggestions"] = suggestions
    return found


class EslintShim(FixCase):
    FILES = {"eslint.config.js": ESLINT_CONFIG, "package.json": MANIFEST, "src/a.js": "var a = 1;\nvar b = 2;\nsetTimeout(function () {}, 1);\n",
             "tests/a.test.js": "const a = require('../src/a');\n"}

    def plan(self, messages, ref, *args, fix=None, allow=True, files=None):
        root = self.repo(files or self.FILES)
        self.shim("eslint", eslint_report(root, "src/a.js", *messages))
        checks = self.checks_file({"id": "rule-x-001", "method": "eslint", "ref": ref, "fix": fix})
        extra = ["--allow-repo-code"] if allow else []
        code, out, err, plan = self.run_plan(root, *extra, *args, checks=checks)
        return root, code, out, err, plan

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_rule_on_the_safe_list_is_batched_and_one_that_is_not_stays_manual(self):
        fix = {"range": [0, 3], "text": "let"}
        messages = [message("no-var", 1, fix), message("no-var", 2, {"range": [11, 14], "text": "let"}),
                    message("prefer-arrow-callback", 3, {"range": [28, 40], "text": "() => {}"})]
        root, code, out, err, plan = self.plan(messages, "no-var,prefer-arrow-callback")
        self.assertEqual(code, 0, err)
        self.assertEqual(plan_batches(plan), [[("src/a.js", 1), ("src/a.js", 2)]])
        (manual,) = plan["manual"]
        self.assertEqual((manual["file"], manual["line"]), ("src/a.js", 3))
        self.assertIn("safe-fix list", manual["why"])

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_fix_that_only_inserts_text_is_manual_even_for_a_rule_on_the_safe_list(self):
        """Oracle: a hunk with no old line is refused at apply time (see the reference), so an eslint fix whose range is empty is never batched."""
        messages = [message("no-var", 1, {"range": [0, 3], "text": "let"}), message("no-var", 2, {"range": [11, 11], "text": "\n"})]
        root, code, out, err, plan = self.plan(messages, "no-var")
        self.assertEqual(plan["batches"], [])  # the tool, run on src/a.js, would insert as well, so the file's other site is manual too
        manual = {s["line"]: s["why"] for s in plan["manual"]}
        self.assertEqual(sorted(manual), [1, 2])
        self.assertIn("only inserts text", manual[2])
        self.assertIn("also apply", manual[1])

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_every_rule_on_the_safe_list_is_batched(self):
        for rule in ("no-extra-boolean-cast", "no-useless-rename", "no-var", "prefer-const"):
            with self.subTest(rule):
                root, code, out, err, plan = self.plan([message(rule, 1, {"range": [0, 3], "text": "x"})], rule)
                self.assertEqual(len(plan["batches"]), 1)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_the_catalog_can_mark_a_rules_fixes_safe_and_nothing_else_can(self):
        fix = {"range": [28, 40], "text": "() => {}"}
        root, code, out, err, plan = self.plan([message("prefer-arrow-callback", 3, fix)], "prefer-arrow-callback", fix="safe")
        self.assertEqual(len(plan["batches"]), 1)
        self.assertIn("catalog marks", plan["batches"][0]["sites"][0]["why"])

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_suggestion_is_not_a_fix_even_for_a_rule_on_the_safe_list(self):
        suggestion = [{"desc": "d", "messageId": "m", "fix": {"range": [0, 3], "text": "let"}}]
        root, code, out, err, plan = self.plan([message("no-var", 1, None, suggestion), message("no-var", 2)], "no-var")
        self.assertEqual(plan["batches"], [])
        self.assertEqual(sorted(s["why"] for s in plan["manual"]),
                         ["eslint offers no fix for this site", "eslint offers only a suggestion, which can change behaviour"])

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_the_size_of_an_eslint_fix_is_read_from_its_range_in_utf16_units(self):
        text = "// \U0001F600 é\nvar a = 1;\nvar b = 2;\n"  # an astral character counts as two units
        start = len("// \U0001F600 é\n".encode("utf-16-le")) // 2
        fix = {"range": [start, start + 3], "text": "let"}
        files = dict(self.FILES, **{"src/a.js": text})
        root, code, out, err, plan = self.plan([message("no-var", 2, fix)], "no-var", files=files)
        (site,) = plan["batches"][0]["sites"]
        self.assertEqual(site["changed_lines"], 2)  # line 2 touched, one line added
        self.assertEqual(site["file"], "src/a.js")

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_without_allow_repo_code_eslint_is_not_run_and_nothing_is_planned(self):
        root, code, out, err, plan = self.plan([message("no-var", 1, {"range": [0, 3], "text": "let"})], "no-var", allow=False)
        self.assertEqual(code, 3)
        self.assertIsNone(plan)
        self.assertIn("--allow-repo-code", err)
        self.assertEqual(self.argv_log("eslint"), [])

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_eslint_is_taken_from_the_path_never_from_the_repository(self):
        root = self.repo(self.FILES)
        local = Path(root, "node_modules/.bin/eslint")
        local.parent.mkdir(parents=True)
        marker = self.scratch / "LOCAL-RAN"
        local.write_text(f"#!/bin/sh\ntouch {marker}\necho '[]'\n")
        local.chmod(local.stat().st_mode | stat.S_IXUSR)
        checks = self.checks_file({"id": "rule-x-001", "method": "eslint", "ref": "no-var"})
        code, out, err, plan = self.run_plan(root, "--allow-repo-code", checks=checks, exclusive=True)
        self.assertEqual(code, 3, err)
        self.assertIn("not on the PATH", err)
        self.assertFalse(marker.exists())

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_the_command_has_no_fix_flag_and_the_apply_command_is_recorded_not_run(self):
        fix = {"range": [0, 3], "text": "let"}
        root, code, out, err, plan = self.plan([message("no-var", 1, fix)], "no-var")
        (argv,) = self.argv_log("eslint")
        self.assertNotIn("--fix", argv)
        self.assertNotIn("--fix-dry-run", argv)
        self.assertIn("--no-cache", argv)
        apply = plan["batches"][0]["apply"]["argv"]
        self.assertEqual(apply[0], plan["tool"]["path"])
        self.assertEqual(apply[0], os.path.realpath(self.bin / "eslint"))
        self.assertEqual(apply[1], "--fix")
        self.assertEqual(apply[apply.index("--") + 1:], ["src/a.js"])


@unittest.skipUnless(have("eslint"), "eslint is not on PATH; real-tool runs skipped")
class RealEslint(FixCase):
    FILES = {
        "eslint.config.js": ESLINT_CONFIG, "package.json": MANIFEST,
        "src/old.js": "var a = 1;\nvar b = 2;\nconsole.log(a, b);\n",
        "src/mixed.js": "var c = 1;\nif (c == null) { run(); }\nsetTimeout(function () { run(); }, 1);\nconsole.log(d);\nvar d = 1;\n",
        "src/lone.js": "var e = 1;\n",
        "tests/old.test.js": "const old = require('../src/old');\n",
        "tests/mixed.test.js": "const mixed = require('../src/mixed');\n",
    }
    FACTS = [  # file, line, safe, tested, public, lines changed (the line touched plus the line added)
        ("src/old.js", 1, True, True, False, 2), ("src/old.js", 2, True, True, False, 2),
        ("src/mixed.js", 1, True, True, False, 2), ("src/mixed.js", 2, False, True, False, 0),
        ("src/mixed.js", 3, False, True, False, 0), ("src/mixed.js", 5, False, True, False, 0),
        ("src/lone.js", 1, True, False, False, 2),
    ]

    def plan(self, *args):
        root = self.repo(self.FILES)
        checks = self.checks_file({"id": "rule-x-001", "method": "eslint", "ref": "no-var,eqeqeq,prefer-arrow-callback"})
        code, out, err, plan = self.run_plan(root, "--allow-repo-code", *args, checks=checks, path_dirs=[])
        self.assertEqual(code, 0, err)
        return root, plan

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_the_plan_is_the_oracles_plan_on_real_eslint_output(self):
        root, plan = self.plan()
        facts = [dict(zip(("file", "line", "safe", "tested", "public", "lines"), row)) for row in self.FACTS]
        expected = oracle_plan(facts)
        self.assertEqual(plan_batches(plan), expected["batches"])
        self.assertEqual(sorted((s["file"], s["line"]) for s in plan["manual"]), expected["manual"])
        self.assertEqual(sorted((s["file"], s["line"]) for s in plan["one_at_a_time"]), expected["one_at_a_time"])

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_the_hostile_eslint_config_runs_only_when_allowed_and_the_tree_is_never_written(self):
        marker = self.scratch / "CONFIG-RAN"
        files = dict(self.FILES, **{"eslint.config.js": f"require('fs').writeFileSync({str(marker)!r}, 'ran');\n" + ESLINT_CONFIG})
        root = self.repo(files)
        checks = self.checks_file({"id": "rule-x-001", "method": "eslint", "ref": "no-var"})
        before = hash_tree(root)
        code, out, err, plan = self.run_plan(root, checks=checks, path_dirs=[])
        self.assertEqual(code, 3, err)
        self.assertFalse(marker.exists(), "the repository's eslint config ran without permission")
        self.assertEqual(hash_tree(root), before)
        code, out, err, plan = self.run_plan(root, "--allow-repo-code", checks=checks, path_dirs=[])
        self.assertEqual(code, 0, err)
        self.assertTrue(marker.exists(), "the permitted run should have loaded the config")
        self.assertEqual(hash_tree(root), before)


class AstGrepShim(FixCase):
    RULE = "id: no-print\nlanguage: Python\nrule:\n  pattern: print($A)\nfix: logging.info($A)\n"
    FILES = {"pyproject.toml": PYTEST, "conftest.py": "import pytest\n", "src/a.py": "print(1)\nprint(2)\n", "tests/test_a.py": "from src.a import x\n"}

    def match(self, root, line, replacement="logging.info(1)", start=0, end=8, with_fix=True):
        found = {"text": "print(1)", "range": {"byteOffset": {"start": start, "end": end}, "start": {"line": line - 1, "column": 0},
                                              "end": {"line": line - 1, "column": 8}},
                 "file": "src/a.py", "lines": "print(1)", "language": "Python", "ruleId": "no-print", "severity": "hint"}
        if with_fix:
            found.update(replacement=replacement, replacementOffsets={"start": start, "end": end})
        return found

    def plan(self, fix=None, with_fix=True):
        root = self.repo(self.FILES)
        self.shim("ast-grep", [self.match(root, 1, with_fix=with_fix), self.match(root, 2, start=9, end=17, with_fix=with_fix)], version="ast-grep 0.51.0")
        checks = self.checks_file({"id": "rule-x-001", "method": "ast-grep", "ref": "rule.yml", "fix": fix})
        Path(checks).with_name("rule.yml").write_text(self.RULE)
        code, out, err, plan = self.run_plan(root, checks=checks)
        self.assertEqual(code, 0, err)
        return root, plan

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_rewrite_the_catalog_does_not_mark_safe_is_manual(self):
        root, plan = self.plan()
        self.assertEqual(plan["batches"], [])
        self.assertEqual({s["why"] for s in plan["manual"]},
                         {"the catalog does not mark this rewrite safe, so it is treated as unsafe"})

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_rewrite_the_catalog_marks_safe_is_batched(self):
        root, plan = self.plan(fix="safe")
        self.assertEqual(plan_batches(plan), [[("src/a.py", 1), ("src/a.py", 2)]])
        self.assertEqual(plan["batches"][0]["counts"]["changed_lines"], 4)  # two lines touched, two added

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_rule_with_no_rewrite_is_manual_even_when_marked_safe(self):
        root, plan = self.plan(fix="safe", with_fix=False)
        self.assertEqual(plan["batches"], [])
        self.assertEqual({s["why"] for s in plan["manual"]}, {"the rule has no rewrite, so there is no fix"})

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_ast_grep_is_given_a_config_of_the_skills_own_not_the_repositorys(self):
        root, plan = self.plan(fix="safe")
        (argv,) = self.argv_log("ast-grep")
        config = argv[argv.index("--config") + 1]
        self.assertFalse(os.path.realpath(config).startswith(os.path.realpath(root)))
        self.assertNotIn("--update-all", argv)
        self.assertNotIn("-U", argv)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_fix_mark_other_than_safe_is_refused(self):
        root = self.repo(self.FILES)
        self.shim("ast-grep", [], version="ast-grep 0.51.0")
        checks = self.checks_file({"id": "rule-x-001", "method": "ast-grep", "ref": "rule.yml", "fix": "mostly"})
        code, out, err, plan = self.run_plan(root, checks=checks)
        self.assertEqual(code, 2)
        self.assertIn("must be safe", err)


@unittest.skipUnless(have("ast-grep"), "ast-grep is not on PATH; real-tool runs skipped")
class RealAstGrep(FixCase):
    FILES = {"pyproject.toml": PYTEST, "conftest.py": "import pytest\n", "src/a.py": "print(1)\nx = 2\nprint(3)\n", "tests/test_a.py": "from src.a import x\n",
             "sgconfig.yml": "garbage: [\n"}

    def plan(self, fix):
        root = self.repo(self.FILES)
        checks = self.checks_file({"id": "rule-x-001", "method": "ast-grep", "ref": "rule.yml", "fix": fix})
        Path(checks).with_name("rule.yml").write_text(AstGrepShim.RULE)
        before = hash_tree(root)
        code, out, err, plan = self.run_plan(root, checks=checks, path_dirs=[])
        self.assertEqual(hash_tree(root), before)
        return code, err, plan

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_marked_rewrite_is_batched_and_a_hostile_sgconfig_in_the_repository_is_ignored(self):
        code, err, plan = self.plan("safe")
        self.assertEqual(code, 0, err)
        self.assertEqual(plan_batches(plan), [[("src/a.py", 1), ("src/a.py", 3)]])
        self.assertEqual(plan["batches"][0]["counts"]["changed_lines"], 4)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_an_unmarked_rewrite_is_manual_on_the_real_tool(self):
        code, err, plan = self.plan(None)
        self.assertEqual(code, 0, err)
        self.assertEqual(plan["batches"], [])
        self.assertEqual(len(plan["manual"]), 2)


if __name__ == "__main__":
    unittest.main()
