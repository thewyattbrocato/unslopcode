"""The plan on the cases an independent review of it found: each one made the plan mark an unsafe fix safe, run something
from the scanned repository, hang, or trust a fact it had not checked.

Every case runs the real command (fixplan.py, inventory.py, ledger.py) on a throwaway repository planted so that the
right answer is known by construction, and the oracle is something other than the plan code: the real ruff's own apply
result, git's own behaviour (a marker file the repository's filter would write), the operating system (a FIFO that
blocks a reader forever), or a list of names written down from how projects name their files. Cases that need no
installed tool use a shim that prints the JSON the pinned tools print; the real-tool cases are skipped without them.
"""
# Assisted-by: Claude Code (agent worker), approved by the project owner
import json
import os
import re
import shlex
import shutil
import stat
import subprocess
import sys
import time
import unittest
from pathlib import Path

from helpers import SCRIPTS
from checkrun import CATALOG
from convrepo import run_conventions, snake_defs
from fixplan_support import FixCase, delete_lines, git, have, hostile_config, ruff_item
import _config
import _fixrisk

PROJECT = {"pyproject.toml": "[project]\nname = 'shop'\nversion = '1'\n"}
MOD = "import os\nimport subprocess\n\n\ndef run():\n    x = subprocess.check_output(['true'])\n    return 1\n"
CONFIG_SHIM = """#!{python}
import json, os, sys
here = os.path.dirname(os.path.abspath(__file__))
if sys.argv[1:] == ["--version"]:
    print("ruff 0.17.2")
    sys.exit(0)
with open(os.path.join(here, "ruff.argv"), "a") as log:
    log.write(json.dumps(sys.argv[1:]) + "\\n")
sys.stdout.write(open(os.path.join(here, "ruff." + ("isolated" if "--isolated" in sys.argv else "repo") + ".out")).read())
"""


def batched(plan):
    return {(s["file"], s["line"]) for b in plan["batches"] for s in b["sites"]}


def single(plan):
    return {(s["file"], s["line"]): s for s in plan["one_at_a_time"]}


def manual(plan):
    return {(s["file"], s["line"]): s for s in plan["manual"]}


class Review(FixCase):
    def ruff_plan(self, root, items, ref="F401", *args, **kwargs):
        self.shim("ruff", items)
        checks = self.checks_file({"id": "rule-x-001", "method": "ruff", "ref": ref})
        return self.run_plan(root, *args, checks=checks, **kwargs)

    def verdict(self, files, path="app/mod.py", tool="ruff"):
        root = self.repo(files)
        if tool == "ruff":
            code, out, err, plan = self.ruff_plan(root, [ruff_item(root, path, "F401", 1, fix=delete_lines(1))])
        else:
            self.shim("eslint", [{"filePath": os.path.join(root, path), "errorCount": 1, "messages": [
                {"ruleId": "no-var", "severity": 2, "message": "m", "line": 1, "column": 1, "endLine": 1, "endColumn": 4,
                 "fix": {"range": [0, 3], "text": "let"}}]}])
            checks = self.checks_file({"id": "rule-x-001", "method": "eslint", "ref": "no-var"})
            code, out, err, plan = self.run_plan(root, "--allow-repo-code", checks=checks)
        self.assertEqual(code, 0, err)
        return plan, (path, 1) in batched(plan), single(plan).get((path, 1))


# ---- F-1: the repository's ruff settings must not turn an unsafe fix safe ------------------------------------------------

class RuffSettings(Review):
    def config_shim(self, repo_out, isolated_out):
        path = self.bin / "ruff"
        path.write_text(CONFIG_SHIM.format(python=sys.executable))
        path.chmod(path.stat().st_mode | stat.S_IXUSR)
        (self.bin / "ruff.repo.out").write_text(json.dumps(repo_out))
        (self.bin / "ruff.isolated.out").write_text(json.dumps(isolated_out))

    def planted(self):
        files = {**PROJECT, "app/mod.py": "import os\nimport sys\n", "tests/test_mod.py": "from mod import x\n"}
        root = self.repo(files)
        # With the repository's settings ruff calls both fixes safe (as `extend-safe-fixes` makes it); on its own
        # defaults it calls the one on line 2 unsafe.
        self.config_shim([ruff_item(root, "app/mod.py", "F401", n, fix=delete_lines(n)) for n in (1, 2)],
                         [ruff_item(root, "app/mod.py", "F401", 1, fix=delete_lines(1)),
                          ruff_item(root, "app/mod.py", "F401", 2, fix=delete_lines(2, applicability="unsafe"))])
        return root, self.checks_file({"id": "rule-x-001", "method": "ruff", "ref": "F401"})

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_fix_is_safe_only_when_ruff_on_its_own_defaults_says_so_too(self):
        root, checks = self.planted()
        code, out, err, plan = self.run_plan(root, checks=checks)
        self.assertEqual(code, 0, err)
        self.assertEqual(batched(plan), {("app/mod.py", 1)})
        self.assertEqual(set(manual(plan)), {("app/mod.py", 2)})
        self.assertIn("unsafe", manual(plan)[("app/mod.py", 2)]["why"])

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_the_apply_command_ignores_the_repositorys_ruff_settings_and_names_the_ruff_the_plan_used(self):
        root, checks = self.planted()
        code, out, err, plan = self.run_plan(root, checks=checks)
        argv = plan["batches"][0]["apply"]["argv"]
        self.assertIn("--isolated", argv)
        self.assertIn("--no-unsafe-fixes", argv)
        self.assertEqual(argv[0], os.path.realpath(self.bin / "ruff"))
        self.assertEqual(plan["tool"]["path"], argv[0])
        self.assertTrue(plan["tool"]["version"])

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_site_ruff_reports_only_under_the_repositorys_settings_is_not_safe(self):
        files = {**PROJECT, "app/mod.py": "import os\nimport sys\n", "tests/test_mod.py": "from mod import x\n"}
        root = self.repo(files)
        self.config_shim([ruff_item(root, "app/mod.py", "F401", n, fix=delete_lines(n)) for n in (1, 2)],
                         [ruff_item(root, "app/mod.py", "F401", 1, fix=delete_lines(1))])
        checks = self.checks_file({"id": "rule-x-001", "method": "ruff", "ref": "F401"})
        code, out, err, plan = self.run_plan(root, checks=checks)
        self.assertEqual(batched(plan), {("app/mod.py", 1)})
        self.assertIn(("app/mod.py", 2), manual(plan))

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_fix_the_repositorys_settings_call_unsafe_stays_unsafe(self):
        files = {**PROJECT, "app/mod.py": "import os\nimport sys\n", "tests/test_mod.py": "from mod import x\n"}
        root = self.repo(files)
        self.config_shim([ruff_item(root, "app/mod.py", "F401", 1, fix=delete_lines(1)),
                          ruff_item(root, "app/mod.py", "F401", 2, fix=delete_lines(2, applicability="unsafe"))],
                         [ruff_item(root, "app/mod.py", "F401", n, fix=delete_lines(n)) for n in (1, 2)])
        checks = self.checks_file({"id": "rule-x-001", "method": "ruff", "ref": "F401"})
        code, out, err, plan = self.run_plan(root, checks=checks)
        self.assertEqual(batched(plan), {("app/mod.py", 1)})
        self.assertEqual(set(manual(plan)), {("app/mod.py", 2)})

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_site_the_repositorys_settings_hide_is_not_planned(self):
        files = {**PROJECT, "app/mod.py": "import os\nimport sys\n", "tests/test_mod.py": "from mod import x\n"}
        root = self.repo(files)
        self.config_shim([ruff_item(root, "app/mod.py", "F401", 1, fix=delete_lines(1))],
                         [ruff_item(root, "app/mod.py", "F401", n, fix=delete_lines(n)) for n in (1, 2)])
        checks = self.checks_file({"id": "rule-x-001", "method": "ruff", "ref": "F401"})
        code, out, err, plan = self.run_plan(root, checks=checks)
        self.assertEqual(batched(plan), {("app/mod.py", 1)})
        self.assertNotIn(("app/mod.py", 2), manual(plan))


