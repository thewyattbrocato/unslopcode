"""Which modules count as tested, and which sites count as public API.

The rule is stated in references/batched-fixes.md and errs toward untested. Each case plants a layout and reads the
plan's verdict for one module; a shim prints the diagnostics, so no tool is needed.
"""
# Assisted-by: Claude Code (agent worker), approved by the project owner
import unittest

from fixplan_support import FixCase, delete_lines, ruff_item

JS_TESTS = {"package.json": '{"name": "x", "scripts": {"test": "jest"}}\n'}
PY_TESTS = {"pyproject.toml": "[project]\nname = 'x'\nversion = '1'\n", "conftest.py": "import pytest\n"}
JS_ENDINGS = (".js", ".jsx", ".mjs", ".cjs", ".ts", ".tsx", ".mts", ".cts")


class Verdict(FixCase):
    def verdicts(self, files, targets, method="ruff", ref="F401", line=1):
        """{file: (tested, tested_by, public_api)} for the safe sites in each target file."""
        # the one test command has to be one that runs the language of the files under test
        manifest = JS_TESTS if all(t.endswith(JS_ENDINGS) for t in targets) else PY_TESTS
        root = self.repo({**manifest, **files})
        self.shim("ruff", [ruff_item(root, t, "F401", line, fix=delete_lines(line)) for t in targets])
        checks = self.checks_file({"id": "rule-x-001", "method": "ruff", "ref": ref})
        code, out, err, plan = self.run_plan(root, checks=checks)
        self.assertEqual(code, 0, err)
        sites = [s for b in plan["batches"] for s in b["sites"]] + plan["one_at_a_time"]
        return {s["file"]: (s["tested"], s["tested_by"], s["public_api"]) for s in sites}

    def is_tested(self, files, target):
        return self.verdicts(files, [target])[target][0]


