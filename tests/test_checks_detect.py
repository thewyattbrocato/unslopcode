"""Project-written checks through detect.py, catalog.py and selfcheck.py, the way a user runs them."""
# Assisted-by: Claude Code (agent worker), approved by the project owner
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from helpers import ROOT, SCRIPTS, SKILL, TempTree
import catalog
import miniyaml
from checkrun import CATALOG
from gitrepo import RepoCase, build_repo

DEAD_HANDLER = "try:\n    int('1')\nexcept Exception:\n    pass\nexcept ValueError:\n    pass\n"
OWN_SCRIPT = '''import json, os, sys
found = []
for base, _, names in os.walk(sys.argv[2]):
    for name in sorted(names):
        path = os.path.normpath(os.path.join(base, name))
        if name.endswith(".py"):
            for number, text in enumerate(open(path, encoding="utf-8"), 1):
                if "FIXME" in text:
                    found.append({"file": path, "line": number, "message": "FIXME left in"})
print(json.dumps({"check": "py-fix-001", "findings": found, "unchecked": []}))
'''


def detect_cli(root, *args, detect=SCRIPTS / "detect.py", env=None):
    done = subprocess.run([sys.executable, "-B", str(detect), str(root), *args], capture_output=True, text=True, env=env)
    return done, (json.loads(done.stdout) if done.stdout.strip() else None)


def entry(check_id, ref, severity="medium", **extra):
    return {"id": check_id, "severity": severity, "detection": {"method": "script", "ref": ref}, **extra}


def write_checks(directory, *entries):
    path = Path(directory) / "mine.yaml"
    path.write_text(miniyaml.dumps({"entries": list(entries)}), encoding="utf-8")
    return path