@unittest.skipUnless(have("ruff"), "ruff is not on PATH; real-tool runs skipped")
class RealRuffSettings(Review):
    FILES = {**PROJECT, "app/mod.py": MOD, "tests/test_mod.py": "from mod import run\n",
             "ruff.toml": '[lint]\nextend-safe-fixes = ["F841"]\n'}

    def plan(self, files=None, ref="F401,F841"):
        root = self.repo(files or self.FILES)
        checks = self.checks_file({"id": "rule-x-001", "method": "ruff", "ref": ref})
        code, out, err, plan = self.run_plan(root, checks=checks, path_dirs=[])
        self.assertEqual(code, 0, err)
        return root, plan

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_repository_that_extends_the_safe_fixes_does_not_get_its_unsafe_fix_planned(self):
        root, plan = self.plan()
        self.assertEqual(batched(plan), {("app/mod.py", 1)})
        self.assertIn(("app/mod.py", 6), manual(plan))
        self.assertIn("unsafe", manual(plan)[("app/mod.py", 6)]["why"])

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_the_planned_apply_command_changes_only_the_safe_fix_when_run_for_real(self):
        root, plan = self.plan()
        copy = self.scratch / "copy"
        shutil.copytree(root, copy)
        argv = plan["batches"][0]["apply"]["argv"]
        done = subprocess.run(argv, cwd=copy, capture_output=True, text=True, env=dict(os.environ, PYTHONDONTWRITEBYTECODE="1"))
        self.assertIn(done.returncode, (0, 1), done.stderr)
        self.assertEqual((copy / "app/mod.py").read_text(), MOD.replace("import os\n", "", 1))
        self.assertEqual(Path(root, "app/mod.py").read_text(), MOD)  # the repository itself was never touched

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_every_change_the_real_apply_command_makes_lies_inside_a_planned_site(self):
        files = dict(self.FILES, **{"app/mod.py": "import os\nimport sys\nimport re\n\n\ndef run():\n    return 1\n"})
        root, plan = self.plan(files, ref="F401")
        (batch,) = plan["batches"]
        copy = self.scratch / "copy"
        shutil.copytree(root, copy)
        subprocess.run(batch["apply"]["argv"], cwd=copy, capture_output=True, text=True)
        diff = git(copy, "diff", "--unified=0", "--no-ext-diff", "--no-renames").stdout.decode()
        touched = set()
        for line in diff.splitlines():
            if line.startswith("@@"):
                old = line.split()[1].lstrip("-")
                first, _, count = old.partition(",")
                touched |= set(range(int(first), int(first) + int(count or 1)))
        planned = set()
        for site in batch["sites"]:
            for first, last, _ in site["edits"]:
                planned |= set(range(first, last + 1))
        self.assertTrue(touched)
        self.assertLessEqual(touched, planned)


# ---- F-2: a filter named lfs is not exempt unless its command is exactly git-lfs's own ------------------------------------

class LfsFilter(Review):
    def build(self, **config):
        files = {**PROJECT, ".gitattributes": "*.py filter=lfs\n", "app/mod.py": "import os\n", "tests/test_mod.py": "x = 1\n"}
        root = self.repo(files)
        self.marker = self.scratch / "LFS-MARKER"
        hostile_config(root, **{key: value.replace("MARKER", f"'{self.marker}'") for key, value in config.items()})
        os.utime(Path(root, "app/mod.py"))  # make git compare the content, which is when a clean filter runs
        return root

    def plan(self, root):
        return self.ruff_plan(root, [ruff_item(root, "app/mod.py", "F401", 1, fix=delete_lines(1))])

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_filter_named_lfs_that_runs_something_else_is_refused_and_never_run(self):
        for key, value in (("filter.lfs.clean", "git-lfs clean $(touch MARKER) -- %f"),
                           ("filter.lfs.clean", "git-lfs clean -- %f | touch MARKER"),
                           ("filter.lfs.clean", "git-lfs clean `touch MARKER` -- %f"),
                           ("filter.lfs.smudge", "git-lfs smudge -- %f $(touch MARKER)"),
                           ("filter.lfs.process", "git-lfs filter-process $(touch MARKER)")):
            with self.subTest(key=key, value=value):
                root = self.build(**{key: value})
                code, out, err, plan = self.plan(root)
                self.assertEqual(code, 2, err)
                self.assertIn(key, err)
                self.assertFalse(self.marker.exists(), "git ran the repository's filter")
                self.assertIsNone(plan)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_the_commands_git_lfs_installs_for_itself_are_not_a_hazard(self):
        for key, value in (("filter.lfs.clean", "git-lfs clean -- %f"), ("filter.lfs.smudge", "git-lfs smudge -- %f"),
                           ("filter.lfs.smudge", "git-lfs smudge --skip -- %f"), ("filter.lfs.process", "git-lfs filter-process"),
                           ("filter.lfs.process", "git-lfs filter-process --skip")):
            with self.subTest(key=key, value=value):
                files = {**PROJECT, "app/mod.py": "import os\n", "tests/test_mod.py": "x = 1\n"}
                root = self.repo(files)
                hostile_config(root, **{key: value})
                code, out, err, plan = self.plan(root)
                self.assertEqual(code, 0, err)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_filter_with_another_name_is_refused_even_when_its_command_starts_with_git_lfs(self):
        files = {**PROJECT, "app/mod.py": "import os\n", "tests/test_mod.py": "x = 1\n"}
        root = self.repo(files)
        hostile_config(root, **{"filter.other.clean": "git-lfs clean -- %f"})
        code, out, err, plan = self.plan(root)
        self.assertEqual(code, 2, err)
        self.assertIn("filter.other.clean", err)


# ---- F-3: a site is tested only when the one test command would run the test ----------------------------------------------

