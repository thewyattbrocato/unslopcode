"""Weaken the Node check mechanism on purpose and show a named test notices each time.

Each mutant is a one-place edit of a script or of the catalog in a throwaway copy of the whole project (detect.py, the
module that starts node, the consent gate, the check script itself, the entry and its fixtures, the fix planner, the exporter
and the selfcheck lint); the named test runs against the copy and the mutant is killed when it fails. A control run of every
named test with no edit must pass, so a kill is never the harness breaking. The text to replace must occur exactly once.

Weakenings that change nothing, or that no input the tests can reach shows, are not listed; the pull request lists them.

Every test here is agent-written.
"""
# Assisted-by: Claude Code (agent worker), approved by the project owner
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from helpers import ROOT, SKILL
import mutantgate

DETECT = "scripts/detect.py"
NODECHECK = "scripts/_nodecheck.py"
TOOLRUN = "scripts/_toolrun.py"
FIXPLAN = "scripts/fixplan.py"
EXPORT = "scripts/export.py"
SELFCHECK = "scripts/selfcheck.py"
CATALOG = "assets/catalog/typescript.yaml"
CHECK = "assets/catalog/typescript/ts-merge-001/check.mjs"
MATCH = "assets/catalog/typescript/ts-merge-001/match.ts"
APPLIES = "assets/catalog/typescript/ts-merge-001/applies.json"

