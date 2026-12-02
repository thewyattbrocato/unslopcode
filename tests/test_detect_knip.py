"""detect runs knip (unused files and exports, TypeScript and JavaScript) as a separate process and reports sites.

Three catalog rules share one knip run: ts-dead-001 (exports nothing imports), ts-dead-003 (files nothing imports) and
ts-dep-001 (imports of undeclared packages and missing files). knip may load the repository's own configuration and plugins,
which is repository code, so it runs behind the same consent as eslint: the caller passes `--skip-tool knip` on a no.

Three groups, all through the real interface (the detect command line or detect.detect on a throwaway git repository):

- the sample project: the real knip, with its own output as the oracle. Skipped, and counted, when knip is not on PATH
  (tests/toolskip.py);
- the adapter's contract with a stand-in `knip` that prints what the real one prints;
- the absent, refused, crashed and skipped cases: inconclusive with a reason, exit 2, never clean.
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import textwrap
import unittest
from pathlib import Path

from gitrepo import RepoCase
from helpers import SCRIPTS, SKILL
from test_detect import DetectCase
import toolskip

import detect
import miniyaml

CATALOG = SKILL / "assets" / "catalog" / "typescript.yaml"
RULES = ("ts-dead-001", "ts-dead-003", "ts-dep-001")
PACKAGE = '{"name": "shop", "private": true, "type": "module"}\n'
# Counted by hand: format.ts line 5 is the unused export, legacy.ts is a file nothing imports.
INDEX = textwrap.dedent("""\
    import { formatPrice } from "./format.js";

    export function checkout(total: number): string {
      return formatPrice(total);
    }
    """)
FORMAT = textwrap.dedent("""\
    export function formatPrice(total: number): string {
      return `${total.toFixed(2)} EUR`;
    }

    export function formatLegacyPrice(total: number): string {
      return `EUR ${total}`;
    }
    """)
LEGACY = 'export const LEGACY = "old";\n'
SAMPLE = {"package.json": PACKAGE, "src/index.ts": INDEX, "src/format.ts": FORMAT, "src/legacy.ts": LEGACY}


def shipped_checks(directory, ids=RULES):
    """A checks file holding the shipped catalog's entries with these ids (the catalog as shipped, not a copy of it)."""
    entries = {entry["id"]: entry for entry in miniyaml.loads(CATALOG.read_text(encoding="utf-8"))}
    path = Path(directory) / "checks.yaml"
    path.write_text(miniyaml.dumps([entries[rule] for rule in ids]), encoding="utf-8")
    return path


def detect_cli(root, checks, *extra, path=None):
    env = dict(os.environ, **({"PATH": path} if path is not None else {}))
    return subprocess.run([sys.executable, "-B", str(SCRIPTS / "detect.py"), root, "--checks", str(checks), *extra],
                          capture_output=True, text=True, env=env, timeout=300)


def knip_oracle(root):
    """knip's own report for the project: {issue type: {(file, line)}}; a file has no line, so it is line 1."""
    done = subprocess.run([shutil.which("knip"), "--no-progress", "--reporter", "json", "--include", "files,exports,unlisted,unresolved"],
                          cwd=root, capture_output=True, text=True)
    found = {}
    for issue in json.loads(done.stdout)["issues"]:
        for kind in ("files", "exports", "unlisted", "unresolved"):
            for item in issue.get(kind, []):
                found.setdefault(kind, set()).add((issue["file"], item.get("line", 1)))
    return found


def sites(result, rule):
    (check,) = [item for item in result["checks"] if item["id"] == rule]
    return {(site["file"], site["line"]) for site in check["sites"]}