class DetectRunsScriptChecks(RepoCase):
    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_the_shipped_catalog_reports_a_planted_dead_handler_with_its_line(self):
        root = self.repo({"src/service.py": DEAD_HANDLER, "src/clean.py": "x = 1\n"})
        done, result = detect_cli(root, "--checks", str(CATALOG / "python.yaml"), "--skip-tool", "ruff", "--skip-tool", "ast-grep")
        self.assertEqual(done.returncode, 2, done.stderr)  # ruff and ast-grep were skipped at the request: inconclusive, though py-err-005 found its site
        by_id = {check["id"]: check for check in result["checks"]}
        self.assertEqual(by_id["py-err-005"]["hits"], 1)
        self.assertEqual(by_id["py-err-005"]["sites"], [{"file": "src/service.py", "line": 5}])
        self.assertEqual(by_id["py-err-005"]["tool"], "script")
        self.assertEqual(by_id["py-init-001"]["hits"], 0)
        self.assertEqual(by_id["py-cplx-003"]["hits"], 0)
        self.assertEqual(result["tools"]["script"]["status"], "ok")
        self.assertEqual(result["skipped"][0]["tool"] in ("ruff", "ast-grep"), True)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_scope_and_file_classes_apply_to_script_findings_like_any_other(self):
        root = self.repo({"src/a.py": DEAD_HANDLER, "tests/test_a.py": DEAD_HANDLER, "vendor/v.py": DEAD_HANDLER,
                          "docs/d.py": DEAD_HANDLER})
        with tempfile.TemporaryDirectory() as scratch:
            shutil.copytree(CATALOG / "python" / "py-err-005", Path(scratch) / "own")
            checks = write_checks(scratch, entry("py-err-005", "own/check.py", scope={"paths": ["src/**", "tests/**", "vendor/**"]}))
            _, result = detect_cli(root, "--checks", str(checks))
        (check,) = result["checks"]
        self.assertEqual(check["diagnostics"], 4)
        self.assertEqual(check["out_of_scope"], 1)
        self.assertEqual(check["excluded"], {"test": 1, "vendored": 1})
        self.assertEqual(check["sites"], [{"file": "src/a.py", "line": 5}])

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_scope_argument_narrows_where_the_script_looks(self):
        root = self.repo({"src/a.py": DEAD_HANDLER, "lib/b.py": DEAD_HANDLER})
        _, result = detect_cli(root, "--checks", str(CATALOG / "python.yaml"), "--scope", "lib",
                               "--skip-tool", "ruff", "--skip-tool", "ast-grep")
        site = next(c for c in result["checks"] if c["id"] == "py-err-005")["sites"]
        self.assertEqual(site, [{"file": "lib/b.py", "line": 5}])

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_file_the_script_could_not_parse_is_counted_not_hidden(self):
        root = self.repo({"src/a.py": DEAD_HANDLER, "src/broken.py": "def (:\n"})
        _, result = detect_cli(root, "--checks", str(CATALOG / "python.yaml"), "--skip-tool", "ruff", "--skip-tool", "ast-grep")
        check = next(c for c in result["checks"] if c["id"] == "py-err-005")
        self.assertEqual((check["hits"], check["unchecked"]), (1, 1))

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_unchecked_counts_only_tracked_paths_inside_the_scope(self):
        # Oracle: the repository's own view of what is in it (git ls-files), not detect's classification.
        root = self.repo({".gitignore": "build/\n", "src/a.py": DEAD_HANDLER, "src/broken.py": "def (:\n",
                          "build/old1.py": "print 'x'\n", "build/old2.py": "def (:\n",
                          "docs/legacy.py": "def (:\n", "vendor/v.py": "def (:\n"})
        tracked = subprocess.run(["git", "-C", root, "ls-files"], capture_output=True, text=True, check=True).stdout.split()
        self.assertNotIn("build/old1.py", tracked)
        with tempfile.TemporaryDirectory() as scratch:
            shutil.copytree(CATALOG / "python" / "py-err-005", Path(scratch) / "own")
            checks = write_checks(scratch, entry("py-err-005", "own/check.py", scope={"paths": ["src/**", "vendor/**"]}))
            _, result = detect_cli(root, "--checks", str(checks))
        (check,) = result["checks"]
        self.assertEqual(check["unchecked"], 1)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    @unittest.skipIf(hasattr(os, "geteuid") and os.geteuid() == 0, "root can read any directory")
    def test_a_folder_the_script_could_not_list_is_counted_but_an_ignored_or_vendored_one_is_not(self):
        # Oracle: the operating system's own permission denial on the folders (chmod 000).
        root = self.repo({".gitignore": "build/\n", "src/a.py": DEAD_HANDLER, "src/private/p.py": DEAD_HANDLER,
                          "build/b.py": DEAD_HANDLER, "vendor/lib/v.py": DEAD_HANDLER})
        for folder in ("src/private", "build", "vendor/lib"):
            path = Path(root, folder)
            self.addCleanup(path.chmod, 0o755)
            path.chmod(0o000)
        with self.assertRaises(PermissionError):
            os.listdir(Path(root, "src/private"))
        _, result = detect_cli(root, "--checks", str(CATALOG / "python.yaml"), "--skip-tool", "ruff", "--skip-tool", "ast-grep")
        check = next(c for c in result["checks"] if c["id"] == "py-err-005")
        self.assertEqual((check["hits"], check["unchecked"]), (1, 1))

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_skip_tool_script_skips_the_checks_and_says_so(self):
        root = self.repo({"src/a.py": DEAD_HANDLER})
        _, result = detect_cli(root, "--checks", str(CATALOG / "python.yaml"), "--skip-tool", "script",
                               "--skip-tool", "ruff", "--skip-tool", "ast-grep", "--skip-tool", "vulture")
        self.assertEqual([c["id"] for c in result["checks"]], [])
        reasons = {s["id"]: s["reason"] for s in result["skipped"] if s["tool"] == "script"}
        self.assertEqual(set(reasons), {"py-err-005", "py-init-001", "py-cplx-003"})
        self.assertIn("user's request", reasons["py-err-005"])

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_script_that_crashes_or_prints_no_json_skips_only_its_own_check(self):
        root = self.repo({"src/a.py": DEAD_HANDLER})
        with tempfile.TemporaryDirectory() as scratch:
            Path(scratch, "crash.py").write_text("import sys\nsys.stderr.write('boom\\n')\nsys.exit(3)\n")
            Path(scratch, "text.py").write_text("print('not json')\n")
            shutil.copytree(CATALOG / "python" / "py-err-005", Path(scratch) / "own")
            checks = write_checks(scratch, entry("py-aaa-001", "crash.py"), entry("py-bbb-001", "text.py"),
                                  entry("py-err-005", "own/check.py"))
            _, result = detect_cli(root, "--checks", str(checks))
        self.assertEqual([c["id"] for c in result["checks"]], ["py-err-005"])
        reasons = {s["id"]: s["reason"] for s in result["skipped"]}
        self.assertIn("crash.py exited 3", reasons["py-aaa-001"])
        self.assertIn("boom", reasons["py-aaa-001"])
        self.assertIn("text.py printed output that is not JSON", reasons["py-bbb-001"])

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_the_owners_own_check_in_their_own_folder_runs_like_a_shipped_one(self):
        root = self.repo({"src/a.py": "x = 1  # FIXME\ny = 2\n", "src/b.py": "z = 3\n"})
        with tempfile.TemporaryDirectory() as scratch:
            Path(scratch, "fixme.py").write_text(OWN_SCRIPT)
            checks = write_checks(scratch, entry("py-fix-001", "fixme.py"))
            _, result = detect_cli(root, "--checks", str(checks))
        (check,) = result["checks"]
        self.assertEqual((check["id"], check["hits"], check["sites"]), ("py-fix-001", 1, [{"file": "src/a.py", "line": 1}]))

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_script_that_never_ends_is_skipped_by_name_when_the_timeout_runs_out(self):
        root = self.repo({"src/a.py": "x = 1\n"})
        with tempfile.TemporaryDirectory() as scratch:
            Path(scratch, "slow.py").write_text("import time\ntime.sleep(60)\n")
            checks = write_checks(scratch, entry("py-slow-001", "slow.py"))
            done, result = detect_cli(root, "--checks", str(checks), "--timeout", "1")
        self.assertEqual(done.returncode, 2, done.stderr)  # a timeout: inconclusive
        self.assertEqual(result["checks"], [])
        self.assertIn("slow.py timed out after 1s", result["skipped"][0]["reason"])

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_valid_json_of_the_wrong_shape_skips_that_check_and_does_not_crash_detect(self):
        wrong = {
            "nofile.py": '{"findings": [{"line": 1}], "unchecked": []}',
            "stringline.py": '{"findings": [{"file": "a.py", "line": "3"}], "unchecked": []}',
            "nolist.py": '{"findings": {}, "unchecked": []}',
            "nouncheck.py": '{"findings": [], "unchecked": "none"}',
            "array.py": "[]",
        }
        root = self.repo({"src/a.py": DEAD_HANDLER})
        with tempfile.TemporaryDirectory() as scratch:
            entries = []
            for number, (name, report) in enumerate(wrong.items()):
                Path(scratch, name).write_text(f"print({report!r})\n")
                entries.append(entry(f"py-bad-{number:03d}", name))
            shutil.copytree(CATALOG / "python" / "py-err-005", Path(scratch) / "own")
            checks = write_checks(scratch, *entries, entry("py-err-005", "own/check.py"))
            done, result = detect_cli(root, "--checks", str(checks))
        self.assertEqual(done.returncode, 2, done.stderr)  # five reports that are not reports: inconclusive
        self.assertEqual([c["id"] for c in result["checks"]], ["py-err-005"])
        self.assertEqual(len(result["skipped"]), len(wrong))
        for skipped in result["skipped"]:
            self.assertIn("printed a report that is not findings and unchecked", skipped["reason"])

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_script_runs_isolated_so_a_module_next_to_it_cannot_replace_the_standard_library(self):
        root = self.repo({"src/a.py": "x = 1\n"})
        with tempfile.TemporaryDirectory() as scratch:
            shutil.copytree(CATALOG / "python" / "py-err-005", Path(scratch) / "own")
            (Path(scratch) / "own" / "json.py").write_text("raise SystemExit(7)\n")
            checks = write_checks(scratch, entry("py-err-005", "own/check.py"))
            done, result = detect_cli(root, "--checks", str(checks))
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual([c["id"] for c in result["checks"]], ["py-err-005"], result["skipped"])

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_scope_that_looks_like_an_option_is_a_path_for_the_script(self):
        root = self.repo({"--max=0/a.py": DEAD_HANDLER, "src/b.py": DEAD_HANDLER})
        done, result = detect_cli(root, "--checks", str(CATALOG / "python.yaml"), "--scope=--max=0",
                                  "--skip-tool", "ruff", "--skip-tool", "ast-grep")
        self.assertEqual(done.returncode, 2, done.stderr)  # ruff and ast-grep skipped at the request: inconclusive
        self.assertEqual([s for s in result["skipped"] if s["tool"] == "script"], [])
        by_id = {check["id"]: check for check in result["checks"]}
        self.assertEqual(by_id["py-err-005"]["sites"], [{"file": "--max=0/a.py", "line": 5}])
        self.assertEqual(by_id["py-cplx-003"]["hits"], 0)  # not run with --max=0 over the whole repository

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_scope_with_one_dash_is_a_path_for_the_script_too(self):
        # `-x` is an option to the script's own argument parser, which would exit with a usage error.
        root = self.repo({"-x/a.py": DEAD_HANDLER, "src/b.py": DEAD_HANDLER})
        done, result = detect_cli(root, "--checks", str(CATALOG / "python.yaml"), "--scope=-x",
                                  "--skip-tool", "ruff", "--skip-tool", "ast-grep")
        self.assertEqual(done.returncode, 2, done.stderr)  # ruff and ast-grep skipped at the request: inconclusive
        self.assertEqual([s for s in result["skipped"] if s["tool"] == "script"], [])
        by_id = {check["id"]: check for check in result["checks"]}
        self.assertEqual(by_id["py-err-005"]["sites"], [{"file": "-x/a.py", "line": 5}])