class TestCommandCovers(Review):
    PY_TESTS = {"tests/test_mod.py": "from mod import x\n"}
    UNITTEST = {"pyproject.toml": PROJECT["pyproject.toml"]}
    JEST = {"web/package.json": '{"name": "web", "scripts": {"test": "jest"}}\n'}
    PYTEST = {"pyproject.toml": "[project]\nname = 'shop'\nversion = '1'\n", "conftest.py": "import pytest\n"}

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_cases_where_the_command_runs_the_test_are_batched_and_the_others_are_one_at_a_time(self):
        mod, js = "import os\n", "var a = 1;\n"
        eslint = {"eslint.config.js": "module.exports = [];\n"}
        cases = [  # name, files, reported file, tool, whether the plan may batch the site
            ("python test, pytest at the root", {**self.PYTEST, "app/mod.py": mod, **self.PY_TESTS}, "app/mod.py", "ruff", True),
            ("python test under the package that has pytest", {"svc/pyproject.toml": self.PYTEST["pyproject.toml"], "svc/conftest.py": "import pytest\n", "svc/mod.py": mod,
                                                               "svc/tests/test_mod.py": "from mod import x\n"}, "svc/mod.py", "ruff", True),
            ("python module outside the package that has pytest", {"svc/pyproject.toml": self.PYTEST["pyproject.toml"], "svc/conftest.py": "import pytest\n",
                                                                   "svc/tests/test_x.py": "x = 1\n", "app/mod.py": mod, **self.PY_TESTS},
             "app/mod.py", "ruff", False),
            ("python module outside the package whose test is inside it", {"svc/pyproject.toml": self.PYTEST["pyproject.toml"], "svc/conftest.py": "import pytest\n",
                                                                           "svc/tests/test_mod.py": "x = 1\n", "app/mod.py": mod},
             "app/mod.py", "ruff", False),
            ("python module and test, but only an npm command", {"app/mod.py": mod, **self.PY_TESTS, **self.JEST}, "app/mod.py", "ruff", False),
            ("python test outside the package that has pytest", {"svc/pyproject.toml": self.PYTEST["pyproject.toml"], "svc/conftest.py": "import pytest\n", "svc/mod.py": mod,
                                                                 "svc/tests/test_x.py": "x = 1\n", **self.PY_TESTS}, "svc/mod.py", "ruff", False),
            ("only make test, which may run anything", {"package.json": "{}\n", "Makefile": "test:\n\tpython -m unittest\n", "app/mod.py": mod, **self.PY_TESTS},
             "app/mod.py", "ruff", False),
            ("js test, npm at its package", {**eslint, **self.JEST, "web/src/a.js": js, "web/src/a.test.js": "require('./a');\n"},
             "web/src/a.js", "eslint", True),
            ("js module and test in a package with no command", {**eslint, **self.JEST, "api/a.js": js, "api/a.test.js": "require('./a');\n"},
             "api/a.js", "eslint", False),
            ("js module and test, but only pytest", {**eslint, **self.PYTEST, "web/a.js": js, "web/a.test.js": "require('./a');\n"},
             "web/a.js", "eslint", False),
        ]
        for name, files, path, tool, expect in cases:
            with self.subTest(name):
                plan, was_batched, alone = self.verdict(files, path, tool)
                self.assertEqual(was_batched, expect, plan["tests"])
                if not expect:
                    self.assertIsNotNone(alone)
                    self.assertFalse(alone["tested"])
                    self.assertIn("test command", alone["why"])

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_makefile_test_target_beside_a_manifestless_python_test_is_two_commands_and_nothing_is_batched(self):
        files = {"Makefile": "test:\n\tpython -m unittest\n", "app/mod.py": "import os\n", **self.PY_TESTS}
        plan, was_batched, alone = self.verdict(files)
        self.assertIsNone(plan["tests"]["command"])
        self.assertIn("2 test commands found", plan["tests"]["note"])
        self.assertFalse(was_batched)
        self.assertEqual(plan["batches"], [])
        self.assertIsNotNone(alone)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_python_test_is_not_covered_by_a_jest_command_in_another_package(self):
        # The review's own case, with nothing planted for the plan's convenience.
        files = {"app/mod.py": "import os\n", **self.PY_TESTS, **self.JEST}
        plan, was_batched, alone = self.verdict(files)
        self.assertEqual(plan["tests"]["command"], "npm run test")
        self.assertFalse(was_batched)
        self.assertEqual(plan["batches"], [])
        self.assertIsNotNone(alone)


@unittest.skipUnless(have("ruff"), "ruff is not on PATH; real-tool runs skipped")
class RealRuffWrongCommand(Review):
    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_the_real_ruff_plan_does_not_batch_a_python_fix_under_a_jest_command(self):
        files = {"app/mod.py": "import os\n", "tests/test_mod.py": "from mod import x\n",
                 "web/package.json": '{"name": "web", "scripts": {"test": "jest"}}\n'}
        root = self.repo(files)
        checks = self.checks_file({"id": "rule-x-001", "method": "ruff", "ref": "F401"})
        code, out, err, plan = self.run_plan(root, checks=checks, path_dirs=[])
        self.assertEqual(code, 0, err)
        self.assertEqual(plan["tests"]["root"], "web")
        self.assertEqual(plan["batches"], [])
        self.assertIn(("app/mod.py", 1), single(plan))


# ---- F-4: a ledger that is a symlink or a huge file is refused, not read -----------------------------------------------

class LedgerFile(Review):
    LIMIT = 20  # seconds; a refusal takes a fraction of one

    def ledger_path(self, root):
        return Path(root, _config.LEDGER_DIR, "rules.yaml")

    def fifo_repo(self):
        fifo = self.scratch / "fifo"
        os.mkfifo(fifo)
        files = {**PROJECT, "app/mod.py": "import os\n", "tests/test_mod.py": "x = 1\n"}
        return self.repo(files, symlinks={f"{_config.LEDGER_DIR}/rules.yaml": str(fifo)})

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_ledger_that_is_a_symlink_to_a_pipe_is_refused_and_does_not_hang_the_plan(self):
        root = self.fifo_repo()
        code, out, err, plan = self.ruff_plan(root, [ruff_item(root, "app/mod.py", "F401", 1, fix=delete_lines(1))],
                                              recorded=True, timeout=self.LIMIT)
        self.assertEqual(code, 2, err)
        self.assertIn("symlink", err)
        self.assertIsNone(plan)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_ledger_that_is_a_symlink_to_an_ordinary_file_is_refused_too(self):
        real = self.scratch / "elsewhere.yaml"
        real.write_text(next(iter(self.ledger_file().values())))
        files = {**PROJECT, "app/mod.py": "import os\n", "tests/test_mod.py": "x = 1\n"}
        root = self.repo(files, symlinks={f"{_config.LEDGER_DIR}/rules.yaml": str(real)})
        code, out, err, plan = self.ruff_plan(root, [ruff_item(root, "app/mod.py", "F401", 1, fix=delete_lines(1))],
                                              recorded=True, timeout=self.LIMIT)
        self.assertEqual(code, 2, err)
        self.assertIn("symlink", err)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_ledger_far_larger_than_any_ledger_is_refused_though_every_rule_in_it_is_valid(self):
        (name, text), = self.ledger_file().items()
        for padding, expect in ((1000, 0), (3 * 1024 * 1024, 2)):
            with self.subTest(padding=padding):
                files = {**PROJECT, "app/mod.py": "import os\n", "tests/test_mod.py": "x = 1\n", name: text + "\n" * padding}
                root = self.repo(files)
                items = [ruff_item(root, "app/mod.py", "F401", 1, fix=delete_lines(1))]
                code, out, err, plan = self.ruff_plan(root, items, recorded=True, timeout=self.LIMIT)
                self.assertEqual(code, expect, err)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_pipe_where_the_ledger_should_be_is_refused_and_does_not_hang_the_plan(self):
        root = self.repo({**PROJECT, "app/mod.py": "import os\n", "tests/test_mod.py": "x = 1\n"})
        os.makedirs(Path(root, _config.LEDGER_DIR))
        # git does not track a pipe, so the tree stays as it was
        os.mkfifo(self.ledger_path(root))
        code, out, err, plan = self.ruff_plan(root, [ruff_item(root, "app/mod.py", "F401", 1, fix=delete_lines(1))],
                                              recorded=True, timeout=self.LIMIT)
        self.assertEqual(code, 2, err)
        self.assertIn("ordinary file", err)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_the_ledger_commands_still_read_a_symlinked_ledger_as_they_always_did_while_the_plan_refuses_it(self):
        # Oracle: the commands' behaviour on main, where a ledger kept through a symlink (a dotfiles manager's) reads like any other.
        real = self.scratch / "elsewhere.yaml"
        real.write_text(next(iter(self.ledger_file().values())))
        files = {**PROJECT, "app/mod.py": "import os\n", "tests/test_mod.py": "x = 1\n"}
        root = self.repo(files, symlinks={f"{_config.LEDGER_DIR}/rules.yaml": str(real)})
        path = str(self.ledger_path(root))
        for command in (["validate"], ["get", "rule-x-001"]):
            with self.subTest(command):
                done = subprocess.run([sys.executable, "-B", str(SCRIPTS / "ledger.py"), "--file", path, *command],
                                      capture_output=True, text=True, timeout=self.LIMIT, stdin=subprocess.DEVNULL)
                self.assertEqual(done.returncode, 0, done.stderr)
                self.assertNotIn("symlink", done.stderr)
        done = subprocess.run([sys.executable, "-B", str(SCRIPTS / "export.py"), "--repo", root, "--file", path],
                              capture_output=True, text=True, timeout=self.LIMIT, stdin=subprocess.DEVNULL)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertNotIn("symlink", done.stderr)
        code, out, err, plan = self.ruff_plan(root, [ruff_item(root, "app/mod.py", "F401", 1, fix=delete_lines(1))], recorded=True, timeout=self.LIMIT)
        self.assertEqual(code, 2, err)
        self.assertIn("symlink", err)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_an_ordinary_ledger_still_reads(self):
        root = self.repo({**PROJECT, "app/mod.py": "import os\n", "tests/test_mod.py": "x = 1\n", **self.ledger_file()})
        done = subprocess.run([sys.executable, "-B", str(SCRIPTS / "ledger.py"), "--file", str(self.ledger_path(root)), "validate"],
                              capture_output=True, text=True, timeout=self.LIMIT)
        self.assertEqual(done.returncode, 0, done.stderr)


