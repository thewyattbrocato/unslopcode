"""A Python repository that has no pyproject.toml still gets a test command from inventory, and the command really runs.

The repositories here are the shapes the README now names: setup.py, requirements files, a pytest.ini or tox.ini, and a
plain `tests/` folder with no manifest at all. Every test runs `inventory.py` as a command on a throwaway git repository.
The oracle is what a real interpreter does with the proposed command, and the number of test methods each fixture file
defines: a command that is missing, or that finds no test, fails.
"""
import re
import shlex
import subprocess
import sys
import unittest
from pathlib import Path

from gitrepo import RepoCase
from test_inventory_repo import run_inventory


def case(name="T", imports="import unittest\n"):
    return f"{imports}\nclass {name}(unittest.TestCase):\n    def test_it(self):\n        self.assertEqual(1 + 1, 2)\n"


class ManifestlessPython(RepoCase):
    def proposals(self, files):
        root = self.repo(files)
        result = run_inventory(root)
        return root, [(item["root"], item["command"]) for item in result["test_commands"]["items"]], result

    def run_in(self, root, folder, command):
        line = re.sub(r"(^|&& )python ", lambda m: m.group(1) + shlex.quote(sys.executable) + " ", command)
        return subprocess.run(line, shell=True, cwd=str(Path(root, folder)), capture_output=True, text=True)

    def assert_runs(self, root, folder, command, tests):
        done = self.run_in(root, folder, command)
        self.assertEqual(done.returncode, 0, f"{command!r} in {folder!r}: {done.stderr}")
        self.assertNotIn("NO TESTS RAN", done.stderr, command)
        ran = [int(n) for n in re.findall(r"^Ran (\d+) tests?", done.stderr, re.MULTILINE)]
        self.assertEqual(sum(ran), tests, f"{command!r} in {folder!r}: {done.stderr}")

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_repository_with_only_a_setup_py_and_a_tests_folder_gets_a_command_that_runs_its_tests(self):
        files = {"setup.py": "from setuptools import setup\nsetup(name='x')\n", "x/__init__.py": "", "tests/test_a.py": case("A")}
        root, found, _ = self.proposals(files)
        ((folder, command),) = found
        self.assertEqual(folder, ".")
        self.assert_runs(root, folder, command, 1)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_repository_with_only_requirements_files_gets_a_command_that_runs_its_tests(self):
        for name in ("requirements.txt", "requirements-dev.txt"):
            with self.subTest(name):
                root, found, _ = self.proposals({name: "pytest\n", "tests/test_a.py": case("A"), "tests/test_b.py": case("B")})
                ((folder, command),) = found
                self.assert_runs(root, folder, command, 2)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_repository_with_no_manifest_at_all_and_a_plain_tests_folder_gets_a_command_that_runs_its_tests(self):
        root, found, _ = self.proposals({"app.py": "x = 1\n", "tests/test_app.py": case("A")})
        ((folder, command),) = found
        self.assertEqual(folder, ".")
        self.assert_runs(root, folder, command, 1)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_test_files_at_the_top_with_no_manifest_are_found(self):
        root, found, _ = self.proposals({"app.py": "x = 1\n", "test_app.py": case("A")})
        ((folder, command),) = found
        self.assert_runs(root, folder, command, 1)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_pytest_ini_or_tox_ini_alone_makes_the_top_a_python_package_with_the_pytest_command(self):
        for name, text in (("pytest.ini", "[pytest]\n"), ("tox.ini", "[pytest]\naddopts = -q\n")):
            with self.subTest(name):
                _, found, _ = self.proposals({name: text, "tests/test_a.py": case("A")})
                self.assertEqual(found, [(".", "python -m pytest -q")])

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_plain_test_functions_with_no_manifest_get_the_pytest_command(self):
        _, found, _ = self.proposals({"app.py": "x = 1\n", "tests/test_app.py": "def test_app():\n    assert 1\n"})
        self.assertEqual(found, [(".", "python -m pytest -q")])

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_the_top_is_reported_as_an_undeclared_python_package_root(self):
        _, _, result = self.proposals({"setup.py": "x = 1\n", "tests/test_a.py": case("A")})
        self.assertEqual(result["package_roots"]["items"], [{"path": ".", "ecosystem": "python", "declared": False}])

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_repository_with_a_pyproject_is_unchanged_by_a_stray_requirements_file_in_a_subfolder(self):
        files = {"pyproject.toml": '[project]\nname = "x"\nversion = "0.1"\n', "docs/requirements.txt": "sphinx\n",
                 "tests/test_a.py": case("A")}
        _, found, result = self.proposals(files)
        self.assertEqual(found, [(".", "python -m unittest discover -s tests")])
        self.assertEqual([r["path"] for r in result["package_roots"]["items"]], ["."])

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_javascript_repository_gets_no_python_command(self):
        _, found, result = self.proposals({"package.json": '{"scripts": {"test": "node t.js"}}', "t.js": "1\n"})
        self.assertEqual(found, [("." , "npm run test")])
        self.assertEqual([r["ecosystem"] for r in result["package_roots"]["items"]], ["npm"])

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_test_files_in_vendored_or_fixture_folders_do_not_create_a_python_package(self):
        files = {"vendor/lib/test_x.py": case("A"), "tests/fixtures/test_y.py": case("B")}
        _, found, result = self.proposals(files)
        self.assertEqual(found, [])
        self.assertEqual(result["package_roots"]["items"], [])

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_setup_py_alone_makes_no_root_and_no_command(self):
        _, found, result = self.proposals({"setup.py": "x = 1\n", "x.py": "y = 2\n"})
        self.assertEqual(found, [])
        self.assertEqual(result["package_roots"]["items"], [])

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_manifest_in_a_subfolder_means_the_top_gets_no_python_package_of_its_own(self):
        files = {"svc/pyproject.toml": '[project]\nname = "x"\nversion = "0.1"\n', "svc/tests/test_a.py": case("A"), "setup.py": "x = 1\n"}
        _, _, result = self.proposals(files)
        self.assertEqual([r["path"] for r in result["package_roots"]["items"]], ["svc"])

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_legacy_file_alone_makes_no_root(self):
        for name in ("requirements.txt", "requirements-dev.txt", "requirements_test.txt", "Pipfile", "setup.cfg", "tox.ini"):
            with self.subTest(name):
                _, found, result = self.proposals({name: "x\n", "x.py": "y = 2\n"})
                self.assertEqual(found, [])
                self.assertEqual(result["package_roots"]["items"], [])

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_node_repository_with_a_top_level_requirements_file_keeps_only_its_npm_root(self):
        files = {"package.json": '{"scripts": {"test": "node t.js"}}', "t.js": "1\n", "requirements.txt": "mkdocs\n"}
        _, found, result = self.proposals(files)
        self.assertEqual(result["package_roots"]["items"], [{"path": ".", "ecosystem": "npm", "declared": False}])
        self.assertEqual(found, [(".", "npm run test")])

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_stray_python_test_script_in_a_javascript_repository_adds_no_python_root_or_command(self):
        files = {"web/package.json": '{"scripts": {"test": "jest"}}', "web/eslint.config.js": "export default [];\n",
                 "web/a.js": "1\n", "scripts/test_tool.py": case("A")}
        _, found, result = self.proposals(files)
        self.assertEqual(result["package_roots"]["items"], [{"path": "web", "ecosystem": "npm", "declared": False}])
        self.assertEqual(found, [("web", "npm run test")])

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_stray_python_test_script_in_a_go_or_cargo_repository_keeps_only_its_own_root(self):
        for manifest, text, ecosystem in (("go.mod", "module x\n", "go"), ("Cargo.toml", '[package]\nname = "x"\n', "cargo")):
            with self.subTest(manifest):
                _, _, result = self.proposals({manifest: text, "scripts/test_tool.py": case("A")})
                self.assertEqual([r["ecosystem"] for r in result["package_roots"]["items"]], [ecosystem])

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_pytest_ini_in_a_javascript_repository_adds_no_python_root(self):
        _, _, result = self.proposals({"package.json": "{}", "pytest.ini": "[pytest]\n"})
        self.assertEqual([r["ecosystem"] for r in result["package_roots"]["items"]], ["npm"])

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_pytest_ini_alone_makes_a_python_root_with_the_pytest_command(self):
        _, found, result = self.proposals({"pytest.ini": "[pytest]\n", "x.py": "y = 2\n"})
        self.assertEqual(found, [(".", "python -m pytest -q")])
        self.assertEqual([r["ecosystem"] for r in result["package_roots"]["items"]], ["python"])

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_setup_cfg_or_tox_ini_with_a_pytest_section_alone_makes_a_python_root(self):
        for name, text in (("setup.cfg", "[tool:pytest]\naddopts = -q\n"), ("tox.ini", "[pytest]\naddopts = -q\n")):
            with self.subTest(name):
                _, found, _ = self.proposals({name: text, "x.py": "y = 2\n"})
                self.assertEqual(found, [(".", "python -m pytest -q")])


if __name__ == "__main__":
    unittest.main()