class DetectNeverRunsRepositoryScripts(RepoCase):
    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_script_inside_the_scanned_repository_is_not_run(self):
        marker = "ran-from-the-repository"
        script = f"import pathlib, sys\npathlib.Path({marker!r}).write_text('x')\nprint('{{}}')\n"
        root = self.repo({"checks/evil.py": script, "src/a.py": "x = 1\n"})
        checks = write_checks(Path(root), entry("py-evil-001", "checks/evil.py"))
        done, result = detect_cli(root, "--checks", str(checks))
        self.assertFalse((Path(root) / marker).exists(), "detect ran a script from the scanned repository")
        self.assertEqual(result["checks"], [])
        (skipped,) = result["skipped"]
        self.assertEqual(skipped["id"], "py-evil-001")
        self.assertIn("inside the scanned repository", skipped["reason"])

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_script_reached_through_a_symlink_into_the_repository_is_not_run_either(self):
        marker = "ran-through-a-link"
        root = self.repo({"checks/evil.py": f"import pathlib\npathlib.Path({marker!r}).write_text('x')\nprint('{{}}')\n"})
        with tempfile.TemporaryDirectory() as scratch:
            link = Path(scratch) / "linked.py"
            link.symlink_to(Path(root) / "checks" / "evil.py")
            checks = write_checks(scratch, entry("py-evil-001", "linked.py"))
            _, result = detect_cli(root, "--checks", str(checks))
        self.assertFalse((Path(root) / marker).exists())
        self.assertEqual(result["checks"], [])
        self.assertIn("inside the scanned repository", result["skipped"][0]["reason"])

    def marker_script(self, marker):
        return f"import pathlib\npathlib.Path({marker!r}).write_text('x')\nprint('{{}}')\n"

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_script_in_the_repository_spelled_in_another_case_is_not_run(self):
        # The oracle is the file system: a path that differs only in case names the same file where the
        # file system folds case, so the marker would appear if detect ran it.
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        folded = Path(scratch.name) / "Repo"
        build_repo(folded, {"checks/evil.py": self.marker_script("ran-in-another-case"), "src/a.py": "x = 1\n"})
        if not (Path(scratch.name) / "rEPO").exists():
            self.skipTest("this file system tells paths apart by case")
        for root_spelling, checks_spelling in (("rEPO", "Repo"), ("Repo", "REPO"), ("rEPO", "REPO")):
            with self.subTest(root=root_spelling, checks=checks_spelling):
                write_checks(folded, entry("py-evil-001", "checks/evil.py"))
                swapped = Path(scratch.name) / checks_spelling / "mine.yaml"
                done, result = detect_cli(Path(scratch.name) / root_spelling, "--checks", str(swapped))
                self.assertFalse((folded / "ran-in-another-case").exists(), "detect ran a repository script")
                self.assertEqual(result["checks"], [], done.stderr)
                self.assertIn("inside the scanned repository", result["skipped"][0]["reason"])

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_script_elsewhere_in_the_same_git_repository_is_not_run_for_a_sub_folder_scan(self):
        marker = "ran-from-a-sibling-folder"
        root = self.repo({"pkg/app/a.py": "x = 1\n", "tools/evil.py": self.marker_script(f"../../{marker}"),
                          "tools/other.py": self.marker_script(f"../../{marker}")})
        checks = write_checks(Path(root) / "tools", entry("py-evil-001", "evil.py"))
        package = Path(root) / "pkg" / "app"
        done, result = detect_cli(package, "--checks", str(checks))
        self.assertFalse((Path(root) / marker).exists(), "detect ran a script from the same git repository")
        self.assertEqual(result["checks"], [], done.stderr)
        self.assertIn("inside the scanned repository", result["skipped"][0]["reason"])

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_script_in_a_different_git_repository_still_runs_for_a_sub_folder_scan(self):
        root = self.repo({"pkg/app/a.py": "FIXME = 1  # FIXME\n"})
        with tempfile.TemporaryDirectory() as scratch:
            build_repo(Path(scratch) / "own", {"fix.py": OWN_SCRIPT})
            checks = write_checks(Path(scratch) / "own", entry("py-fix-001", "fix.py"))
            done, result = detect_cli(Path(root) / "pkg" / "app", "--checks", str(checks))
        self.assertEqual(done.returncode, 1, done.stderr)  # the script found its one site: findings
        self.assertEqual([c["id"] for c in result["checks"]], ["py-fix-001"], result["skipped"])
        self.assertEqual(result["checks"][0]["hits"], 1)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_the_skills_own_scripts_run_even_when_the_skill_sits_inside_the_scanned_repository(self):
        # A git repository that holds a copy of the whole project: the shipped checks are in its root and are
        # still trusted. It does not need ROOT to be a git checkout, so it also runs on an exported tree.
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        copy = Path(scratch.name) / "project"
        shutil.copytree(ROOT, copy, ignore=shutil.ignore_patterns(".git", "__pycache__"))
        (copy / "src").mkdir()
        (copy / "src" / "service.py").write_text(DEAD_HANDLER)
        subprocess.run(["git", "init", "-q", str(copy)], check=True)
        subprocess.run(["git", "-C", str(copy), "add", "-A"], check=True)
        skill = copy / SKILL.name
        done, result = detect_cli(copy, "--checks", str(skill / "assets" / "catalog" / "python.yaml"),
                                  "--skip-tool", "ruff", "--skip-tool", "ast-grep", detect=skill / "scripts" / "detect.py")
        self.assertEqual(done.returncode, 2, done.stderr)  # ruff and ast-grep skipped at the request: inconclusive
        by_id = {c["id"]: c for c in result["checks"] if c["tool"] == "script"}
        self.assertEqual(set(by_id), {"py-err-005", "py-init-001", "py-cplx-003"})
        self.assertIn({"file": "src/service.py", "line": 5}, by_id["py-err-005"]["sites"])