DETECT_TESTS = "test_detect_node"
CONSENT = f"{DETECT_TESTS}.NoNodeCheckIsEverClean.test_without_consent_no_node_process_is_started_and_the_run_is_inconclusive"
LOGGED = f"{DETECT_TESTS}.NoNodeCheckIsEverClean.test_control_the_logging_stand_in_does_see_a_run_that_has_consent"
MISSING = f"{DETECT_TESTS}.NoNodeCheckIsEverClean.test_node_missing_from_path_is_inconclusive_and_never_clean"
CRASH = f"{DETECT_TESTS}.NoNodeCheckIsEverClean.test_a_script_that_crashes_is_inconclusive_and_its_message_is_kept"
TIMEOUT = f"{DETECT_TESTS}.NoNodeCheckIsEverClean.test_a_script_that_sleeps_past_the_timeout_is_inconclusive"
INREPO = f"{DETECT_TESTS}.NoNodeCheckIsEverClean.test_a_script_inside_the_scanned_repository_is_never_run"
ONLY_OWN = f"{DETECT_TESTS}.NoNodeCheckIsEverClean.test_a_failing_node_check_skips_only_its_own_check"
ENV = f"{DETECT_TESTS}.NoNodeCheckIsEverClean.test_a_node_environment_variable_cannot_add_code_or_flags_to_a_check"
NOPERM = f"{DETECT_TESTS}.NoNodeCheckIsEverClean.test_a_node_with_no_permission_flag_is_skipped_and_never_run_without_it"
SKIPS = f"{DETECT_TESTS}.NoNodeCheckIsEverClean.test_skip_tool_script_does_not_stop_a_node_check_and_skip_tool_node_does_not_stop_a_python_one"
PLANTED = f"{DETECT_TESTS}.DetectRunsNodeChecks.test_the_planted_lines_are_listed_with_their_file_and_line"
SCOPE_OUT = f"{DETECT_TESTS}.DetectRunsNodeChecks.test_a_path_outside_the_entrys_scope_is_counted_and_never_a_site"
SCOPE_ARG = f"{DETECT_TESTS}.DetectRunsNodeChecks.test_a_scope_argument_narrows_where_the_script_looks"
UNCHECKED = f"{DETECT_TESTS}.DetectRunsNodeChecks.test_paths_the_script_could_not_check_are_counted_and_make_the_run_inconclusive"
CLASSES = f"{DETECT_TESTS}.DetectRunsNodeChecks.test_scope_and_file_classes_apply_to_node_findings_like_any_other"
HOSTILE = f"{DETECT_TESTS}.NodeCheckCannotWrite.test_under_detect_the_repository_is_byte_identical_and_nothing_else_happened"
SHIPPED = f"{DETECT_TESTS}.ShippedExample.test_detect_lists_a_planted_conflict_at_the_line_of_its_opening_marker"
CONTRACT = "test_check_node_contract"
GATES = "test_node_check_gates"
FIXPLAN_TEST = f"{GATES}.FixPlannerRefuses.test_the_fix_planner_refuses_a_node_check_and_writes_no_plan"
EXPORT_TEST = f"{GATES}.ExportRefuses.test_an_enforced_node_check_is_refused_whatever_the_check_command_says"
LINT = f"{GATES}.SelfcheckLintsANodeCheck"
FIXTURES = "test_catalog_typescript.CatalogChecks.test_checks_hit_exactly_the_marked_lines"
DROPS = "test_list_examples.ShippedCatalog.test_the_node_script_rule_agrees_with_its_real_detector_on_every_drop_example"
SPACED = 'if (!options.paths.length) options.paths.push(".");'
STATUS = "const STATUS_EXIT = { clean: 0, findings: 1, inconclusive: 2 };"
# (file, what the weakening is, text in it, its replacement, the test that must notice)
MUTANTS = [
    # the consent gate and the tool being there
    (DETECT, "the user's no is ignored", "        if tool in skip_tools:", "        if False:", CONSENT),
    (DETECT, "a skip at the user's request is reported as a missing tool",
     '("skipped-by-request" if check["tool"] in requested else "tool-missing")', '"tool-missing"', CONSENT),
    (DETECT, "a missing node is not a reason, so the run is clean",
     'causes.append({"kind": kind, "tool": check["tool"], "check": cid, "message": reason})\n            continue', "continue", MISSING),
    (NODECHECK, "a missing node is replaced by a program that prints nothing", 'return None, "", NOT_INSTALLED', 'return "/usr/bin/true", "", ""', MISSING),
    (DETECT, "an inconclusive run exits 0", 'STATUS_EXIT = {"clean": 0, "findings": 1, "inconclusive": 2}',
     'STATUS_EXIT = {"clean": 0, "findings": 1, "inconclusive": 0}', MISSING),
    (NODECHECK, "a node with no --permission flag is run anyway", "    if probe.returncode != 0:", "    if False:", NOPERM),
    (DETECT, "skip-tool script also stops a node check", "    elif tool == \"node\":\n        return _nodecheck.locate()",
     "    elif tool == \"node\":\n        return None, \"\", \"skipped: not run at the user's request\"", SKIPS),
    # the process: flags, environment, timeout
    (NODECHECK, "node runs without --permission", '[exe, "--permission", f"--allow-fs-read', '[exe, f"--allow-fs-read', HOSTILE),
    (NODECHECK, "node runs without --permission, the logging test sees it", '[exe, "--permission", f"--allow-fs-read', '[exe, f"--allow-fs-read', LOGGED),
    (NODECHECK, "the network is allowed", '[exe, "--permission", f"--allow-fs-read', '[exe, "--permission", "--allow-net", f"--allow-fs-read', HOSTILE),
    (NODECHECK, "writing is allowed", '[exe, "--permission", f"--allow-fs-read', '[exe, "--permission", "--allow-fs-write=*", f"--allow-fs-read', HOSTILE),
    (NODECHECK, "starting a program is allowed", '[exe, "--permission", f"--allow-fs-read', '[exe, "--permission", "--allow-child-process", f"--allow-fs-read', HOSTILE),
    (NODECHECK, "the scan root cannot be read", 'f"--allow-fs-read={os.path.realpath(root)}", ', "", PLANTED),
    (NODECHECK, "a NODE_ variable reaches the process", "if not name.startswith(\"NODE_\")", "if True", ENV),
    (TOOLRUN, "the environment is not passed to the process", "capture_output=True, timeout=timeout, env=env)", "capture_output=True, timeout=timeout)", ENV),
    (TOOLRUN, "the timeout is ignored", "capture_output=True, timeout=timeout, env=env)", "capture_output=True, env=env)", TIMEOUT),
    (TOOLRUN, "a node crash is reported by its version line", '    if lines and lines[-1].startswith("Node.js v"):', "    if False:", CRASH),
    # reading a .mjs ref, running it, and what comes back
    (DETECT, "a .mjs ref is run as a Python script", 'if tool == "script" and isinstance(ref, str) and ref.endswith(NODE_SUFFIX):',
     'if False and isinstance(ref, str) and ref.endswith(NODE_SUFFIX):', PLANTED),
    (DETECT, "a node check is run by python", "_nodecheck.clean_env()) if node", "_nodecheck.clean_env()) if False", PLANTED),
    (DETECT, "the reported line is off by one", '(relative_path(root, item["file"]), item["line"], check["id"])',
     '(relative_path(root, item["file"]), item["line"] + 1, check["id"])', PLANTED),
    (DETECT, "the reported file is the wrong one", '(relative_path(root, item["file"]), item["line"], check["id"])',
     '("package.json", item["line"], check["id"])', PLANTED),
    (DETECT, "findings outside the entry's scope are kept", 'found.get(check["id"], []) if in_scope(check["scope"], d[0])]',
     'found.get(check["id"], []) if True]', SCOPE_OUT),
    (DETECT, "files that are not source are kept", 'if classes[path] in evidence:\n                sites.add((path, line))', "if True:\n                sites.add((path, line))", CLASSES),
    (DETECT, "the scope argument is dropped", '        target = scope or "."', '        target = "."', SCOPE_ARG),
    (DETECT, "a script inside the scanned repository is run", "if not at_or_below(real, SKILL_DIR) and (", "if False and (", INREPO),
    (DETECT, "unchecked paths are not counted for a node check", 'if check["tool"] in ("script", "node") else {}),', 'if check["tool"] == "script" else {}),', UNCHECKED),
    (DETECT, "unchecked paths are blamed on the script tool", '"tool": check["tool"], "check": cid, "count": count,', '"tool": "script", "check": cid, "count": count,', UNCHECKED),
    (DETECT, "node checks run as one batch, so one failure skips them all", '"script", "node") else [group]', '"script") else [group]', ONLY_OWN),
    # report-only: no fix, no export as enforced, a lint of the script
    (FIXPLAN, "the fix planner no longer refuses a node check", 'if check["tool"] == "node":\n        raise Refusal(', 'if False:\n        raise Refusal(', FIXPLAN_TEST),
    (EXPORT, "an enforced node check is exported", "if isinstance(ref, str) and ref.endswith(_nodecheck.SUFFIX):",
     "if False and isinstance(ref, str) and ref.endswith(_nodecheck.SUFFIX):", EXPORT_TEST),
    (SELFCHECK, "the node lint is not run", "    if path.suffix == _nodecheck.SUFFIX:\n        return _node_script_gaps(path)", "    if False:\n        return _node_script_gaps(path)", f"{LINT}.test_the_shipped_check_passes_selfcheck"),
    (SELFCHECK, "a socket module is allowed", '{"node:buffer", "node:fs",', '{"node:buffer", "node:net", "node:fs",', f"{LINT}.test_a_module_that_can_reach_the_network_or_start_a_program_is_refused"),
    (SELFCHECK, "a sibling file is not a sibling", 'if module.startswith((".", "/")):', "if False:", f"{LINT}.test_a_sibling_file_is_refused"),
    (SELFCHECK, "require is not caught", "(?:import|require|eval|fetch|Function)", "(?:import|eval|fetch|Function)", f"{LINT}.test_code_run_from_text_and_the_network_by_name_are_refused"),
    (SELFCHECK, "eval is not caught", "(?:import|require|eval|fetch|Function)", "(?:import|require|fetch|Function)", f"{LINT}.test_code_run_from_text_and_the_network_by_name_are_refused"),
    (SELFCHECK, "fetch is not caught", "(?:import|require|eval|fetch|Function)", "(?:import|require|eval|Function)", f"{LINT}.test_code_run_from_text_and_the_network_by_name_are_refused"),
    (SELFCHECK, "a dynamic import is not caught", "(?:import|require|eval|fetch|Function)", "(?:require|eval|fetch|Function)", f"{LINT}.test_code_run_from_text_and_the_network_by_name_are_refused"),
    (SELFCHECK, "process.binding is not caught", "process\\s*\\.\\s*(?:binding|dlopen)", "process\\s*\\.\\s*(?:dlopen)", f"{LINT}.test_code_run_from_text_and_the_network_by_name_are_refused"),
    # the entry and its fixtures
    (CATALOG, "the entry names a Python script", "ref: typescript/ts-merge-001/check.mjs", "ref: typescript/ts-merge-001/check.py", SHIPPED),
    (CATALOG, "the entry's scope reaches no TypeScript file", '- "**/*.ts"\n      - "**/*.tsx"\n      - "**/*.mts"\n      - "**/*.cts"\n      - "**/*.js"\n      - "**/*.jsx"\n      - "**/*.mjs"\n      - "**/*.cjs"\n  severity: high\n  sources:\n    - kind: doc\n      note: "Describes the three',
     '- "**/*.py"\n  severity: high\n  sources:\n    - kind: doc\n      note: "Describes the three', SHIPPED),
    (MATCH, "a hit marker is missing from the match fixture", "<<<<<<< ours // HIT", "<<<<<<< ours", FIXTURES),
    (APPLIES, "the keep predicate is widened to cover the drop example", '"(?sm)\\\\A(?!.*`[^`]*^<<<<<<<).*^<<<<<<<[ ].*^=======$.*^>>>>>>>"', '"(?s)."', DROPS),
    # the check script
    (CHECK, "the line is off by one", "found.push([opener, `unresolved", "found.push([opener + 1, `unresolved", CONTRACT),
    (CHECK, "six characters make an opener", "const OPENER = /^<{7}(?: |$)/;", "const OPENER = /^<{6}(?: |$)/;", CONTRACT),
    (CHECK, "a longer run is an opener", "const OPENER = /^<{7}(?: |$)/;", "const OPENER = /^<{7}/;", CONTRACT),
    (CHECK, "a longer run is a divider", "const DIVIDER = /^={7}$/;", "const DIVIDER = /^={7}/;", CONTRACT),
    (CHECK, "a longer run is a closer", "const CLOSER = /^>{7}(?: |$)/;", "const CLOSER = /^>{7}/;", CONTRACT),
    (CHECK, "a block needs no divider", "} else if (opener && divider && CLOSER.test(line)) {", "} else if (opener && CLOSER.test(line)) {", CONTRACT),
    (CHECK, "a new opener keeps the old divider", "      opener = number;\n      divider = 0;\n    } else if", "      opener = number;\n    } else if", CONTRACT),
    (CHECK, "a closed block is not forgotten", "      opener = 0;\n      divider = 0;\n    }\n  });", "    }\n  });", CONTRACT),
    (CHECK, "a carriage return is part of the line", 'raw.endsWith("\\r") ? raw.slice(0, -1) : raw', "raw", CONTRACT),
    (CHECK, "the size cap is off by one", "info.size > MAX_BYTES", "info.size >= MAX_BYTES", CONTRACT),
    (CHECK, "the size cap is not applied", "!info.isFile() || info.size > MAX_BYTES", "!info.isFile()", CONTRACT),
    (CHECK, "a special file is opened", "!info.isFile() || info.size > MAX_BYTES", "info.size > MAX_BYTES", CONTRACT),
    (CHECK, "a file that is not UTF-8 is decoded anyway", "{ fatal: true }", "{ fatal: false }", CONTRACT),
    (CHECK, "hidden directories are walked", '!entry.name.startsWith(".") && ', "", CONTRACT),
    (CHECK, "node_modules is walked", "!SKIP_DIRS.has(entry.name)", "true", CONTRACT),
    (CHECK, "symbolic links are read", "!entry.isSymbolicLink() && ", "", CONTRACT),
    (CHECK, "every suffix is read", "SUFFIXES.has(path.extname(entry.name))", "true", CONTRACT),
    (CHECK, "a path is not normalised", "  const normal = path.normalize(given);", "  const normal = given;", CONTRACT),
    (CHECK, "a trailing slash stays", "normal.length > 1 && normal.endsWith(path.sep) ? normal.slice(0, -1) : normal", "normal", CONTRACT),
    (CHECK, "an unreadable directory is not listed", "      unreadable.push(plain(directory));\n", "", CONTRACT),
    (CHECK, "--exclude does nothing", "options.excludes.push(globPattern(value));", "void value;", CONTRACT),
    (CHECK, "a path after -- is dropped", "options.paths.push(...argv.slice(at + 1));", "options.paths.push();", CONTRACT),
    (CHECK, "no default path", SPACED, "", CONTRACT),
    (CHECK, "a missing path is not an error", "const missing = options.paths.find((given) => !fs.existsSync(given));", "const missing = undefined;", CONTRACT),
    (CHECK, "an inconclusive run exits 0", STATUS, "const STATUS_EXIT = { clean: 0, findings: 1, inconclusive: 0 };", CONTRACT),
    (CHECK, "a run with findings exits 0", STATUS, "const STATUS_EXIT = { clean: 0, findings: 0, inconclusive: 2 };", CONTRACT),
    (CHECK, "a path left unchecked does not make the run inconclusive",
     'const status = unchecked.length ? "inconclusive" : found.length ? "findings" : "clean";', 'const status = found.length ? "findings" : "clean";', CONTRACT),
    (CHECK, "the reason for unchecked paths is dropped from the JSON", "      : [];\n    process.stdout.write", "      : [];\n    reasons.length = 0;\n    process.stdout.write", CONTRACT),
    (CHECK, "the status is dropped from the JSON", "findings: found, unchecked, status, reasons", "findings: found, unchecked, status: \"clean\", reasons", CONTRACT),
]