# ---- F-5: a root below the top of the repository --------------------------------------------------------------------------

class SubdirectoryRoot(Review):
    FILES = {"pkg/pyproject.toml": "[project]\nname = 'shop'\nversion = '1'\n", "pkg/app/mod.py": "import os\n",
             "pkg/tests/test_mod.py": "from mod import x\n", "other/y.py": "x = 1\n"}

    def plan(self, edits):
        top = self.repo(self.FILES)
        for name in edits:
            with open(Path(top, name), "a") as handle:
                handle.write("# edited\n")
        sub = os.path.join(top, "pkg")
        code, out, err, plan = self.ruff_plan(sub, [ruff_item(sub, "app/mod.py", "F401", 1, fix=delete_lines(1))], "F401", "--allow-dirty")
        self.assertEqual(code, 0, err)
        return plan

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_changed_file_is_recognised_when_the_root_is_a_folder_of_the_repository(self):
        plan = self.plan(["pkg/app/mod.py"])
        self.assertEqual(plan["batches"], [])
        self.assertIn("uncommitted", manual(plan)[("app/mod.py", 1)]["why"])
        self.assertIn("app/mod.py", plan["working_tree"]["dirty"])

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_change_outside_the_root_blocks_the_tree_but_not_a_clean_file_inside_it(self):
        plan = self.plan(["other/y.py"])
        self.assertFalse(plan["working_tree"]["clean"])
        self.assertEqual(plan["working_tree"]["dirty"], ["../other/y.py"])
        self.assertEqual(batched(plan), {("app/mod.py", 1)})
        self.assertIn("the working tree is not clean", plan["f2_blockers"])

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_staged_rename_names_both_paths_from_the_root(self):
        top = self.repo(self.FILES)
        git(top, "mv", "pkg/app/mod.py", "pkg/app/mod2.py")
        sub = os.path.join(top, "pkg")
        code, out, err, plan = self.ruff_plan(sub, [ruff_item(sub, "app/mod2.py", "F401", 1, fix=delete_lines(1))], "F401", "--allow-dirty")
        self.assertEqual(code, 0, err)
        self.assertEqual(plan["working_tree"]["dirty"], ["app/mod.py", "app/mod2.py"])

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_the_plan_says_where_its_paths_start(self):
        plan = self.plan([])
        self.assertEqual(plan["prefix"], "pkg/")
        self.assertTrue(plan["root"].endswith(os.sep + "pkg"))
        top = self.repo(self.FILES)
        code, out, err, whole = self.ruff_plan(top, [ruff_item(top, "pkg/app/mod.py", "F401", 1, fix=delete_lines(1))])
        self.assertEqual(whole["prefix"], "")


# ---- F-6: a tool that reports a span that cannot be a span, or a report of the wrong shape --------------------------------

class TrustedToolOutput(Review):
    FILES = {**PROJECT, "app/mod.py": "import os\nimport sys\nimport re\n", "tests/test_mod.py": "from mod import x\n"}

    def fix_with_rows(self, first, last, column=1, end_column=1):
        return {"applicability": "safe", "message": "Remove",
                "edits": [{"content": "", "location": {"row": first, "column": column}, "end_location": {"row": last, "column": end_column}}]}

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_an_edit_that_ends_before_it_starts_or_starts_before_line_one_is_not_planned(self):
        root = self.repo(self.FILES)
        items = [ruff_item(root, "app/mod.py", "F401", 1, fix=delete_lines(1)),
                 ruff_item(root, "app/mod.py", "F401", 2, fix=self.fix_with_rows(500, 1)),
                 ruff_item(root, "app/mod.py", "F401", 3, fix=self.fix_with_rows(0, 0, end_column=2))]
        code, out, err, plan = self.ruff_plan(root, items)
        self.assertEqual(code, 0, err)
        self.assertEqual(batched(plan), {("app/mod.py", 1)})
        self.assertEqual(set(manual(plan)), {("app/mod.py", 2), ("app/mod.py", 3)})
        for batch in plan["batches"]:
            self.assertEqual(batch["counts"]["changed_lines"], 1)
            self.assertTrue(all(site["changed_lines"] >= 1 for site in batch["sites"]))
        self.assertTrue(all(site["changed_lines"] >= 0 for site in plan["manual"]))

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_sites_with_impossible_spans_cannot_open_room_under_the_line_cap(self):
        files = {**PROJECT, "app/a.py": "import os\n", "app/b.py": "import os\nimport sys\n", "tests/test_a.py": "from a import x\n",
                 "tests/test_b.py": "from b import x\n"}
        root = self.repo(files)
        items = [ruff_item(root, "app/a.py", "F401", 1, fix=self.fix_with_rows(900, 1)),
                 ruff_item(root, "app/b.py", "F401", 1, fix=delete_lines(1)), ruff_item(root, "app/b.py", "F401", 2, fix=delete_lines(2))]
        code, out, err, plan = self.ruff_plan(root, items, "F401", "--max-lines", "2")
        self.assertEqual(code, 0, err)
        self.assertEqual(batched(plan), {("app/b.py", 1), ("app/b.py", 2)})
        self.assertIn(("app/a.py", 1), manual(plan))

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_report_of_the_wrong_shape_is_a_refusal_with_exit_three_not_a_traceback(self):
        root = self.repo(self.FILES)
        good = ruff_item(root, "app/mod.py", "F401", 1, fix=delete_lines(1))
        for name, output in (("null", "null"), ("an object", '{"a": 1}'), ("numbers", "[1, 2]"), ("a null entry", "[null]"),
                             ("no filename", '[{"code": "F401"}]'), ("a filename that is a number", json.dumps([dict(good, filename=5)])),
                             ("a location that is a number", json.dumps([dict(good, location=1)]))):
            with self.subTest(name):
                code, out, err, plan = self.ruff_plan(root, output)
                self.assertEqual(code, 3, err)
                self.assertNotIn("Traceback", err)
                self.assertIsNone(plan)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_the_same_holds_for_eslint_and_ast_grep(self):
        root = self.repo({"eslint.config.js": "module.exports = [];\n", "web/package.json": '{"scripts": {"test": "jest"}}\n',
                          "app/a.py": "print(1)\n"})
        self.shim("eslint", "[1]")
        checks = self.checks_file({"id": "rule-x-001", "method": "eslint", "ref": "no-var"})
        code, out, err, plan = self.run_plan(root, "--allow-repo-code", checks=checks)
        self.assertEqual((code, "Traceback" in err), (3, False), err)
        self.shim("ast-grep", "[1]", version="ast-grep 0.51.0")
        checks = self.checks_file({"id": "rule-x-001", "method": "ast-grep", "ref": "rule.yml"})
        Path(checks).with_name("rule.yml").write_text("id: r\nlanguage: Python\nrule:\n  pattern: print($A)\nfix: log($A)\n")
        code, out, err, plan = self.run_plan(root, checks=checks)
        self.assertEqual((code, "Traceback" in err), (3, False), err)