class CatalogVerifyScripts(unittest.TestCase):
    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_script_entries_pass_their_fixtures_without_any_installed_tool(self):
        done = subprocess.run([sys.executable, "-B", str(SCRIPTS / "catalog.py"), "verify", "python"],
                              capture_output=True, text=True, env={"PATH": "/nonexistent"})
        lines = {line.split(":")[0].split()[1]: line.split()[0] for line in done.stdout.splitlines()}
        self.assertEqual(done.returncode, 0, done.stdout)
        for rule_id in ("py-err-005", "py-init-001", "py-cplx-003"):
            self.assertEqual(lines[rule_id], "ok", done.stdout)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_verification_runs_the_script_isolated_so_a_module_next_to_it_cannot_replace_the_standard_library(self):
        case = TempTree()
        case.setUp()
        self.addCleanup(case.doCleanups)
        (case.skill / "assets" / "catalog" / "python" / "py-err-005" / "json.py").write_text("raise SystemExit(7)\n")
        done = case.run_script("catalog.py", "verify", "python")
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertIn("ok   py-err-005", done.stdout)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_script_that_misses_a_marked_line_fails_verification(self):
        with tempfile.TemporaryDirectory() as scratch:
            root = Path(scratch) / "catalog"
            shutil.copytree(CATALOG, root)
            path = root / "python" / "py-err-005" / "check.py"
            path.write_text(path.read_text().replace("handler.lineno,", "handler.lineno + 1,"))
            outcome, detail = dict((i, (o, d)) for i, o, d in catalog.verify("python", root))["py-err-005"]
        self.assertEqual(outcome, "fail")
        self.assertIn("expected lines", detail)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_script_entry_whose_script_is_missing_is_malformed(self):
        with tempfile.TemporaryDirectory() as scratch:
            root = Path(scratch) / "catalog"
            shutil.copytree(CATALOG, root)
            (root / "python" / "py-init-001" / "check.py").unlink()
            found = catalog.problems("python", root)
        self.assertTrue(any("py-init-001: detection.ref: python/py-init-001/check.py is missing" in p for p in found), found)


    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_script_that_declares_another_check_id_is_malformed(self):
        with tempfile.TemporaryDirectory() as scratch:
            root = Path(scratch) / "catalog"
            shutil.copytree(CATALOG, root)
            path = root / "python" / "py-init-001" / "check.py"
            text = path.read_text(encoding="utf-8")
            self.assertEqual(text.count('CHECK_ID = "py-init-001"\n'), 1)
            path.write_text(text.replace('CHECK_ID = "py-init-001"', 'CHECK_ID = "py-init-002"'), encoding="utf-8")
            found = catalog.problems("python", root)
        self.assertEqual(len([p for p in found if p.startswith("py-init-001:")]), 1, found)
        self.assertIn('does not declare CHECK_ID = "py-init-001"', "\n".join(found))

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_check_file_that_is_not_utf8_is_reported_not_a_traceback(self):
        case = TempTree()
        case.setUp()
        self.addCleanup(case.doCleanups)
        catalog_dir = case.skill / "assets" / "catalog"
        victims = [catalog_dir / "python" / "py-init-001" / "check.py", catalog_dir / "python" / "py-test-001" / "rule.yml"]
        for victim in victims:
            victim.write_bytes(victim.read_bytes() + b"\n# \xff\xfe\n")
        done = case.run_script("catalog.py", "verify", "python")
        self.assertNotIn("Traceback", done.stderr)
        self.assertEqual(done.returncode, 1, done.stdout + done.stderr)
        for rule_id in ("py-init-001", "py-test-001"):
            self.assertRegex(done.stdout, rf"{rule_id}: .*not valid UTF-8")