@toolskip.skip_unless_on_path("knip")
class SampleProject(RepoCase):
    """The real knip on a small TypeScript project, against knip's own output."""

    def setUp(self):
        self.root = self.repo(SAMPLE)
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.checks = shipped_checks(scratch.name)

    def detect(self, root=None):
        done = detect_cli(root or self.root, self.checks)
        self.assertTrue(done.stdout.strip(), done.stderr)
        return done, json.loads(done.stdout)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_the_unused_export_and_the_unused_file_are_listed_where_knip_puts_them(self):
        oracle = knip_oracle(self.root)
        self.assertEqual(oracle, {"exports": {("src/format.ts", 5)}, "files": {("src/legacy.ts", 1)}})
        done, result = self.detect()
        self.assertEqual((done.returncode, result["status"]), (1, "findings"), done.stderr)
        self.assertEqual(sites(result, "ts-dead-001"), oracle["exports"])
        self.assertEqual(sites(result, "ts-dead-003"), oracle["files"])
        self.assertEqual(sites(result, "ts-dep-001"), set())
        self.assertEqual({c["id"]: c["hits"] for c in result["checks"]}, {"ts-dead-001": 1, "ts-dead-003": 1, "ts-dep-001": 0})

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_removing_them_ends_the_findings_in_knip_and_in_detect(self):
        Path(self.root, "src", "format.ts").write_text(FORMAT.split("\n\n")[0] + "\n", encoding="utf-8")
        Path(self.root, "src", "legacy.ts").unlink()
        subprocess.run(["git", "-C", self.root, "add", "-A"], check=True)
        self.assertEqual(knip_oracle(self.root), {})
        done, result = self.detect()
        self.assertEqual((done.returncode, result["status"]), (0, "clean"), done.stderr)
        self.assertEqual(sum(check["hits"] for check in result["checks"]), 0)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_an_import_of_an_undeclared_package_is_listed_where_knip_puts_it(self):
        root = self.repo(dict(SAMPLE, **{"src/index.ts": 'import chalk from "chalk";\n' + INDEX}))
        oracle = knip_oracle(root)
        self.assertEqual(oracle["unlisted"] | oracle.get("unresolved", set()), {("src/index.ts", 1)})
        _, result = self.detect(root)
        self.assertEqual(sites(result, "ts-dep-001"), {("src/index.ts", 1)})

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_scope_narrows_what_is_reported_and_not_what_knip_reads(self):
        done = detect_cli(self.root, self.checks, "--scope", "src/legacy.ts")
        result = json.loads(done.stdout)
        self.assertEqual(sites(result, "ts-dead-003"), {("src/legacy.ts", 1)})
        self.assertEqual(sites(result, "ts-dead-001"), set())  # the export is outside the scope, and still counted as unused by knip