class PythonImports(Verdict):
    def check(self, expect, files, target="pkg/mod.py"):
        files = {"pkg/__init__.py": "", target: "import os\nX = 1\n", **files}
        self.assertEqual(self.is_tested(files, target), expect, files)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_forms_of_import_that_name_the_module(self):
        for source in ("import pkg.mod\n", "import pkg.mod as m\n", "from pkg.mod import X\n", "from pkg import mod\n",
                       "from pkg import mod as m, other\n", "def test():\n    import pkg.mod\n"):
            with self.subTest(source):
                self.check(True, {"tests/test_x.py": source})

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_relative_import_inside_a_test_package_counts(self):
        self.check(True, {"pkg/tests/__init__.py": "", "pkg/tests/test_x.py": "from .. import mod\n"})
        self.check(True, {"pkg/tests/__init__.py": "", "pkg/tests/test_x.py": "from ..mod import X\n"})

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_imports_that_do_not_name_the_module_do_not_count(self):
        for source in ("import pkg\n", "from pkg import other\n", "import pkg.modx\n", "from other.mod import X\n",
                       "# import pkg.mod\n", "x = 'import pkg.mod'\n", "from pkg.mod2 import X\n", "import mod\n",
                       "from . import mod\n", "from pkg.mod.sub import X\n"):
            with self.subTest(source):
                self.check(False, {"tests/test_x.py": source})

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_test_file_that_does_not_parse_counts_for_nothing(self):
        self.check(False, {"tests/test_x.py": "from pkg.mod import (\n"})

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_importing_a_module_that_imports_the_target_is_not_testing_the_target(self):
        self.check(False, {"pkg/other.py": "from pkg.mod import X\n", "tests/test_x.py": "from pkg.other import X\n"})

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_src_layout_module_is_found_by_its_package_name(self):
        files = {"src/shop/__init__.py": "", "src/shop/cart.py": "import os\n", "tests/test_c.py": "from shop.cart import total\n"}
        self.assertTrue(self.is_tested(files, "src/shop/cart.py"))

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_namespace_package_module_is_found_by_a_unique_path_suffix(self):
        files = {"app/service.py": "import os\n", "tests/test_s.py": "from app.service import run\n"}
        self.assertTrue(self.is_tested(files, "app/service.py"))
        files = {"src/app/service.py": "import os\n", "tests/test_s.py": "from app.service import run\n"}
        self.assertTrue(self.is_tested(files, "src/app/service.py"))

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_an_import_that_two_modules_could_satisfy_counts_for_neither(self):
        files = {"a/svc/util.py": "import os\n", "b/svc/util.py": "import os\n", "tests/test_s.py": "from svc.util import x\n"}
        verdicts = self.verdicts(files, ["a/svc/util.py", "b/svc/util.py"])
        self.assertEqual([v[0] for v in verdicts.values()], [False, False])
        files = {"a/svc/__init__.py": "", "a/svc/util.py": "import os\n", "b/svc/__init__.py": "", "b/svc/util.py": "import os\n",
                 "tests/test_s.py": "from svc.util import x\n"}  # both are svc.util from their import roots
        verdicts = self.verdicts(files, ["a/svc/util.py", "b/svc/util.py"])
        self.assertEqual([v[0] for v in verdicts.values()], [False, False])

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_package_init_is_tested_by_importing_the_package(self):
        files = {"pkg/__init__.py": "import os\n", "tests/test_p.py": "import pkg\n"}
        self.assertTrue(self.is_tested(files, "pkg/__init__.py"))

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_test_that_only_names_the_module_counts_when_no_other_module_has_the_name(self):
        for name in ("tests/test_mod.py", "tests/mod_test.py"):
            with self.subTest(name):
                self.check(True, {name: "def test_a():\n    pass\n"})
        verdict = self.verdicts({"pkg/__init__.py": "", "pkg/mod.py": "import os\n", "tests/test_mod.py": "pass\n"}, ["pkg/mod.py"])
        self.assertEqual(verdict["pkg/mod.py"][1], "named by tests/test_mod.py")

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_name_two_modules_share_is_not_enough(self):
        files = {"a/util.py": "import os\n", "b/util.py": "import os\n", "tests/test_util.py": "pass\n"}
        self.assertEqual([v[0] for v in self.verdicts(files, ["a/util.py", "b/util.py"]).values()], [False, False])

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_file_that_is_not_a_test_does_not_count(self):
        for name in ("helpers/check_mod.py", "docs/test_mod.txt", "scripts/run.py", "fixtures/test_mod.py"):
            with self.subTest(name):
                self.check(False, {name: "from pkg.mod import X\n"})

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_an_empty_repository_of_tests_leaves_everything_untested(self):
        self.check(False, {})


class JavaScriptImports(Verdict):
    def check(self, expect, files, target="src/mod.ts"):
        files = {target: "import x from 'x';\n", **files}
        self.assertEqual(self.is_tested(files, target), expect, files)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_relative_imports_that_resolve_to_the_file_count(self):
        for source in ("import { a } from '../src/mod';\n", "import a from '../src/mod.ts';\n", "import a from '../src/mod.js';\n",
                       "const a = require('../src/mod');\n", "const a = await import('../src/mod');\n",
                       "import '../src/mod';\n", "export { a } from '../src/mod';\n",
                       "import {\n  a,\n  b,\n} from '../src/mod';\n"):
            with self.subTest(source):
                self.check(True, {"tests/a.test.ts": source})

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_an_index_file_is_reached_by_its_folder(self):
        files = {"src/lib/index.ts": "import x from 'x';\n", "tests/a.test.ts": "import a from '../src/lib';\n"}
        self.assertTrue(self.is_tested(files, "src/lib/index.ts"))

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_an_alias_a_package_name_a_comment_and_a_climb_out_of_the_repository_do_not_count(self):
        for source in ("import a from '@/mod';\n", "import a from 'src/mod';\n", "import a from 'mod';\n",
                       "// import a from '../src/mod';\n", "/* import a from '../src/mod'; */\n",
                       "import a from '../../src/mod';\n", "import a from '../src/mod2';\n"):
            with self.subTest(source):
                self.check(False, {"tests/other.test.ts": source})

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_bare_path_from_a_test_at_the_repository_root_is_not_resolved_either(self):
        self.check(False, {"a.test.ts": "import a from 'src/mod';\n"})
        self.check(True, {"a.test.ts": "import a from './src/mod';\n"})

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_spec_file_that_names_the_module_counts(self):
        self.check(True, {"tests/mod.spec.ts": "test('x', () => {});\n"})
        verdict = self.verdicts({"src/mod.ts": "import x from 'x';\n", "src/mod.test.ts": "test('x', () => {});\n"}, ["src/mod.ts"])
        self.assertTrue(verdict["src/mod.ts"][0])

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_name_two_files_share_is_not_enough(self):
        files = {"src/a/mod.ts": "import x from 'x';\n", "src/b/mod.ts": "import x from 'x';\n", "tests/mod.test.ts": "x\n"}
        verdicts = self.verdicts(files, ["src/a/mod.ts", "src/b/mod.ts"])
        self.assertEqual([v[0] for v in verdicts.values()], [False, False])


