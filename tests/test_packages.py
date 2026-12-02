import json
import unittest

from gitrepo import RepoCase
import _packages
import inventory


def package_json(**fields):
    return json.dumps(fields)


class Parsers(unittest.TestCase):
    def test_glob_stays_inside_a_segment_unless_double_star(self):
        star = _packages.glob_regex("packages/*")
        self.assertTrue(star.match("packages/a"))
        self.assertFalse(star.match("packages/a/b"))
        deep = _packages.glob_regex("playground/**")
        self.assertTrue(deep.match("playground/a"))
        self.assertTrue(deep.match("playground/a/b"))
        middle = _packages.glob_regex("packages/**/__tests__/**")
        self.assertTrue(middle.match("packages/vite/src/__tests__/x"))
        self.assertTrue(middle.match("packages/__tests__/x"))
        self.assertFalse(middle.match("packages/vite/src/x"))
        self.assertTrue(_packages.glob_regex("crates/?x").match("crates/ax"))
        self.assertFalse(_packages.glob_regex("crates/a.b").match("crates/axb"))

    def test_toml_array_reads_multiline_arrays_with_comments(self):
        text = (
            "[project]\nmembers = ['wrong']\n\n[tool.uv.workspace]\n"
            'members = [\n  "packages/*",  # all packages\n  \'tools/cli\',\n]\nexclude = ["packages/old"]\n'
            "default-members = ['nope']\n\n[tool.uv.sources]\nmembers = ['also wrong']\n"
        )
        self.assertEqual(_packages.toml_array(text, "tool.uv.workspace", "members"), ["packages/*", "tools/cli"])
        self.assertEqual(_packages.toml_array(text, "tool.uv.workspace", "exclude"), ["packages/old"])
        self.assertEqual(_packages.toml_array(text, "missing", "members"), [])

    def test_yaml_packages_block_and_inline(self):
        block = "packages:\n  - 'packages/*'\n  - \"docs\"   # docs site\n  - '!**/test/**'\n\ncatalog:\n  - nope\n"
        self.assertEqual(_packages.yaml_packages(block), ["packages/*", "docs", "!**/test/**"])
        self.assertEqual(_packages.yaml_packages("packages: ['a', \"b/*\"]\n"), ["a", "b/*"])
        self.assertEqual(_packages.yaml_packages("other:\n  - x\n"), [])

    def test_go_work_single_and_block_forms(self):
        text = "go 1.22\n\nuse ./single\n\nuse (\n\t./a // first\n\t\"./b\"\n)\n"
        self.assertEqual(_packages.go_work_uses(text), ["./single", "./a", "./b"])

    def test_npm_workspaces_list_and_object_forms(self):
        self.assertEqual(_packages.npm_workspaces('{"workspaces": ["a", "b/*"]}'), ["a", "b/*"])
        self.assertEqual(_packages.npm_workspaces('{"workspaces": {"packages": ["c"]}}'), ["c"])
        self.assertEqual(_packages.npm_workspaces("not json"), [])
        self.assertEqual(_packages.npm_workspaces('{"workspaces": 3}'), [])