class Stub(DetectCase):
    """The adapter with a stand-in knip that prints what the real one prints."""

    FILES = {"package.json": PACKAGE, "src/a.ts": "x\n", "src/b.ts": "x\n", "src/c.ts": "x\n", "tests/a.test.ts": "x\n"}
    REPORT = {"issues": [
        {"file": "src/a.ts", "files": [{"name": "src/a.ts"}], "exports": [], "unlisted": [], "unresolved": []},
        {"file": "src/b.ts", "files": [], "exports": [{"name": "f", "line": 7, "col": 1, "pos": 9}, {"name": "g", "line": 9, "col": 1, "pos": 99}],
         "unlisted": [{"name": "chalk", "line": 2, "col": 1, "pos": 3}], "unresolved": [{"name": "./nope", "line": 3, "col": 1, "pos": 4}]},
        {"file": "tests/a.test.ts", "files": [], "exports": [{"name": "h", "line": 1, "col": 1, "pos": 0}], "unlisted": [], "unresolved": []},
    ]}
    EXPORTS = {"id": "ts-dead-001", "method": "knip", "ref": "--include exports"}
    FILES_RULE = {"id": "ts-dead-003", "method": "knip", "ref": "--include files"}
    DEPS = {"id": "ts-dep-001", "method": "knip", "ref": "--include unlisted,unresolved"}

    def run_detect(self, *rules, output=None, code=1, files=None, **options):
        root = self.repo(files or self.FILES)
        self.shim("knip", self.REPORT if output is None else output, code=code, version="6.44.2")
        return root, detect.detect(root, self.checks(*rules), **options)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_each_rule_keeps_its_own_issue_types_and_a_file_is_line_1(self):
        _, result = self.run_detect(self.EXPORTS, self.FILES_RULE, self.DEPS)
        self.assertEqual(sites(result, "ts-dead-001"), {("src/b.ts", 7), ("src/b.ts", 9)})
        self.assertEqual(sites(result, "ts-dead-003"), {("src/a.ts", 1)})
        self.assertEqual(sites(result, "ts-dep-001"), {("src/b.ts", 2), ("src/b.ts", 3)})
        counts = {c["id"]: (c["hits"], c["excluded"]) for c in result["checks"]}
        self.assertEqual(counts, {"ts-dead-001": (2, {"test": 1}), "ts-dead-003": (1, {}), "ts-dep-001": (2, {})})
        self.assertEqual((result["status"], result["tools"]["knip"]["version"]), ("findings", "6.44.2"))

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_line_knip_does_not_give_or_gives_badly_is_line_1(self):
        report = {"issues": [{"file": "src/b.ts", "exports": [{"name": "f"}, {"name": "g", "line": None}, {"name": "h", "line": 0},
                                                              {"name": "i", "line": "3"}, {"name": "j", "line": 12}]}]}
        _, result = self.run_detect(self.EXPORTS, output=report)
        (check,) = result["checks"]
        self.assertEqual((check["hits"], sites(result, "ts-dead-001")), (2, {("src/b.ts", 1), ("src/b.ts", 12)}))

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_knip_runs_once_with_the_union_of_the_issue_types_read_only_and_with_no_cache(self):
        self.run_detect(self.EXPORTS, self.FILES_RULE, self.DEPS)
        (argv,) = self.argv_log("knip")
        self.assertEqual(argv[:4], ["--no-progress", "--reporter", "json", "--include"])
        self.assertEqual(sorted(argv[4].split(",")), ["exports", "files", "unlisted", "unresolved"])
        self.assertEqual(len(argv), 5)
        for flag in ("--fix", "--allow-remove-files", "--cache", "--format", "--no-exit-code"):
            self.assertNotIn(flag, argv)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_an_issue_type_no_rule_asks_for_is_not_listed(self):
        _, result = self.run_detect(self.EXPORTS)
        self.assertEqual([c["id"] for c in result["checks"]], ["ts-dead-001"])
        (argv,) = self.argv_log("knip")
        self.assertEqual(argv[4], "exports")

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_scope_narrows_what_is_reported_not_what_knip_reads(self):
        _, result = self.run_detect(self.EXPORTS, self.FILES_RULE, scope="src/a.ts")
        self.assertEqual((sites(result, "ts-dead-001"), sites(result, "ts-dead-003")), (set(), {("src/a.ts", 1)}))
        (argv,) = self.argv_log("knip")
        self.assertNotIn("src/a.ts", argv)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_no_issues_and_exit_0_is_clean(self):
        _, result = self.run_detect(self.EXPORTS, output={"issues": []}, code=0)
        self.assertEqual((result["status"], result["reasons"]), ("clean", []))

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_crash_is_a_failed_tool_never_a_clean_result(self):
        for code, output in ((2, ""), (1, ""), (139, ""), (0, "not json"), (1, {"nothing": []}), (0, {"issues": "x"}), (1, {"issues": [{"file": 3}]}),
                             (1, {"issues": [{"file": "src/a.ts", "exports": "x"}]}), (1, {"issues": [{"file": "src/a.ts", "exports": [3]}]})):
            with self.subTest(code=code, output=output):
                _, result = self.run_detect(self.EXPORTS, output=output, code=code)
                self.assertEqual(result["status"], "inconclusive")
                self.assertEqual([(r["kind"], r["tool"]) for r in result["reasons"]], [("tool-failed", "knip")])
                self.assertEqual((result["tools"]["knip"]["status"], result["checks"]), ("failed", []))

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_the_shipped_rules_read_the_same_report_as_the_hand_written_ones_and_carry_their_lists(self):
        root = self.repo(self.FILES)
        self.shim("knip", self.REPORT, code=1, version="6.44.2")
        with tempfile.TemporaryDirectory() as scratch:
            result = detect.detect(root, detect.load_checks([str(shipped_checks(scratch))]))
        self.assertEqual(sites(result, "ts-dead-001"), {("src/b.ts", 7), ("src/b.ts", 9)})
        self.assertEqual(sites(result, "ts-dead-003"), {("src/a.ts", 1)})
        self.assertEqual(sites(result, "ts-dep-001"), {("src/b.ts", 2), ("src/b.ts", 3)})
        self.assertEqual({c["id"]: c["hits"] for c in result["checks"]}, {"ts-dead-001": 2, "ts-dead-003": 1, "ts-dep-001": 2})
        for check in result["checks"]:
            self.assertTrue(check["keep_when"], check["id"])
        (argv,) = self.argv_log("knip")
        self.assertEqual(sorted(argv[4].split(",")), ["exports", "files", "unlisted", "unresolved"])

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_without_consent_knip_is_never_run_and_the_run_is_inconclusive(self):
        root = self.repo(self.FILES)
        self.shim("knip", self.REPORT, code=1)
        result = detect.detect(root, self.checks(self.EXPORTS, self.DEPS), skip_tools=("knip",))
        self.assertEqual((result["status"], [r["kind"] for r in result["reasons"]]), ("inconclusive", ["skipped-by-request"]))
        self.assertEqual(sorted(result["reasons"][0]["checks"]), ["ts-dead-001", "ts-dep-001"])
        self.assertEqual(result["checks"], [])
        self.assertFalse((self.bin / "knip.argv").exists())

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_repository_with_no_package_json_is_not_asked_and_says_why(self):
        files = {name: text for name, text in self.FILES.items() if name != "package.json"}
        root = self.repo(files)
        self.shim("knip", self.REPORT, code=1)
        result = detect.detect(root, self.checks(self.EXPORTS))
        self.assertEqual((result["status"], [r["kind"] for r in result["reasons"]]), ("inconclusive", ["tool-missing"]))
        self.assertIn("package.json", result["skipped"][0]["reason"])
        self.assertFalse((self.bin / "knip.argv").exists())

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_the_repositorys_own_knip_runs_before_the_one_on_path_like_eslint(self):
        root = self.repo(self.FILES)
        self.shim("knip", self.REPORT, code=1)
        local = self.shim("knip", {"issues": []}, code=0, directory=Path(root) / "node_modules" / ".bin")
        self.assertTrue(local.exists())
        result = detect.detect(root, self.checks(self.EXPORTS))
        self.assertEqual(result["status"], "clean")
        self.assertFalse((self.bin / "knip.argv").exists())

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_ref_detect_cannot_read_is_refused_when_the_checks_load(self):
        for ref in ("--include", "--include exports,thing", "--exports", "exports", "--include exports --fix", ""):
            with self.subTest(ref=ref), self.assertRaises(SystemExit):
                self.checks({"id": "ts-dead-009", "method": "knip", "ref": ref or "x"} if ref else {"id": "ts-dead-009", "method": "knip", "ref": " , "})