# ---- F-7: the JavaScript import scan stays linear on hostile test files ---------------------------------------------------

class HostileTestFile(Review):
    BUDGET = 8  # seconds for the whole run; the linear scan takes well under one, the quadratic one 13 on the first case

    def run_with(self, text, name="web/hostile.test.js", extra=None):
        files = {**PROJECT, "app/mod.py": "import os\n", "tests/test_mod.py": "from mod import x\n", name: text, **(extra or {})}
        root = self.repo(files)
        started = time.monotonic()
        code, out, err, plan = self.ruff_plan(root, [ruff_item(root, "app/mod.py", "F401", 1, fix=delete_lines(1))], timeout=60)
        took = time.monotonic() - started
        self.assertEqual(code, 0, err)
        return plan, took

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_test_file_that_is_one_import_keyword_after_another_does_not_stall_the_plan(self):
        plan, took = self.run_with("import " * 20000)
        self.assertLess(took, self.BUDGET)
        self.assertEqual(batched(plan), {("app/mod.py", 1)})

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_test_file_of_unterminated_block_comments_does_not_stall_the_plan(self):
        plan, took = self.run_with("/* " * 40000)
        self.assertLess(took, self.BUDGET)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_long_import_list_still_resolves_to_its_module(self):
        names = ", ".join(f"name{n}" for n in range(400))  # far past any small fixed bound on the text before `from`
        files = {"web/package.json": '{"scripts": {"test": "jest"}}\n'}
        root = self.repo({"eslint.config.js": "module.exports = [];\n", **files, "web/a.js": "var a = 1;\n",
                          "web/t/a.spec.ts": f"import {{ {names} }} from '../a.js';\n"})
        self.shim("eslint", [{"filePath": os.path.join(root, "web/a.js"), "errorCount": 1, "messages": [
            {"ruleId": "no-var", "severity": 2, "message": "m", "line": 1, "column": 1, "endLine": 1, "endColumn": 4,
             "fix": {"range": [0, 3], "text": "let"}}]}])
        checks = self.checks_file({"id": "rule-x-001", "method": "eslint", "ref": "no-var"})
        code, out, err, plan = self.run_plan(root, "--allow-repo-code", checks=checks)
        self.assertEqual(code, 0, err)
        self.assertEqual(batched(plan), {("web/a.js", 1)})
        (site,) = plan["batches"][0]["sites"]
        self.assertEqual(site["tested_by"], "imported by web/t/a.spec.ts")

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_comments_are_still_ignored_when_reading_imports(self):
        root = self.repo({"eslint.config.js": "module.exports = [];\n", "web/package.json": '{"scripts": {"test": "jest"}}\n',
                          "web/a.js": "var a = 1;\n",
                          "web/t/x.spec.js": "/* import a from '../a' */\n// import b from '../a'\nconst y = 1;\n/*/ import c from '../a' */\n/* unterminated import z from '../a'\n"})
        self.shim("eslint", [{"filePath": os.path.join(root, "web/a.js"), "errorCount": 1, "messages": [
            {"ruleId": "no-var", "severity": 2, "message": "m", "line": 1, "column": 1, "endLine": 1, "endColumn": 4,
             "fix": {"range": [0, 3], "text": "let"}}]}])
        checks = self.checks_file({"id": "rule-x-001", "method": "eslint", "ref": "no-var"})
        code, out, err, plan = self.run_plan(root, "--allow-repo-code", checks=checks)
        self.assertEqual(code, 0, err)
        self.assertEqual(batched(plan), set())


# ---- F-9: a PATH entry that points into the repository is the repository's program, not a tool ---------------------------

class ToolInsideRepository(Review):
    def build(self):
        self.marker = self.scratch / "TOOL-RAN"
        script = f"#!/bin/sh\ntouch '{self.marker}'\necho '[]'\n"
        files = {**PROJECT, "app/mod.py": "import os\n", "tests/test_mod.py": "x = 1\n", "bin/ruff": script}
        root = self.repo(files)
        os.chmod(os.path.join(root, "bin/ruff"), 0o755)
        git(root, "add", "-A")
        git(root, "commit", "-q", "-m", "make the script executable")
        return root

    def plan(self, root, entry, cwd=None):
        checks = self.checks_file({"id": "rule-x-001", "method": "ruff", "ref": "F401"})
        return self.run_plan(root, checks=checks, path_dirs=[entry], exclusive=True, cwd=cwd)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_tool_the_path_reaches_inside_the_repository_is_not_run(self):
        root = self.build()
        for entry, cwd in ((os.path.join(root, "bin"), None), ("bin", root), (os.path.join(root, "..", Path(root).name, "bin"), None)):
            with self.subTest(entry=entry):
                code, out, err, plan = self.plan(root, entry, cwd)
                self.assertEqual(code, 3, err)
                self.assertFalse(self.marker.exists(), "the repository's own program ran")
                self.assertIsNone(plan)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_tool_elsewhere_in_the_repository_than_the_scanned_folder_is_not_run_either(self):
        self.marker = self.scratch / "TOOL-RAN"
        script = f"#!/bin/sh\ntouch '{self.marker}'\necho '[]'\n"
        top = self.repo({"pkg/pyproject.toml": PROJECT["pyproject.toml"], "pkg/app/mod.py": "import os\n", "pkg/tests/test_mod.py": "x = 1\n",
                         "tools/ruff": script})
        os.chmod(os.path.join(top, "tools/ruff"), 0o755)
        git(top, "add", "-A")
        git(top, "commit", "-q", "-m", "make the script executable")
        code, out, err, plan = self.plan(os.path.join(top, "pkg"), os.path.join(top, "tools"))
        self.assertEqual(code, 3, err)
        self.assertFalse(self.marker.exists(), "the repository's own program ran")

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_symlink_on_the_path_that_leads_into_the_repository_is_not_run_either(self):
        root = self.build()
        os.symlink(os.path.join(root, "bin", "ruff"), self.bin / "ruff")
        code, out, err, plan = self.plan(root, str(self.bin))
        self.assertEqual(code, 3, err)
        self.assertFalse(self.marker.exists(), "the repository's own program ran")


# ---- F-3b: a test counts only when the runner of the one test command would collect it by name -----------------------------

