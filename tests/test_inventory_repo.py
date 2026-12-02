"""inventory on real repository shapes: this repository's own catalog fixtures, unittest-only repositories, hidden characters.

Every test runs the inventory command line (or, where noted, the command it proposes) on a throwaway
git repository and compares the result with something the test knows independently: a file count taken
from the file system, a command that really runs the tests, the Unicode code point itself.
"""
import json
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from gitrepo import RepoCase
from helpers import ROOT, SCRIPTS, SKILL
import toolskip


def run_inventory(root, *args):
    out = subprocess.run([sys.executable, "-B", str(SCRIPTS / "inventory.py"), root, *args], capture_output=True, text=True)
    assert out.returncode == 0, out.stderr
    return json.loads(out.stdout)


def catalog_files():
    base = SKILL / "assets" / "catalog"
    return {f"{SKILL.name}/assets/catalog/{path.relative_to(base).as_posix()}": path.read_bytes()
            for path in sorted(base.rglob("*")) if path.is_file()}


def skill_files(prefix=""):
    """Every file of the skill as it would be committed under `prefix`, read from the file system."""
    return {f"{prefix}{path.relative_to(SKILL).as_posix()}": path.read_bytes()
            for path in sorted(SKILL.rglob("*")) if path.is_file() and "__pycache__" not in path.parts}


class SkillCopiesKeepTheirCatalogOutOfTheSourceCount(RepoCase):
    """A repository that carries a copy of the skill has no `.gitattributes` line for it; the copy is found by its files."""

    def counts(self, files):
        return run_inventory(self.repo(files))["classes"]

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_copy_under_claude_skills_adds_nothing_to_the_source_count(self):
        copied = skill_files(f".claude/skills/{SKILL.name}/")
        catalog = {path for path in copied if "/assets/catalog/" in path}
        self.assertGreater(len(catalog), 100, "the copy holds the catalog")
        without = {path: data for path, data in copied.items() if path not in catalog}
        with_catalog = self.counts({**copied, "app.py": b"x = 1\n"})
        without_catalog = self.counts({**without, "app.py": b"x = 1\n"})
        self.assertEqual(with_catalog["source"], without_catalog["source"])
        self.assertEqual(with_catalog["vendored"], without_catalog["vendored"] + len(catalog))

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_copy_at_the_repository_root_is_found_too(self):
        copied = skill_files()
        catalog = [path for path in copied if path.startswith("assets/catalog/")]
        self.assertGreater(len(catalog), 100)
        self.assertEqual(self.counts(copied)["vendored"], len(catalog))

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_another_skills_assets_catalog_folder_is_source(self):
        files = {"skills/other/SKILL.md": "---\nname: other\n---\n", "skills/other/assets/catalog/a.py": "x = 1\n",
                 "skills/other/scripts/run.py": "x = 1\n"}
        counts = self.counts(files)
        self.assertEqual((counts["source"], counts["vendored"]), (3, 0))

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_assets_catalog_next_to_no_skill_is_source(self):
        counts = self.counts({"scripts/inventory.py": "x = 1\n", "assets/catalog/a.py": "x = 1\n"})
        self.assertEqual((counts["source"], counts["vendored"]), (2, 0))


@toolskip.skip_unless_on_path("ruff")
class DetectInARepositoryThatCarriesTheSkill(unittest.TestCase):
    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_no_proposal_points_into_the_copied_catalog(self):
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        repo = Path(scratch.name, "repo")
        files = {**skill_files(f".claude/skills/{SKILL.name}/"), "app.py": b"try:\n    1\nexcept:\n    pass\n"}
        for relative, data in files.items():
            (repo / relative).parent.mkdir(parents=True, exist_ok=True)
            (repo / relative).write_bytes(data)
        subprocess.run(["git", "init", "-q", str(repo)], check=True)
        subprocess.run(["git", "-C", str(repo), "add", "-A"], check=True)
        out = subprocess.run([sys.executable, "-B", str(SCRIPTS / "detect.py"), str(repo), "--checks",
                              str(SKILL / "assets" / "catalog" / "python.yaml"), "--skip-tool", "ast-grep"],
                             capture_output=True, text=True)
        self.assertEqual(out.returncode, 2, out.stderr)  # ast-grep skipped at the request: inconclusive
        result = json.loads(out.stdout)
        sites = {(c["id"], site["file"]) for c in result["checks"] for site in c["sites"]}
        self.assertEqual([site for site in sites if "/assets/catalog/" in site[1]], [])
        bare = next(c for c in result["checks"] if c["id"] == "py-err-001")
        self.assertIn(("py-err-001", "app.py"), sites)
        self.assertGreaterEqual(bare["excluded"].get("vendored", 0), 2, "the copy's own must-match lines are counted as vendored")