class AbsentAndCrashed(RepoCase):
    """The command line: exit 2 with a reason in each of these, never 0."""

    def setUp(self):
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.scratch = Path(scratch.name)
        self.checks = shipped_checks(self.scratch)
        self.root = self.repo(SAMPLE)
        self.bin = self.scratch / "bin"
        self.bin.mkdir()
        os.symlink(shutil.which("git"), self.bin / "git")

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_knip_missing_from_path_exits_2_and_says_so(self):
        done = detect_cli(self.root, self.checks, path=str(self.bin))
        result = json.loads(done.stdout)
        self.assertEqual(done.returncode, 2, done.stderr)
        self.assertEqual((result["status"], [(r["kind"], r["tool"]) for r in result["reasons"]]), ("inconclusive", [("tool-missing", "knip")]))
        self.assertEqual(sorted(result["reasons"][0]["checks"]), list(RULES))
        self.assertIn("knip is not installed", result["reasons"][0]["message"])
        self.assertIn("npm install --save-dev knip", result["reasons"][0]["message"])
        self.assertEqual(result["checks"], [])

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_knip_that_crashes_exits_2_with_its_message(self):
        program = self.bin / "knip"
        program.write_text(f"#!{sys.executable}\nimport sys\n"
                           "if sys.argv[1:] == ['--version']:\n    print('6.44.2'); sys.exit(0)\n"
                           "sys.stderr.write('ERROR: Error loading knip.json\\n\\nRun `knip --help` or visit https://knip.dev for help\\n'); sys.exit(2)\n")
        program.chmod(0o755)
        done = detect_cli(self.root, self.checks, path=str(self.bin))
        result = json.loads(done.stdout)
        self.assertEqual(done.returncode, 2, done.stderr)
        self.assertEqual([(r["kind"], r["tool"]) for r in result["reasons"]], [("tool-failed", "knip")])
        self.assertIn("Error loading knip.json", result["reasons"][0]["message"])

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_no_consent_exits_2_and_runs_no_knip(self):
        program = self.bin / "knip"
        log = self.scratch / "ran"
        program.write_text(f"#!{sys.executable}\nimport sys\nif sys.argv[1:] == ['--version']:\n    print('6.44.2'); sys.exit(0)\n"
                           f"open({str(log)!r}, 'w').write('ran')\nprint('{{\"issues\": []}}')\n")
        program.chmod(0o755)
        done = detect_cli(self.root, self.checks, "--skip-tool", "knip", path=str(self.bin))
        self.assertEqual(done.returncode, 2, done.stderr)
        self.assertEqual([r["kind"] for r in json.loads(done.stdout)["reasons"]], ["skipped-by-request"])
        self.assertFalse(log.exists())
        again = detect_cli(self.root, self.checks, path=str(self.bin))  # the same stand-in does run when nobody said no
        self.assertEqual((again.returncode, log.exists()), (0, True), again.stderr)


class NoAutomaticFix(RepoCase):
    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_the_fix_planner_refuses_every_knip_rule_and_writes_no_plan(self):
        root = self.repo(SAMPLE)
        subprocess.run(["git", "-C", root, "-c", "user.email=a@b.c", "-c", "user.name=n", "commit", "-qm", "x"], check=True)
        with tempfile.TemporaryDirectory() as scratch:
            for rule in RULES:
                with self.subTest(rule):
                    plan = Path(scratch) / f"{rule}.json"
                    done = subprocess.run(
                        [sys.executable, "-B", str(SCRIPTS / "fixplan.py"), root, "--rule", rule, "--allow-unrecorded",
                         "--checks", str(CATALOG), "--json", str(plan)], capture_output=True, text=True, timeout=120)
                    self.assertEqual(done.returncode, 2, done.stderr)
                    self.assertIn("no automatic fix", done.stderr)
                    self.assertFalse(plan.exists())


if __name__ == "__main__":
    unittest.main()