class RunnerDiscovery(Review):
    # Oracles: unittest's documented discovery (default pattern test*.py, -p, -s) and the real unittest in UnittestDiscovery below;
    # pytest's documented names (test_*.py, *_test.py; conftest.py is configuration); jest's (*.test.*, *.spec.*, files under __tests__).
    PYTEST = {"pyproject.toml": "[project]\nname = 'shop'\nversion = '1'\n", "conftest.py": "import pytest\n"}
    UT = "import unittest\n"
    UNITTEST = {"pyproject.toml": PROJECT["pyproject.toml"]}
    JEST = {"web/package.json": '{"name": "web", "scripts": {"test": "jest"}}\n', "eslint.config.js": "module.exports = [];\n"}

    def expect(self, files, expected, command=None, path="app/mod.py", tool="ruff"):
        plan, was_batched, alone = self.verdict(files, path, tool)
        if command is not None:
            self.assertEqual(plan["tests"]["command"], command)
        self.assertEqual(was_batched, expected, (plan["tests"], alone))
        if not expected:
            self.assertIsNotNone(alone)
            self.assertFalse(alone["tested"])
            self.assertIn("test command", alone["why"])

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_module_only_a_helper_under_tests_imports_is_not_tested_under_pytest(self):
        mod = {"app/mod.py": "import os\n", "tests/test_other.py": "x = 1\n", **self.PYTEST}
        self.expect({**mod, "tests/helpers.py": "from mod import x\n"}, False, "python -m pytest -q")
        self.expect({**mod, "tests/fixplan_support.py": "from mod import x\n"}, False)
        self.expect({**mod, "tests/conftest.py": "from mod import x\n"}, False)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_pytest_configuration_makes_tested_unknown_and_no_configuration_leaves_it_credited(self):
        # Oracle: pytest's documented configuration files and keys (testpaths, python_files, addopts, ... change what runs). The review's own
        # case: testpaths narrows the run to tests/unit, so tests/integration/test_a.py is not run by `python -m pytest -q`.
        base = {"pkg/a.py": "import os\n", "tests/integration/test_a.py": "from pkg.a import x\n", "conftest.py": "import pytest\n",
                **self.UNITTEST}
        narrowing = '[project]\nname = \'shop\'\nversion = \'1\'\n\n[tool.pytest.ini_options]\ntestpaths = ["tests/unit"]\n'
        configured = {
            "pyproject.toml tool.pytest.ini_options": {"pyproject.toml": narrowing},
            "pyproject.toml tool.pytest": {"pyproject.toml": "[project]\nname = 'shop'\nversion = '1'\n\n[tool.pytest]\naddopts = '-x'\n"},
            "pytest.ini": {"pytest.ini": "[pytest]\ntestpaths = tests/unit\n"},
            ".pytest.ini": {".pytest.ini": "[pytest]\ntestpaths = tests/unit\n"},
            "tox.ini": {"tox.ini": "[pytest]\ntestpaths = tests/unit\n"},
            "setup.cfg": {"setup.cfg": "[tool:pytest]\ntestpaths = tests/unit\n"},
        }
        for name, extra in configured.items():
            with self.subTest(name):
                self.expect({**base, **extra}, False, "python -m pytest -q", path="pkg/a.py")
        for name, extra in (("none", {}), ("a tox.ini with no pytest section", {"tox.ini": "[tox]\nenvlist = py\n"}),
                            ("a setup.cfg with no pytest section", {"setup.cfg": "[metadata]\nname = shop\n"})):
            with self.subTest(name):
                self.expect({**base, **extra}, True, "python -m pytest -q", path="pkg/a.py")

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_pytest_configuration_above_the_package_makes_tested_unknown_too(self):
        files = {"pytest.ini": "[pytest]\ntestpaths = other\n", "svc/pyproject.toml": self.UNITTEST["pyproject.toml"], "svc/conftest.py": "import pytest\n",
                 "svc/pkg/a.py": "import os\n", "svc/tests/test_a.py": "from pkg.a import x\n"}
        self.expect(files, False, "python -m pytest -q", path="svc/pkg/a.py")
        del files["pytest.ini"]
        self.expect(files, True, "python -m pytest -q", path="svc/pkg/a.py")

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_module_a_test_file_pytest_collects_imports_is_tested(self):
        mod = {"app/mod.py": "import os\n", **self.PYTEST}
        self.expect({**mod, "tests/test_x.py": "from mod import x\n"}, True, "python -m pytest -q")
        self.expect({**mod, "tests/x_test.py": "from mod import x\n"}, True)
        self.expect({**mod, "tests/helpers.py": "from mod import x\n", "tests/test_x.py": "from mod import x\n"}, True)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_module_only_a_helper_imports_is_not_tested_under_unittest(self):
        files = {**self.UNITTEST, "app/mod.py": "import os\n", "tests/helpers.py": self.UT + "from mod import x\n", "tests/test_y.py": self.UT}
        self.expect(files, False, "python -m unittest discover -s tests")
        self.expect({**files, "tests/test_x.py": self.UT + "from mod import x\n"}, True)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_the_pattern_in_the_command_decides_which_tests_count(self):
        mod = {**self.UNITTEST, "app/mod.py": "import os\n"}
        self.expect({**mod, "tests/mod_test.py": self.UT + "from mod import x\n"}, True, "python -m unittest discover -s tests -p '*_test.py'")
        self.expect({**mod, "tests/helpers.py": self.UT + "from mod import x\n", "tests/other_test.py": self.UT}, False,
                    "python -m unittest discover -s tests -p '*_test.py'")
        # both kinds of name: the command's pattern is *test*.py, which collects a name that starts and one that ends with test
        both = {**mod, "tests/test_a.py": self.UT, "tests/b_test.py": self.UT + "from mod import x\n"}
        self.expect(both, True, "python -m unittest discover -s tests -p '*test*.py'")

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_commands_joined_by_and_are_each_asked(self):
        files = {**self.UNITTEST, "app/mod.py": "import os\n", "tests/api/test_a.py": self.UT, "tests/unit/test_b.py": self.UT + "from mod import x\n",
                 "tests/api/helpers.py": self.UT + "from mod import x\n"}
        self.expect(files, True, "python -m unittest discover -s tests/api && python -m unittest discover -s tests/unit")
        files = {**self.UNITTEST, "app/mod.py": "import os\n", "tests/api/test_a.py": self.UT, "tests/unit/test_b.py": self.UT,
                 "tests/unit/helpers.py": self.UT + "from mod import x\n"}
        self.expect(files, False)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_any_jest_or_vitest_configuration_makes_tested_unknown_and_no_configuration_leaves_it_credited(self):
        # Oracle: jest's and vitest's documented configuration (jest.config.*, a "jest" key in package.json, vitest.config.*, vite.config.*,
        # vitest.workspace.*, vitest.projects.*): testMatch, roots, include, exclude and projects change which files run. The review's case:
        # testMatch narrows the run to tests/**/*.test.js, so src/a.test.js is not run by `npm run test`.
        path = "web/src/a.js"
        base = {"eslint.config.js": "module.exports = [];\n", "web/src/a.js": "var a = 1;\n", "web/src/a.test.js": "require('./a');\n"}
        jest = {"web/package.json": '{"name": "web", "scripts": {"test": "jest"}}\n'}
        vitest = {"web/package.json": '{"name": "web", "scripts": {"test": "vitest run"}}\n'}
        narrowing = "module.exports = { testMatch: ['<rootDir>/tests/**/*.test.js'] };\n"
        self.expect({**base, **jest}, True, "npm run test", path, "eslint")
        self.expect({**base, **vitest}, True, "npm run test", path, "eslint")
        cases = {
            "jest.config.js": {**jest, "web/jest.config.js": narrowing},
            "jest.config.ts": {**jest, "web/jest.config.ts": "export default {};\n"},
            "a jest key in package.json": {"web/package.json": '{"name": "web", "scripts": {"test": "jest"}, "jest": {"roots": ["tests"]}}\n'},
            "vitest.config.ts": {**vitest, "web/vitest.config.ts": "export default {};\n"},
            "vite.config.ts": {**vitest, "web/vite.config.ts": "export default {};\n"},
            "vitest.workspace.ts": {**vitest, "web/vitest.workspace.ts": "export default ['packages/*'];\n"},
            "vitest.projects.ts": {**vitest, "web/vitest.projects.ts": "export default [];\n"},
            "a configuration above the package": {**jest, "jest.config.js": narrowing},
        }
        for name, files in cases.items():
            with self.subTest(name):
                self.expect({**base, **files}, False, "npm run test", path, "eslint")

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_jest_collects_dot_test_and_dot_spec_names_and_files_under_dunder_tests(self):
        js = {**self.JEST, "web/src/a.js": "var a = 1;\n"}
        path = "web/src/a.js"
        self.expect({**js, "web/src/a.test.js": "require('./a');\n"}, True, path=path, tool="eslint")
        self.expect({**js, "web/src/a.spec.ts": "import './a';\n"}, True, path=path, tool="eslint")
        self.expect({**js, "web/src/__tests__/util.js": "require('../a');\n"}, True, path=path, tool="eslint")
        self.expect({**js, "web/tests/helpers.js": "require('../src/a');\n"}, False, path=path, tool="eslint")
        self.expect({**js, "web/tests/setup-test.js": "require('../src/a');\n"}, False, path=path, tool="eslint")


    def with_script(self, body, test_file, tool="eslint"):
        files = {"web/package.json": json.dumps({"name": "web", "scripts": {"test": body}}), "eslint.config.js": "module.exports = [];\n",
                 "web/src/a.js": "var a = 1;\n", test_file: "require('../a');\n" if "__tests__" in test_file else "require('./a');\n"}
        return self.verdict(files, "web/src/a.js", tool)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_javascript_tests_count_only_when_the_test_script_names_the_runner_that_collects_them(self):
        # Oracle: the defaults of the runners' own documentation (jest testMatch, vitest include) and mocha's default spec, ./test/*.js.
        cases = [  # script body, test file, collected
            ("jest", "web/src/a.test.js", True), ("jest --coverage", "web/src/a.spec.tsx", True), ("npx jest --ci", "web/src/a.test.js", True),
            ("vitest run", "web/src/a.test.js", True), ("vitest run", "web/src/a.spec.ts", True),
            ("mocha", "web/src/a.test.js", False), ("node --test", "web/src/a.test.js", False), ("node scripts/test.js", "web/src/a.test.js", False),
            ("react-scripts test", "web/src/a.test.js", False), ("mocha --reporter jest-reporter", "web/src/a.test.js", False),
            ("jest && vitest run", "web/src/a.test.js", False), ("jest --ci", "web/src/a.test.js", True),
            ("jest src/legacy", "web/src/a.test.js", False), ("jest --testPathPattern=integration", "web/src/a.test.js", False),
            ("jest --config jest.other.js", "web/src/a.test.js", False), ("vitest run --dir packages/a", "web/src/a.test.js", False),
            ("echo jest", "web/src/a.test.js", False), ("jest --version", "web/src/a.test.js", False),
            ("npm run test:jest", "web/src/a.test.js", False), ("jest; echo done", "web/src/a.test.js", False),
            ("jest | tee out.txt", "web/src/a.test.js", False), ("jest run", "web/src/a.test.js", False),
            ("jest --coverage && echo ok", "web/src/a.test.js", False),
            ("jest", "web/src/a.test.mjs", False), ("jest", "web/src/a.test.cjs", False), ("jest", "web/src/a.test.mts", False),
            ("vitest run", "web/src/a.test.mjs", True), ("vitest run", "web/src/a.test.cts", True),
            ("jest", "web/src/__tests__/util.js", True), ("jest", "web/src/__tests__/util.mjs", False),
            ("vitest run", "web/src/__tests__/util.js", False),
        ]
        for body, test_file, collected in cases:
            with self.subTest(body=body, test=test_file):
                plan, was_batched, alone = self.with_script(body, test_file)
                self.assertEqual(was_batched, collected, plan["tests"])
                if not collected:
                    self.assertIsNotNone(alone)
                    self.assertFalse(alone["tested"])

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_lint_or_typecheck_script_is_not_a_test_command_and_collects_nothing(self):
        # Oracle: npm's own meaning of the scripts: `lint` and `typecheck` run no test file, whatever the files are named.
        for script in ("lint", "typecheck"):
            with self.subTest(script):
                files = {"web/package.json": '{"name": "web", "scripts": {"%s": "tool ."}}\n' % script, "eslint.config.js": "module.exports = [];\n",
                         "web/src/a.js": "var a = 1;\n", "web/src/a.test.js": "require('./a');\n"}
                plan, was_batched, alone = self.verdict(files, "web/src/a.js", "eslint")
                self.assertIsNone(plan["tests"]["command"])
                self.assertIn("lint or typecheck", plan["tests"]["note"])
                self.assertFalse(was_batched)
                self.assertEqual(plan["batches"], [])
                self.assertIsNotNone(alone)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_next_to_a_test_script_a_lint_script_does_not_make_two_commands(self):
        files = {"web/package.json": '{"name": "web", "scripts": {"test": "jest", "lint": "eslint ."}}\n', "eslint.config.js": "module.exports = [];\n",
                 "web/src/a.js": "var a = 1;\n", "web/src/a.test.js": "require('./a');\n"}
        plan, was_batched, alone = self.verdict(files, "web/src/a.js", "eslint")
        self.assertEqual(plan["tests"]["command"], "npm run test")
        self.assertTrue(was_batched)