class CatalogFixturesAreNotSource(RepoCase):
    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_this_repositorys_gitattributes_keeps_every_catalog_file_out_of_the_source_count(self):
        files = catalog_files()
        self.assertGreater(len(files), 100, "the walk found the catalog")
        files[".gitattributes"] = (ROOT / ".gitattributes").read_bytes()
        files["app/main.py"] = b"x = 1\n"
        result = run_inventory(self.repo(files))
        # .gitattributes and app/main.py are the two source files; every catalog file is vendored
        self.assertEqual(result["classes"]["source"], 2, result["examples"])
        self.assertEqual(result["classes"]["vendored"], len(files) - 2)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_the_attribute_does_not_reach_other_assets_catalog_folders(self):
        files = {".gitattributes": (ROOT / ".gitattributes").read_bytes(),
                 "src/assets/catalog/real.py": b"x = 1\n", "assets/catalog/top.py": b"x = 1\n"}
        result = run_inventory(self.repo(files))
        self.assertEqual(result["classes"]["vendored"], 1)  # src/assets/catalog/real.py has the same shape as the skill's
        self.assertEqual(result["classes"]["source"], 2)  # the pattern needs one directory in front of assets/catalog


@toolskip.skip_unless_on_path("ruff")
class DetectOnThisRepository(unittest.TestCase):
    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_no_proposal_points_at_a_catalog_fixture(self):
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        copy = Path(scratch.name, "repo")
        shutil.copytree(ROOT, copy, ignore=shutil.ignore_patterns(".git", "__pycache__", ".claude"))
        subprocess.run(["git", "init", "-q", str(copy)], check=True)
        subprocess.run(["git", "-C", str(copy), "add", "-A"], check=True)
        out = subprocess.run([sys.executable, "-B", str(SCRIPTS / "detect.py"), str(copy), "--checks",
                              str(copy / SKILL.name / "assets" / "catalog" / "python.yaml"), "--skip-tool", "ast-grep"],
                             capture_output=True, text=True)
        self.assertEqual(out.returncode, 2, out.stderr)  # ast-grep skipped and a script refused: inconclusive
        result = json.loads(out.stdout)
        inside = [(c["id"], site["file"]) for c in result["checks"] for site in c["sites"]
                  if "/assets/catalog/" in site["file"]]
        self.assertEqual(inside, [])
        fixture_hits = {c["id"]: c["excluded"].get("vendored", 0) for c in result["checks"]}
        self.assertGreaterEqual(fixture_hits["py-err-001"], 2, "the catalog's own must-match lines are counted as vendored")