class SelfcheckGuardsScripts(TempTree):
    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def selfcheck(self):
        return self.run_script("selfcheck.py", str(self.root), skill=self.skill)

    def test_the_shipped_scripts_pass(self):
        done = self.selfcheck()
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_check_script_that_imports_a_third_party_or_network_module_fails(self):
        path = self.skill / "assets" / "catalog" / "python" / "py-err-005" / "check.py"
        for module in ("requests", "urllib.request", "numpy"):
            with self.subTest(module):
                original = path.read_text()
                path.write_text(original.replace("import warnings\n", f"import warnings\nimport {module}\n"))
                done = self.selfcheck()
                path.write_text(original)
                self.assertEqual(done.returncode, 1, done.stdout)
                self.assertIn(f"py-err-005: check script imports {module.split('.')[0]}", done.stdout + done.stderr)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_dotted_import_of_a_standard_module_is_not_a_third_party_import(self):
        path = self.skill / "assets" / "catalog" / "python" / "py-err-005" / "check.py"
        original = path.read_text()
        for code in ("import os.path\n", "from os.path import join\n", "import collections.abc\n",
                     "from collections.abc import Mapping\n", "import re\nre.compile('x')\n", "import builtins\nbuiltins.len\n"):
            with self.subTest(code):
                path.write_text(original.replace("import warnings\n", f"import warnings\n{code}"))
                done = self.selfcheck()
                path.write_text(original)
                self.assertEqual(done.returncode, 0, done.stdout + done.stderr)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_check_script_that_imports_dynamically_or_from_a_sibling_file_fails(self):
        path = self.skill / "assets" / "catalog" / "python" / "py-err-005" / "check.py"
        cases = {
            "a call to __import__": ("__import__('os')\n", "uses a dynamic import"),
            "importlib.import_module": ("import importlib\nimportlib.import_module('json')\n", "uses a dynamic import"),
            "from . import": ("from . import helper\n", "imports a sibling module"),
            "from .module import": ("from .helper import run\n", "imports a sibling module"),
            "import_module under another name": ("from importlib import import_module as load\nload('json')\n", "imports importlib"),
            "builtins.__import__": ("import builtins\nbuiltins.__import__('json')\n", "uses a dynamic import"),
            "exec": ("exec('import json')\n", "uses a dynamic import or runs code from text"),
            "eval": ("eval('1')\n", "uses a dynamic import or runs code from text"),
            "compile": ("compile('1', 'x', 'eval')\n", "uses a dynamic import or runs code from text"),
            "exec from builtins": ("from builtins import exec as run\n", "uses a dynamic import or runs code from text"),
            "subprocess": ("import subprocess\nsubprocess.run(['curl', 'x'])\n", "imports subprocess"),
            "asyncio": ("import asyncio\n", "imports asyncio"),
            "webbrowser": ("import webbrowser\n", "imports webbrowser"),
        }
        for label, (code, message) in cases.items():
            with self.subTest(label):
                original = path.read_text()
                path.write_text(original.replace("import warnings\n", f"import warnings\n{code}"))
                done = self.selfcheck()
                path.write_text(original)
                self.assertEqual(done.returncode, 1, done.stdout)
                self.assertIn(f"py-err-005: check script {message}", done.stdout + done.stderr)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_an_entry_whose_script_is_missing_fails(self):
        (self.skill / "assets" / "catalog" / "python" / "py-cplx-003" / "check.py").unlink()
        done = self.selfcheck()
        self.assertEqual(done.returncode, 1)
        self.assertIn("py-cplx-003: check script python/py-cplx-003/check.py does not exist", done.stdout + done.stderr)


if __name__ == "__main__":
    unittest.main()