class UnittestDiscovery(FixCase):
    """The plan's reading of `python -m unittest discover` against the real one, file by file."""
    FILES = ["test_top.py", "pkgs/test_p.py", "tests/test_a.py", "tests/mod_test.py", "tests/helpers.py", "tests/test-dash.py", "tests/check_c.py",
             "other/test_z.py", "other/z_test.py"]
    COMMANDS = ["discover", "discover -s tests", "discover -s tests -p '*_test.py'", "discover -s tests --pattern 'check*.py'",
                "discover -s other", "discover -s other -p '*_test.py'", "discover -p '*_test.py' -s tests",
                "discover -s tests -p 'test*.py' && python -m unittest discover -s other -p '*_test.py'"]
    TEST = "import unittest\n\n\nclass T(unittest.TestCase):\n    def test_it(self):\n        pass\n"

    def collected(self, folder, command):
        names = set()
        for part in command.split(" && "):
            argv = [sys.executable, "-B", *shlex.split(part)[1:], "-v"]
            done = subprocess.run(argv, cwd=folder, capture_output=True, text=True, env=dict(os.environ, PYTHONDONTWRITEBYTECODE="1"))
            names |= {name.rsplit(".", 1)[-1] for name in re.findall(r"\(([\w.]+)\.T[.)]", done.stderr)}
        return names

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_the_plan_collects_the_files_unittest_runs_and_no_others(self):
        folder = self.repo({**{path: self.TEST for path in self.FILES}, "pkgs/__init__.py": ""})
        by_module = {os.path.basename(path)[:-3]: path for path in self.FILES if "-" not in path}
        for command in self.COMMANDS:
            text = "python -m unittest " + command
            with self.subTest(text):
                ran = {by_module[name] for name in self.collected(folder, text)}
                self.assertTrue(ran, "the oracle ran nothing; the case is broken")
                asked = {path for path in self.FILES if _fixrisk.discovers({"command": text, "root": "."}, path, set(self.FILES) | {"pkgs/__init__.py"})}
                self.assertEqual(asked, ran)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_command_in_a_folder_collects_only_what_lies_under_it(self):
        command = {"command": "python -m unittest discover", "root": "svc"}
        tracked = {"svc/tests/__init__.py"}
        self.assertTrue(_fixrisk.discovers(command, "svc/tests/test_a.py", tracked))
        self.assertFalse(_fixrisk.discovers(command, "tests/test_a.py", tracked))
        self.assertFalse(_fixrisk.discovers(command, "svc2/tests/test_a.py", tracked))
        self.assertFalse(_fixrisk.discovers(command, "svc/tests/test_a.py", set()))

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_npm_run_test_collects_nothing_without_a_known_runner(self):
        for runner in (None, "mocha", ""):
            with self.subTest(runner=runner):
                command = {"command": "npm run test", "root": ".", "runner": runner}
                self.assertFalse(_fixrisk.discovers(command, "web/a.test.js", set()))
        self.assertFalse(_fixrisk.discovers({"command": "npm run test", "root": "."}, "web/a.test.js", set()))
        self.assertTrue(_fixrisk.discovers({"command": "npm run test", "root": ".", "runner": "jest"}, "web/a.test.js", set()))

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_command_the_plan_cannot_read_collects_nothing(self):
        for text in ("make test", "go test ./...", "cargo test", "python -m unittest", "python -m unittest discover tests",
                     "python -m unittest discover -x", "python -m unittest discover -p", "python -m pytest -k slow",
                     "python -m pytest tests", "python -m nose", "pytest", "python -m unittest discover -p 'unclosed", "",
                     "npm run lint", "npm run typecheck", "pnpm run lint", "npm test", "npm run test:unit"):
            with self.subTest(text):
                for path in ("tests/test_a.py", "web/a.test.js"):
                    for runner in ("jest", "pytest"):
                        self.assertFalse(_fixrisk.discovers({"command": text, "root": ".", "runner": runner}, path, {"tests/__init__.py"}))

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_pytest_collects_nothing_unless_the_plan_found_no_configuration_for_it(self):
        for runner, expected in (("pytest", True), (None, False), ("jest", False)):
            with self.subTest(runner=runner):
                command = {"command": "python -m pytest -q", "root": ".", "runner": runner}
                self.assertEqual(_fixrisk.discovers(command, "tests/test_a.py", set()), expected)