def run_test(project: Path, test: str) -> bool:
    done = subprocess.run([sys.executable, "-B", "-m", "unittest", test], cwd=project / "tests", capture_output=True, text=True)
    return done.returncode == 0


class NodeCheckMutants(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.scratch = tempfile.TemporaryDirectory()
        cls.project = Path(cls.scratch.name) / "project"
        shutil.copytree(ROOT, cls.project, ignore=shutil.ignore_patterns(".git", "__pycache__"))

    @classmethod
    def tearDownClass(cls):
        cls.scratch.cleanup()

    @mutantgate.full_only
    def test_with_no_edit_every_named_test_passes_in_the_copy(self):
        for test in sorted({mutant[4] for mutant in MUTANTS}):
            with self.subTest(test):
                self.assertTrue(run_test(self.project, test))

    @mutantgate.full_only
    def test_every_mutant_is_killed_by_its_named_test(self):
        for file, what, old, new, test in MUTANTS:
            with self.subTest(f"{file}: {what}"):
                path = self.project / SKILL.name / file
                original = path.read_text(encoding="utf-8")
                self.assertEqual(original.count(old), 1, "the mutant must change exactly one place")
                path.write_text(original.replace(old, new), encoding="utf-8")
                try:
                    self.assertFalse(run_test(self.project, test), "survived")
                finally:
                    path.write_text(original, encoding="utf-8")

    def test_control_one_mutant_is_killed_by_its_named_test_and_the_test_passes_without_the_edit(self):
        file, _, old, new, test = MUTANTS[0]
        mutantgate.control(self, self.project / SKILL.name / file, old, new, lambda: run_test(self.project, test))


if __name__ == "__main__":
    unittest.main()