class UnittestRepositories(RepoCase):
    def commands(self, files):
        return [(c["root"], c["command"]) for c in run_inventory(self.repo(files))["test_commands"]["items"]]

    def run_proposed(self, files):
        root = self.repo(files)
        (item,) = run_inventory(root)["test_commands"]["items"]
        words = item["command"].split()
        self.assertEqual(words[0], "python")
        return subprocess.run([sys.executable, *words[1:]], cwd=root, capture_output=True, text=True)

    UNITTEST = ("import unittest\nfrom pkg.m import add\n\nclass T(unittest.TestCase):\n"
                "    def test_add(self):\n        self.assertEqual(add(1, 2), 3)\n")
    MANIFEST = '[project]\nname = "x"\nversion = "0.1"\n'

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_unittest_repository_gets_a_unittest_command_that_really_runs_its_tests(self):
        files = {"pyproject.toml": self.MANIFEST, "pkg/m.py": "def add(a, b):\n    return a + b\n", "tests/test_m.py": self.UNITTEST}
        self.assertEqual(self.commands(files), [(".", "python -m unittest discover -s tests")])
        done = self.run_proposed(files)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertIn("Ran 1 test", done.stderr)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_unittest_files_at_the_repository_root_need_no_start_directory(self):
        files = {"pyproject.toml": self.MANIFEST, "pkg/m.py": "def add(a, b):\n    return a + b\n", "test_m.py": self.UNITTEST}
        self.assertEqual(self.commands(files), [(".", "python -m unittest discover")])
        done = self.run_proposed(files)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertIn("Ran 1 test", done.stderr)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_every_pytest_signal_keeps_the_pytest_command(self):
        unittest_file = {"tests/test_u.py": self.UNITTEST}
        signals = {
            "a [tool.pytest] table": {"pyproject.toml": self.MANIFEST + "[tool.pytest.ini_options]\naddopts = '-q'\n", **unittest_file},
            "pytest.ini": {"pyproject.toml": self.MANIFEST, "pytest.ini": "[pytest]\n", **unittest_file},
            "a setup.cfg [tool:pytest] section": {"pyproject.toml": self.MANIFEST, "setup.cfg": "[metadata]\nname = x\n\n[tool:pytest]\naddopts = -q\n",
                                                  **unittest_file},
            "a tox.ini [pytest] section": {"pyproject.toml": self.MANIFEST, "tox.ini": "[tox]\nenvlist = py\n\n[pytest]\naddopts = -q\n", **unittest_file},
            "a conftest.py": {"pyproject.toml": self.MANIFEST, "tests/conftest.py": "x = 1\n", **unittest_file},
            "import pytest": {"pyproject.toml": self.MANIFEST, "tests/test_p.py": "import pytest\n\ndef test_p():\n    pass\n", **unittest_file},
            "from pytest import": {"pyproject.toml": self.MANIFEST, "tests/test_p.py": "from pytest import raises\n", **unittest_file},
            "an indented import pytest": {"pyproject.toml": self.MANIFEST, "tests/test_p.py": "def test_p():\n    import pytest\n", **unittest_file},
            "a conftest.py that imports unittest.mock": {"pyproject.toml": self.MANIFEST, "tests/conftest.py": "from unittest import mock\n", **unittest_file},
            "unittest and pytest imported by one file": {"pyproject.toml": self.MANIFEST, **{
                "tests/test_u.py": "import unittest\nimport pytest\n\nclass T(unittest.TestCase):\n    pass\n"}},
            "plain test functions": {"pyproject.toml": self.MANIFEST, "tests/test_p.py": "def test_p():\n    assert 1\n"},
        }
        for name, files in signals.items():
            with self.subTest(name):
                self.assertEqual(self.commands(files), [(".", "python -m pytest -q")])

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_setup_cfg_or_tox_ini_without_a_pytest_section_leaves_the_unittest_command(self):
        for name, text in (("setup.cfg", "[metadata]\nname = x\n"), ("tox.ini", "[tox]\nenvlist = py\n\n[testenv]\ncommands = python -m unittest\n")):
            with self.subTest(name):
                files = {"pyproject.toml": self.MANIFEST, name: text, "tests/test_u.py": self.UNITTEST}
                self.assertEqual(self.commands(files), [(".", "python -m unittest discover -s tests")])

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_unittest_tests_in_a_nested_package_use_that_package_as_the_root(self):
        files = {"svc/pyproject.toml": self.MANIFEST, "svc/pkg/m.py": "def add(a, b):\n    return a + b\n",
                 "svc/tests/test_m.py": self.UNITTEST}
        self.assertEqual(self.commands(files), [("svc", "python -m unittest discover -s tests")])