class PackageRoots(RepoCase):
    def roots(self, files):
        result = inventory.collect(self.repo(files))
        return [(r["path"], r["ecosystem"], r["declared"]) for r in result["package_roots"]["items"]]

    def test_npm_workspaces_decide_the_roots(self):
        files = {
            "package.json": package_json(workspaces=["packages/*", "apps/web"]),
            "packages/a/package.json": "{}", "packages/b/package.json": "{}",
            "apps/web/package.json": "{}", "apps/other/package.json": "{}", "tools/x/package.json": "{}",
        }
        self.assertEqual(self.roots(files), [
            (".", "npm", True), ("apps/web", "npm", True), ("packages/a", "npm", True), ("packages/b", "npm", True),
        ])

    def test_pnpm_declaration_with_exclusion_and_fixture_manifests(self):
        files = {
            "pnpm-workspace.yaml": "packages:\n  - 'packages/*'\n  - 'playground/**'\n  - '!packages/skip'\n",
            "package.json": "{}",
            "packages/core/package.json": "{}", "packages/skip/package.json": "{}",
            "playground/demo/package.json": "{}", "packages/core/__tests__/fx/package.json": "{}",
            "docs/package.json": "{}",
        }
        self.assertEqual(self.roots(files), [(".", "npm", True), ("packages/core", "npm", True)])

    def test_uv_workspace(self):
        files = {
            "pyproject.toml": "[tool.uv.workspace]\nmembers = ['libs/*']\nexclude = ['libs/legacy']\n",
            "libs/a/pyproject.toml": "", "libs/legacy/pyproject.toml": "", "scripts/pyproject.toml": "",
        }
        self.assertEqual(self.roots(files), [(".", "python", True), ("libs/a", "python", True)])

    def test_cargo_workspace(self):
        files = {
            "Cargo.toml": "[workspace]\nmembers = [\"crates/*\"]\nexclude = [\"crates/bench\"]\n",
            "crates/core/Cargo.toml": "", "crates/bench/Cargo.toml": "", "vendor/dep/Cargo.toml": "",
        }
        self.assertEqual(self.roots(files), [(".", "cargo", True), ("crates/core", "cargo", True)])

    def test_go_work(self):
        files = {
            "go.work": "use (\n\t./svc/api\n\t./svc/worker\n)\n",
            "svc/api/go.mod": "", "svc/worker/go.mod": "", "svc/unused/go.mod": "",
        }
        self.assertEqual(self.roots(files), [("svc/api", "go", True), ("svc/worker", "go", True)])

    def test_ecosystem_without_a_declaration_keeps_every_manifest(self):
        files = {"backend/pyproject.toml": "", "frontend/package.json": "{}", "backend/worker/pyproject.toml": ""}
        self.assertEqual(self.roots(files), [
            ("backend", "python", False), ("backend/worker", "python", False), ("frontend", "npm", False),
        ])

    def test_each_ecosystem_is_judged_on_its_own_declaration(self):
        files = {
            "package.json": package_json(workspaces=["web"]), "web/package.json": "{}", "x/package.json": "{}",
            "api/pyproject.toml": "",
        }
        self.assertEqual(self.roots(files), [
            (".", "npm", True), ("api", "python", False), ("web", "npm", True),
        ])

    def test_manifests_in_vendored_or_fixture_directories_are_ignored(self):
        files = {
            "package.json": "{}", "node_modules/dep/package.json": "{}", "tests/fixtures/app/package.json": "{}",
            "vendor/lib/go.mod": "",
        }
        self.assertEqual(self.roots(files), [(".", "npm", False)])

    def test_malformed_manifest_does_not_break_the_inventory(self):
        files = {"package.json": "{ not json", "pyproject.toml": "[[[[\n"}
        self.assertEqual(self.roots(files), [(".", "npm", False), (".", "python", False)])


class TestCommands(RepoCase):
    def commands(self, files):
        result = inventory.collect(self.repo(files))
        return [(c["root"], c["command"]) for c in result["test_commands"]["items"]]

    def test_npm_scripts_use_the_lockfile_manager(self):
        scripts = {"scripts": {"test": "vitest", "lint": "eslint .", "build": "tsc", "typecheck": "tsc --noEmit"}}
        files = {"package.json": package_json(**scripts), "pnpm-lock.yaml": "lockfileVersion: 9\n"}
        self.assertEqual(self.commands(files), [
            (".", "pnpm run test"), (".", "pnpm run typecheck"), (".", "pnpm run lint"),
        ])

    def test_npm_defaults_to_npm_and_reads_each_root(self):
        files = {
            "package.json": package_json(workspaces=["pkg/*"]),
            "pkg/a/package.json": package_json(scripts={"test": "node t.js"}),
            "pkg/b/package.json": package_json(scripts={"start": "node ."}),
        }
        self.assertEqual(self.commands(files), [("pkg/a", "npm run test")])

    def test_pytest_from_config_or_test_files(self):
        self.assertEqual(self.commands({"pyproject.toml": "[tool.pytest.ini_options]\naddopts = '-q'\n"}),
                         [(".", "python -m pytest -q")])
        self.assertEqual(self.commands({"pyproject.toml": "", "tests/test_a.py": "def test_a(): pass\n"}),
                         [(".", "python -m pytest -q")])
        self.assertEqual(self.commands({"pyproject.toml": "", "app.py": "x = 1\n"}), [])

    def test_test_files_inside_fixtures_do_not_prove_a_test_suite(self):
        self.assertEqual(self.commands({"pyproject.toml": "", "tests/fixtures/test_sample.py": "x = 1\n"}), [])

    def test_go_cargo_and_makefile(self):
        files = {"go.mod": "module m\n", "Makefile": "build:\n\tgo build\n\ntest:\n\tgo test ./...\n"}
        self.assertEqual(self.commands(files), [(".", "go test ./..."), (".", "make test")])
        self.assertEqual(self.commands({"Cargo.toml": "[package]\nname = 'c'\n"}), [(".", "cargo test")])

    def test_ci_files_are_listed(self):
        files = {".github/workflows/ci.yml": "on: push\n", ".github/workflows/notes.md": "x\n", ".gitlab-ci.yml": "x\n"}
        result = inventory.collect(self.repo(files))
        self.assertEqual(result["ci_files"]["items"], [".github/workflows/ci.yml", ".gitlab-ci.yml"])


if __name__ == "__main__":
    unittest.main()