class PublicApi(Verdict):
    def public(self, files, target, line=1):
        files = {**files, "tests/test_t.py": "from pkg.mod import X\n", "tests/t.test.ts": "import x from '../src/mod'\n"}
        return self.verdicts(files, [target], line=line)[target][2]

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_python_public_surfaces(self):
        init = {"pkg/__init__.py": "", "pkg/mod.py": "import os\nX = 1\n"}
        self.assertFalse(self.public(init, "pkg/mod.py"))
        self.assertTrue(self.public({**init, "pkg/mod.py": "import os\n__all__ = ['X']\nX = 1\n"}, "pkg/mod.py"))
        self.assertTrue(self.public({**init, "pkg/mod.py": "import os\n__all__: list = ['X']\n"}, "pkg/mod.py"))
        self.assertTrue(self.public({**init, "pkg/mod.py": "def run(x):\n    pass\n"}, "pkg/mod.py"))
        self.assertTrue(self.public({**init, "pkg/mod.py": "class Cart:\n    pass\n"}, "pkg/mod.py"))
        self.assertFalse(self.public({**init, "pkg/mod.py": "def _run(x):\n    pass\n"}, "pkg/mod.py"))
        self.assertFalse(self.public({**init, "pkg/mod.py": "class Cart:\n    def run(self):\n        pass\n"}, "pkg/mod.py", 2))
        self.assertTrue(self.public({"pkg/__init__.py": "import os\n"}, "pkg/__init__.py"))

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_typescript_public_surfaces(self):
        def check(files, target, line=1):
            return self.verdicts({**files, "tests/t.test.ts": "import x from '../src/mod'\nimport y from '../src/lib/index'\n"}, [target], line=line)[target][2]
        self.assertFalse(check({"src/mod.ts": "const a = 1;\n"}, "src/mod.ts"))
        self.assertTrue(check({"src/mod.ts": "export const a = 1;\n"}, "src/mod.ts"))
        self.assertTrue(check({"src/lib/index.ts": "const a = 1;\n"}, "src/lib/index.ts"))
        manifest = '{"name": "x", "main": "./src/mod.js", "scripts": {"test": "jest"}}\n'
        self.assertTrue(check({"src/mod.ts": "const a = 1;\n", "package.json": manifest}, "src/mod.ts"))
        manifest = '{"name": "x", "exports": {".": {"import": "./src/mod.ts"}}, "scripts": {"test": "jest"}}\n'
        self.assertTrue(check({"src/mod.ts": "const a = 1;\n", "package.json": manifest}, "src/mod.ts"))
        self.assertFalse(check({"src/mod.ts": "const a = 1;\n", "package.json": '{"name": "x", "main": "src/other.js", "scripts": {"test": "jest"}}\n'},
                               "src/mod.ts"))


if __name__ == "__main__":
    unittest.main()