class ProposedUnittestCommandRuns(RepoCase):
    """The command inventory proposes for a unittest repository is run for real, in the folder it names.

    The oracle is what unittest prints and the number of test methods each fixture file defines: a command that
    finds none, or fails to import them, is wrong whatever it looks like.
    """
    MANIFEST = '[project]\nname = "x"\nversion = "0.1"\n'

    @staticmethod
    def case(name="T", body="pass", imports="import unittest\n"):
        return f"{imports}\nclass {name}(unittest.TestCase):\n    def test_it(self):\n        {body}\n"

    def proposals(self, files):
        root = self.repo(files)
        found = run_inventory(root)["test_commands"]["items"]
        return root, [(item["root"], item["command"]) for item in found]

    def run_in(self, root, folder, command):
        """Run `command` (with `python` meaning this interpreter) in `folder` of the repository."""
        line = re.sub(r"(^|&& )python ", lambda m: m.group(1) + shlex.quote(sys.executable) + " ", command)
        return subprocess.run(line, shell=True, cwd=str(Path(root, folder)), capture_output=True, text=True)

    def assert_runs(self, root, folder, command, tests):
        done = self.run_in(root, folder, command)
        self.assertEqual(done.returncode, 0, f"{command!r} in {folder!r}: {done.stderr}")
        self.assertNotIn("NO TESTS RAN", done.stderr, command)
        ran = [int(n) for n in re.findall(r"^Ran (\d+) tests?", done.stderr, re.MULTILINE)]
        self.assertEqual(sum(ran), tests, f"{command!r} in {folder!r}: {done.stderr}")

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_test_files_named_with_a_trailing_test_are_found(self):
        root, found = self.proposals({"pyproject.toml": self.MANIFEST, "tests/foo_test.py": self.case()})
        ((folder, command),) = found
        self.assertTrue(command.startswith("python -m unittest"), command)
        self.assert_runs(root, folder, command, 1)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_both_name_shapes_in_one_repository_are_found(self):
        root, found = self.proposals({"pyproject.toml": self.MANIFEST, "tests/test_a.py": self.case("A"),
                                      "tests/b_test.py": self.case("B")})
        ((folder, command),) = found
        self.assert_runs(root, folder, command, 2)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_tests_that_form_a_package_keep_their_relative_imports(self):
        base = "import unittest\n\nclass Base(unittest.TestCase):\n    pass\n"
        files = {"pyproject.toml": self.MANIFEST, "tests/__init__.py": "", "tests/base.py": base,
                 "tests/test_x.py": "import unittest\nfrom .base import Base\n\nclass T(Base, unittest.TestCase):\n    def test_it(self):\n        pass\n"}
        root, found = self.proposals(files)
        ((folder, command),) = found
        self.assert_runs(root, folder, command, 1)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_nested_package_does_not_lend_its_tests_to_the_outer_package(self):
        files = {"pyproject.toml": self.MANIFEST, "tests/test_a.py": self.case("A"),
                 "svc/pyproject.toml": self.MANIFEST, "svc/tests/test_b.py": self.case("B")}
        root, found = self.proposals(files)
        self.assertEqual(sorted(folder for folder, _ in found), [".", "svc"])
        for folder, command in found:
            with self.subTest(folder):
                self.assertTrue(command.startswith("python -m unittest"), command)
                self.assert_runs(root, folder, command, 1)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_nested_pytest_package_does_not_turn_the_outer_unittest_package_into_pytest(self):
        files = {"pyproject.toml": self.MANIFEST, "tests/test_a.py": self.case("A"),
                 "svc/pyproject.toml": self.MANIFEST + "[tool.pytest.ini_options]\naddopts = '-q'\n", "svc/tests/test_b.py": "def test_b():\n    pass\n"}
        root, found = self.proposals(files)
        by_folder = dict(found)
        self.assertEqual(by_folder["svc"], "python -m pytest -q")
        self.assertTrue(by_folder["."].startswith("python -m unittest"), by_folder["."])
        self.assert_runs(root, ".", by_folder["."], 1)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_test_folders_that_are_not_packages_are_each_run(self):
        files = {"pyproject.toml": self.MANIFEST, "tests/unit/test_a.py": self.case("A"),
                 "tests/integration/test_b.py": self.case("B")}
        root, found = self.proposals(files)
        ((folder, command),) = found
        self.assert_runs(root, folder, command, 2)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_tests_inside_a_package_under_src_are_found_and_import_it(self):
        files = {"pyproject.toml": self.MANIFEST, "src/pkg/__init__.py": "", "src/pkg/m.py": "def add(a, b):\n    return a + b\n",
                 "src/pkg/tests/__init__.py": "",
                 "src/pkg/tests/test_m.py": "import unittest\nfrom pkg.m import add\n\nclass T(unittest.TestCase):\n"
                                            "    def test_add(self):\n        self.assertEqual(add(1, 2), 3)\n"}
        root, found = self.proposals(files)
        ((folder, command),) = found
        self.assert_runs(root, folder, command, 1)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_only_the_first_two_hundred_test_files_are_read_for_a_pytest_import(self):
        many = {f"tests/test_{number:03d}.py": self.case(f"T{number}") for number in range(201)}
        pytest_file = "import pytest\n\ndef test_p():\n    pass\n"
        within = {**many, "tests/test_199.py": pytest_file, "pyproject.toml": self.MANIFEST}  # the 200th file
        beyond = {**many, "tests/test_200.py": pytest_file, "pyproject.toml": self.MANIFEST}  # the 201st
        self.assertEqual(self.proposals(within)[1], [(".", "python -m pytest -q")])
        self.assertEqual(self.proposals(beyond)[1], [(".", "python -m unittest discover -s tests")])


class HiddenCharacters(RepoCase):
    # One character per file, each the first or last of a range the scan promises to cover. The kind of each
    # comes from the Unicode block it sits in, written out here and not read from inventory.py.
    CASES = [
        ("bidi", [0x061C, 0x200E, 0x200F, 0x202A, 0x202E, 0x2066, 0x2069]),
        ("zero_width", [0x180E, 0x200B, 0x200C, 0x200D, 0x2060, 0xFEFF]),
        ("invisible", [0x034F, 0x115F, 0x1160, 0x2061, 0x2064, 0x3164, 0xFFA0]),
        ("tag", [0xE0000, 0xE007F]),
        ("variation_selector", [0xE0100, 0xE01EF]),
    ]

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_each_end_of_each_range_is_found_in_an_instruction_file(self):
        files, expected = {}, {}
        for kind, points in self.CASES:
            for point in points:
                path = f"d{point:06X}/AGENTS.md"
                files[path] = f"ab{chr(point)}cd\n"  # ASCII on both sides, so a joiner is not read as emoji or script use
                expected[path] = kind
        files["clean/AGENTS.md"] = "plain text with an accent: é\n"
        result = run_inventory(self.repo(files))["hidden_unicode"]
        self.assertEqual(result["total"], len(expected))
        found = {item["file"]: (item["kinds"], item["count"]) for item in result["items"]}
        self.assertEqual(found, {path: ([kind], 1) for path, kind in expected.items()})


if __name__ == "__main__":
    unittest.main()