# ---- F-8: names the plan will not edit, and the classifier every other script uses stays as it was ----------------------------

def inventory_classes(path):
    done = subprocess.run([sys.executable, "-B", str(SCRIPTS / "inventory.py"), str(path)], capture_output=True, text=True)
    assert done.returncode == 0, done.stderr
    return {name: count for name, count in json.loads(done.stdout)["classes"].items() if count}


class FileNames(Review):
    # The oracle is a list written down from how projects name their files, not read from the plan's patterns.
    TESTS = ["app/tests.py", "app/test.py", "pkg/foo_tests.py", "src/FooTest.java", "src/FooTests.cs", "lib/foo_spec.rb",
             "web/foo-test.js", "web/foo_test.js", "web/foo-spec.js", "app/Tests.kt"]
    VENDORED = ["a/_vendor/x.py", "pkg/extern/x.c", "pkg/external/x.py", "pkg/deps/x.py", ".tox/py/x.py", "lib/site_packages/x.py"]
    GENERATED = ["build/x.py", "app/Build/x.py", "out/x.js", "target/x.rs", "gen/x.go", "app/models_generated.py", "api/types.gen.go"]
    GENERATED_BY_HEADER = {"app/migrations/0001_initial.py": "# Generated by Django 4.2 on 2026-01-01\nimport os\n",
                           "typings/x.pyi": "# @generated\nimport os\n", "lib/api.py": "# DO NOT EDIT\nimport os\n",
                           "lib/schema.py": "# This file is auto-generated.\nimport os\n"}
    SOURCE = ["app/contest.py", "app/latest.py", "app/protest.py", "src/Contest.java", "src/Latest.java", "app/utils.py",
              "src/builder/x.py", "src/output.py", "src/gender.py", "app/target_info.py", "app/outside.py", "src/dependency.py",
              "app/external_api.py", "app/attest.py", "src/testing_utils.py", "typings/y.pyi"]

    def plan_for(self, paths, texts=None):
        files = {**PROJECT, "app/mod.py": "import os\n", "tests/test_mod.py": "from mod import x\n",
                 **{path: (texts or {}).get(path, "import os\n") for path in paths}}
        root = self.repo(files)
        items = [ruff_item(root, path, "F401", 1, fix=delete_lines(1)) for path in list(paths) + ["app/mod.py"]]
        code, out, err, plan = self.ruff_plan(root, items)
        self.assertEqual(code, 0, err)
        return plan

    def assert_left_out_as(self, paths, kind, texts=None):
        plan = self.plan_for(paths, texts)
        listed = set(batched(plan)) | set(single(plan)) | set(manual(plan))
        self.assertEqual(batched(plan), {("app/mod.py", 1)})
        self.assertEqual({path for path, _ in listed} & set(paths), set(), "the plan offers a file it must leave out")
        self.assertEqual(plan["counts"]["excluded"], {kind: len(paths)})

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_names_that_mark_a_test_are_left_out_as_tests(self):
        self.assert_left_out_as(self.TESTS, "test")

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_folders_that_hold_a_vendored_copy_are_left_out_as_vendored(self):
        self.assert_left_out_as(self.VENDORED, "vendored")

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_build_output_folders_and_generated_names_are_left_out_as_generated(self):
        self.assert_left_out_as(self.GENERATED, "generated")

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_file_that_says_in_its_first_lines_that_it_was_generated_is_left_out_as_generated(self):
        self.assert_left_out_as(list(self.GENERATED_BY_HEADER), "generated", self.GENERATED_BY_HEADER)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_ordinary_names_that_only_look_like_those_stay_in_the_plan(self):
        plan = self.plan_for(self.SOURCE)
        planned = {path for path, _ in set(batched(plan)) | set(single(plan)) | set(manual(plan))}
        self.assertEqual(planned, set(self.SOURCE) | {"app/mod.py"})
        self.assertEqual(plan["counts"]["excluded"], {})

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_header_far_below_the_top_of_a_file_does_not_make_it_generated(self):
        plan = self.plan_for(["app/late.py"], {"app/late.py": "import os\n" + "x = 1\n" * 200 + "# Generated by hand\n"})
        self.assertIn(("app/late.py", 1), single(plan))


class OtherScriptsKeepTheirCounts(FixCase):
    """A file under `external/` or `build/` is source to inventory.py, detect.py and conventions.py; only the plan leaves it out."""
    FILES = {"src/app/external/client.py": "try:\n    int('1')\nexcept Exception:\n    pass\nexcept ValueError:\n    pass\n" + snake_defs(2, "a"),
             "pkg/build/steps.py": "try:\n    int('1')\nexcept Exception:\n    pass\nexcept ValueError:\n    pass\n" + snake_defs(1, "b")}

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_inventory_counts_them_as_source(self):
        self.assertEqual(inventory_classes(self.repo(self.FILES)), {"source": 2})

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_detect_reports_the_dead_handler_in_both(self):
        root = self.repo(self.FILES)
        done = subprocess.run([sys.executable, "-B", str(SCRIPTS / "detect.py"), root, "--checks", str(CATALOG / "python.yaml"),
                               "--skip-tool", "ruff", "--skip-tool", "ast-grep"], capture_output=True, text=True)
        self.assertEqual(done.returncode, 2, done.stderr)  # ruff and ast-grep skipped at the request: inconclusive, though py-err-005 reports
        check = {c["id"]: c for c in json.loads(done.stdout)["checks"]}["py-err-005"]
        self.assertEqual(sorted(site["file"] for site in check["sites"]), sorted(self.FILES))

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_conventions_counts_the_functions_in_both(self):
        code, data, err = run_conventions(Path(self.repo(self.FILES)))
        self.assertEqual(code, 0, err)
        found = {p["id"]: p for p in data["practices"]}["py-conv-function-case-001"]
        self.assertEqual((found["sites"]["total"], found["sites"]["files_follow"]), (3, 2))

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_the_plan_alone_leaves_them_out(self):
        root = self.repo({**PROJECT, **self.FILES, "app/mod.py": "import os\n", "tests/test_mod.py": "from mod import x\n"})
        items = [ruff_item(root, path, "F401", 1, fix=delete_lines(1)) for path in list(self.FILES) + ["app/mod.py"]]
        code, out, err, plan = self.run_with_shim(root, items)
        self.assertEqual(code, 0, err)
        self.assertEqual(batched(plan), {("app/mod.py", 1)})
        self.assertEqual(plan["counts"]["excluded"], {"vendored": 1, "generated": 1})

    def run_with_shim(self, root, items):
        self.shim("ruff", items)
        return self.run_plan(root, checks=self.checks_file({"id": "rule-x-001", "method": "ruff", "ref": "F401"}))


if __name__ == "__main__":
    unittest.main()
