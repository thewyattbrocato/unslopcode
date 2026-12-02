"""The edges of a project-written Node check: selfcheck lints it, the fix planner and the exporter refuse to treat it as more.

A Node check is report-only. It has no fix, so `fixplan.py` refuses its rule; it is run by detect and not by a check
command, so `export.py` refuses to export it as an enforced rule; and `selfcheck.py` allows a shipped one to import only
Node's built-in modules that cannot reach the network, start a program or run text as code. Each test runs the real
command line on a throwaway copy of this repository or on a repository it built.
"""
# Assisted-by: Claude Code (agent worker), approved by the project owner
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from helpers import SCRIPTS, SKILL, TempTree
import _config
import toolskip
from gitrepo import RepoCase
from nodecheck import script_of
from samples import ledger as make_ledger, mutated, rule
from test_export import ExportCase

CATALOG = SKILL / "assets" / "catalog" / "typescript.yaml"
COPY = f"{_config.LEDGER_DIR}/checks/ts-merge-001.mjs"


class FixPlannerRefuses(RepoCase):
    def test_the_fix_planner_refuses_a_node_check_and_writes_no_plan(self):
        root = self.repo({"src/a.ts": "export const a = 1;\n"})
        subprocess.run(["git", "-C", root, "-c", "user.email=a@b.c", "-c", "user.name=n", "commit", "-qm", "x"], check=True)
        with tempfile.TemporaryDirectory() as scratch:
            plan = Path(scratch) / "plan.json"
            done = subprocess.run(
                [sys.executable, "-B", str(SCRIPTS / "fixplan.py"), root, "--rule", "ts-merge-001", "--allow-unrecorded",
                 "--checks", str(CATALOG), "--json", str(plan)], capture_output=True, text=True, timeout=120)
            self.assertEqual(done.returncode, 2, done.stderr)
            self.assertIn("no automatic fix", done.stderr)
            self.assertIn("Node check", done.stderr)
            self.assertFalse(plan.exists())


class ExportRefuses(ExportCase):
    def ledger_with(self, check_command, tier="enforced"):
        node_rule = rule(id="ts-merge-001", tier=tier, detection={"method": "script", "ref": COPY})
        self.put_ledger(mutated(make_ledger(node_rule), lambda d: d["export"].update(check_command=check_command)))

    def copy_script(self):
        target = self.root / COPY
        target.parent.mkdir(parents=True)
        shutil.copy(script_of(), target)

    def test_an_enforced_node_check_is_refused_whatever_the_check_command_says(self):
        self.copy_script()
        for command in (f"node {COPY} .", f"python3 {COPY} .", "ruff check src"):
            with self.subTest(command):
                self.ledger_with(command)
                status, _, err = self.export("--write")
                self.assertEqual(status, 1, err)
                self.assertIn("ts-merge-001: a Node check is run by detect and cannot be an enforced rule", err)
                self.assertFalse(self.exists("AGENTS.md"))

    def test_the_same_rule_accepted_as_instructed_exports(self):
        self.ledger_with("ruff check src", tier="instructed")
        status, _, err = self.export()
        self.assertEqual(status, 0, err)


@toolskip.skip_unless_on_path("node")
class SelfcheckLintsANodeCheck(TempTree):
    def selfcheck_with(self, extra):
        path = self.skill / "assets" / "catalog" / "typescript" / "ts-merge-001" / "check.mjs"
        text = path.read_text(encoding="utf-8")
        path.write_text(text.replace('import fs from "node:fs";\n', f'import fs from "node:fs";\n{extra}\n', 1), encoding="utf-8")
        return self.run_script("selfcheck.py")

    def test_the_shipped_check_passes_selfcheck(self):
        done = self.run_script("selfcheck.py")
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)

    def test_a_module_that_can_reach_the_network_or_start_a_program_is_refused(self):
        for module in ("node:net", "node:http", "node:https", "node:child_process", "node:dns", "node:worker_threads", "node:vm",
                       "node:dgram", "node:tls", "node:cluster", "node:module", "left-pad"):
            with self.subTest(module):
                self.setUp()
                done = self.selfcheck_with(f'import unused from "{module}";')
                self.assertEqual(done.returncode, 1, done.stdout + done.stderr)
                self.assertIn("ts-merge-001", done.stderr)
                self.assertIn(module, done.stderr)

    def test_a_sibling_file_is_refused(self):
        done = self.selfcheck_with('import helper from "./helper.mjs";')
        self.assertEqual(done.returncode, 1, done.stdout + done.stderr)
        self.assertIn("sibling", done.stderr)

    def test_code_run_from_text_and_the_network_by_name_are_refused(self):
        for line in ('const later = await import("node:fs");', 'const run = eval("1");', 'const make = new Function("return 1");',
                     'const load = require("node:fs");', 'const reply = await fetch("http://127.0.0.1/");',
                     'process.binding("fs");'):
            with self.subTest(line):
                self.setUp()
                done = self.selfcheck_with(line)
                self.assertEqual(done.returncode, 1, done.stdout + done.stderr)
                self.assertIn("ts-merge-001", done.stderr)


if __name__ == "__main__":
    unittest.main()
