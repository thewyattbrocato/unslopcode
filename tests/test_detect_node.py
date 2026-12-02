"""detect runs a project-written Node check as a separate `node` process, behind the consent that eslint and knip need.

A check is a catalog entry with `detection.method: script` and a `.mjs` ref. detect runs it as
`node --permission ... SCRIPT --json PATH`, reads the same report a Python check prints, and scopes, classes and ranks its
findings like any tool's. Running it is running code, so it sits behind the one consent step: on a no the caller passes
`--skip-tool node`, and nothing runs. A refusal, a missing node, a crash, a timeout and a report detect cannot read are each
`inconclusive` with a reason (exit 2), never clean.

Everything here runs the real detect command line and a real `node` on a throwaway git repository. The expected lines come from
a plain text search the test does itself over the files it wrote, not from detect or from the check.
"""
# Assisted-by: Claude Code (agent worker), approved by the project owner
import hashlib
import json
import os
import shutil
import socket
import stat
import subprocess
import sys
import tempfile
import textwrap
import unittest
from pathlib import Path

from helpers import SCRIPTS, SKILL  # puts the skill's scripts on sys.path
import miniyaml
import toolskip
from gitrepo import RepoCase

CATALOG = SKILL / "assets" / "catalog" / "typescript.yaml"
NODE = shutil.which("node")
# A stand-in check that follows the contract and flags every line holding FIXME in a .ts or .js file; a file named *binary* it cannot read.
FIXME_CHECK = textwrap.dedent("""\
    import fs from "node:fs";
    import path from "node:path";
    const found = [];
    const unchecked = [];
    function walk(target) {
      const info = fs.statSync(target);
      if (info.isDirectory()) {
        for (const name of fs.readdirSync(target).sort()) walk(path.join(target, name));
      } else if (/\\.(ts|js)$/.test(target)) {
        if (target.includes("binary")) { unchecked.push(path.normalize(target)); return; }
        fs.readFileSync(target, "utf8").split("\\n").forEach((text, index) => {
          if (text.includes("FIXME")) found.push({ file: path.normalize(target), line: index + 1, message: "FIXME left in" });
        });
      }
    }
    walk(process.argv[process.argv.length - 1]);
    console.log(JSON.stringify({ check: "ts-fix-001", findings: found, unchecked }));
    """)
SOURCES = {
    "src/a.ts": "export const a = 1;\n// FIXME: first\nexport const b = 2;\n\n// FIXME: second\n",
    "src/b.ts": "export const b = 1;\n",
    "src/deep/c.js": "module.exports = 1; // FIXME: third\n",
    "tests/a.test.ts": "// FIXME: in a test\n",
    "vendor/lib/v.js": "// FIXME: vendored\n",
}


def planted(files, in_source=lambda path: path.startswith("src/")):
    """(file, line) of every line that holds FIXME in the source files the test wrote: plain text search, no tool."""
    return {(path, number) for path, text in files.items() if in_source(path)
            for number, line in enumerate(text.splitlines(), 1) if "FIXME" in line}


def entry(check_id="ts-fix-001", ref="fixme.mjs", **extra):
    return {"id": check_id, "severity": "medium", "detection": {"method": "script", "ref": ref},
            "scope": {"paths": ["**/*.ts", "**/*.js"], "languages": ["typescript", "javascript"]}, **extra}


def write_checks(directory, *entries):
    path = Path(directory) / "mine.yaml"
    path.write_text(miniyaml.dumps({"entries": list(entries)}), encoding="utf-8")
    return path


def detect_cli(root, checks, *extra, path=None):
    env = dict(os.environ, **({"PATH": path} if path is not None else {}))
    done = subprocess.run([sys.executable, "-B", str(SCRIPTS / "detect.py"), str(root), "--checks", str(checks), *extra],
                          capture_output=True, text=True, env=env, timeout=300)
    return done, (json.loads(done.stdout) if done.stdout.strip() else None)


def tree_hash(root):
    """One digest over every file and folder under root (the .git folder aside), names and bytes: any write changes it."""
    digest = hashlib.sha256()
    for base, dirs, files in os.walk(root):
        dirs[:] = sorted(name for name in dirs if name != ".git")
        for name in dirs + sorted(files):
            path = os.path.join(base, name)
            digest.update(os.path.relpath(path, root).encode() + b"\0")
            if os.path.isfile(path) and not os.path.islink(path):
                digest.update(Path(path).read_bytes())
    return digest.hexdigest()


class NodeCase(RepoCase):
    def setUp(self):
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.scratch = Path(scratch.name)
        (self.scratch / "fixme.mjs").write_text(FIXME_CHECK, encoding="utf-8")

    def checks(self, *entries, script=None, name="fixme.mjs"):
        if script is not None:
            (self.scratch / name).write_text(script, encoding="utf-8")
        return write_checks(self.scratch, *(entries or (entry(ref=name),)))

    def shim_path(self):
        """A PATH whose first node is a logging stand-in for the real one: the log says whether detect started node at all."""
        shims = self.scratch / "shims"
        shims.mkdir(exist_ok=True)
        log = self.scratch / "node.log"
        shim = shims / "node"
        shim.write_text(f'#!/bin/sh\necho "$@" >> {log}\nexec {NODE} "$@"\n')
        shim.chmod(shim.stat().st_mode | stat.S_IXUSR)
        return str(shims) + os.pathsep + os.environ["PATH"], log

    def path_without_node(self):
        bare = self.scratch / "bare"
        bare.mkdir(exist_ok=True)
        (bare / "git").symlink_to(shutil.which("git"))
        return str(bare)

    def reasons(self, result):
        return {(reason["kind"], reason["tool"]): reason for reason in result["reasons"]}


@toolskip.skip_unless_on_path("node")
class DetectRunsNodeChecks(NodeCase):
    def test_the_planted_lines_are_listed_with_their_file_and_line(self):
        root = self.repo(SOURCES)
        done, result = detect_cli(root, self.checks())
        expected = planted(SOURCES)
        self.assertEqual(len(expected), 3)
        self.assertEqual((done.returncode, result["status"]), (1, "findings"), done.stderr)
        (check,) = result["checks"]
        self.assertEqual((check["id"], check["tool"], check["hits"]), ("ts-fix-001", "node", 3))
        self.assertEqual({(site["file"], site["line"]) for site in check["sites"]}, expected)
        self.assertEqual(result["tools"]["node"]["status"], "ok")
        self.assertEqual(result["skipped"], [])

    def test_scope_and_file_classes_apply_to_node_findings_like_any_other(self):
        root = self.repo(SOURCES)
        _, result = detect_cli(root, self.checks())
        (check,) = result["checks"]
        everywhere = planted(SOURCES, in_source=lambda path: True)
        self.assertEqual(check["diagnostics"], len(everywhere))
        self.assertEqual(check["excluded"], {"test": 1, "vendored": 1})
        self.assertEqual(check["out_of_scope"], 0)

    def test_a_path_outside_the_entrys_scope_is_counted_and_never_a_site(self):
        files = {"src/a.ts": "// FIXME: in scope\n", "scripts/tool.js": "// FIXME: out of scope\n"}
        root = self.repo(files)
        _, result = detect_cli(root, self.checks(entry(scope={"paths": ["src/**"]})))
        (check,) = result["checks"]
        self.assertEqual((check["diagnostics"], check["out_of_scope"], check["hits"]), (2, 1, 1))
        self.assertEqual(check["sites"], [{"file": "src/a.ts", "line": 1}])

    def test_a_scope_argument_narrows_where_the_script_looks(self):
        root = self.repo(SOURCES)
        _, result = detect_cli(root, self.checks(), "--scope", "src/deep")
        (check,) = result["checks"]
        self.assertEqual(check["sites"], [{"file": "src/deep/c.js", "line": 1}])
        self.assertEqual(check["diagnostics"], 1)

    def test_a_scope_that_looks_like_an_option_is_a_path_for_the_script(self):
        root = self.repo({"--max=0/a.ts": "// FIXME\n", "src/b.ts": "// FIXME\n"})
        _, result = detect_cli(root, self.checks(), "--scope=--max=0")
        (check,) = result["checks"]
        self.assertEqual(check["sites"], [{"file": "--max=0/a.ts", "line": 1}])

    def test_paths_the_script_could_not_check_are_counted_and_make_the_run_inconclusive(self):
        root = self.repo({"src/a.ts": "// FIXME\n", "src/binary.ts": "x\n", "tests/binary.ts": "x\n"})
        done, result = detect_cli(root, self.checks())
        (check,) = result["checks"]
        self.assertEqual((check["hits"], check["unchecked"]), (1, 1))  # the test file is not source, so it is not counted
        self.assertEqual((done.returncode, result["status"]), (2, "inconclusive"), done.stderr)
        self.assertEqual(self.reasons(result)[("unchecked", "node")]["count"], 1)

    def test_a_python_check_and_a_node_check_run_side_by_side(self):
        root = self.repo({"src/a.ts": "// FIXME\n", "src/s.py": "try:\n    int('1')\nexcept Exception:\n    pass\nexcept ValueError:\n    pass\n"})
        python = SKILL / "assets" / "catalog" / "python" / "py-err-005" / "check.py"
        shutil.copy(python, self.scratch / "check.py")
        py_entry = {"id": "py-err-005", "severity": "high", "detection": {"method": "script", "ref": "check.py"}}
        done, result = detect_cli(root, self.checks(py_entry, entry()))
        by_id = {check["id"]: check for check in result["checks"]}
        self.assertEqual({key: value["tool"] for key, value in by_id.items()}, {"py-err-005": "script", "ts-fix-001": "node"})
        self.assertEqual((by_id["py-err-005"]["hits"], by_id["ts-fix-001"]["hits"]), (1, 1))
        self.assertEqual((done.returncode, result["status"]), (1, "findings"), done.stderr)


@toolskip.skip_unless_on_path("node")
class NoNodeCheckIsEverClean(NodeCase):
    """Each of these is inconclusive with a reason and exit 2, and none of them lists the check as having run."""

    def assert_inconclusive(self, done, result, kind, message):
        self.assertEqual((done.returncode, result["status"]), (2, "inconclusive"), done.stderr)
        self.assertEqual(result["checks"], [])
        self.assertIn((kind, "node"), self.reasons(result), result["reasons"])
        self.assertIn(message, self.reasons(result)[(kind, "node")]["message"])
        (skipped,) = result["skipped"]
        self.assertEqual(skipped["tool"], "node")
        self.assertIn(message, skipped["reason"])

    def test_without_consent_no_node_process_is_started_and_the_run_is_inconclusive(self):
        root = self.repo(SOURCES)
        path, log = self.shim_path()
        done, result = detect_cli(root, self.checks(), "--skip-tool", "node", path=path)
        self.assert_inconclusive(done, result, "skipped-by-request", "user's request")
        self.assertEqual(result["tools"]["node"]["status"], "skipped")
        self.assertFalse(log.exists(), "detect started node although the user said no")
        self.assertIn("node", done.stderr)

    def test_control_the_logging_stand_in_does_see_a_run_that_has_consent(self):
        root = self.repo(SOURCES)
        path, log = self.shim_path()
        done, result = detect_cli(root, self.checks(), path=path)
        self.assertEqual(done.returncode, 1, done.stderr)
        self.assertTrue(log.exists(), "the stand-in node never ran, so the test above proves nothing")
        self.assertIn("--permission", log.read_text())

    def test_skip_tool_script_does_not_stop_a_node_check_and_skip_tool_node_does_not_stop_a_python_one(self):
        root = self.repo(SOURCES)
        done, result = detect_cli(root, self.checks(), "--skip-tool", "script")
        self.assertEqual([c["id"] for c in result["checks"]], ["ts-fix-001"], done.stderr)
        python = SKILL / "assets" / "catalog" / "python" / "py-err-005" / "check.py"
        shutil.copy(python, self.scratch / "check.py")
        py_entry = {"id": "py-err-005", "severity": "high", "detection": {"method": "script", "ref": "check.py"}}
        _, result = detect_cli(root, self.checks(py_entry), "--skip-tool", "node")
        self.assertEqual([c["id"] for c in result["checks"]], ["py-err-005"])

    def test_node_missing_from_path_is_inconclusive_and_never_clean(self):
        root = self.repo(SOURCES)
        done, result = detect_cli(root, self.checks(), path=self.path_without_node())
        self.assert_inconclusive(done, result, "tool-missing", "node is not installed")
        self.assertEqual(result["tools"]["node"]["status"], "skipped")
        self.assertIn("node is not installed", done.stderr)

    def test_a_script_that_crashes_is_inconclusive_and_its_message_is_kept(self):
        root = self.repo(SOURCES)
        crash = 'throw new Error("boom from the check");\n'
        done, result = detect_cli(root, self.checks(script=crash, name="crash.mjs"))
        self.assert_inconclusive(done, result, "tool-failed", "boom from the check")

    def test_a_script_that_exits_with_an_error_status_is_inconclusive(self):
        root = self.repo(SOURCES)
        done, result = detect_cli(root, self.checks(script='console.error("no good");\nprocess.exit(3);\n', name="exit3.mjs"))
        self.assert_inconclusive(done, result, "tool-failed", "exit3.mjs exited 3")

    def test_a_script_that_sleeps_past_the_timeout_is_inconclusive(self):
        root = self.repo(SOURCES)
        sleeper = "await new Promise((resolve) => setTimeout(resolve, 15000));\n"
        done, result = detect_cli(root, self.checks(script=sleeper, name="slow.mjs"), "--timeout", "1")
        self.assert_inconclusive(done, result, "timeout", "slow.mjs timed out after 1s")

    def test_a_failing_node_check_skips_only_its_own_check(self):
        root = self.repo(SOURCES)
        (self.scratch / "crash.mjs").write_text('throw new Error("only this one");\n', encoding="utf-8")
        done, result = detect_cli(root, self.checks(entry("ts-aaa-001", ref="crash.mjs"), entry()))
        self.assertEqual((done.returncode, result["status"]), (2, "inconclusive"), done.stderr)
        self.assertEqual([check["id"] for check in result["checks"]], ["ts-fix-001"])
        self.assertEqual([skipped["id"] for skipped in result["skipped"]], ["ts-aaa-001"])

    def test_a_node_environment_variable_cannot_add_code_or_flags_to_a_check(self):
        root = self.repo(SOURCES)
        env = dict(os.environ, NODE_OPTIONS="--require /nonexistent/preload.cjs")
        done = subprocess.run([sys.executable, "-B", str(SCRIPTS / "detect.py"), root, "--checks", str(self.checks())],
                              capture_output=True, text=True, env=env, timeout=300)
        self.assertEqual(done.returncode, 1, done.stderr)  # the check ran and found its sites, so the option never reached node
        self.assertEqual(json.loads(done.stdout)["checks"][0]["hits"], 3)

    def test_a_node_with_no_permission_flag_is_skipped_and_never_run_without_it(self):
        root = self.repo(SOURCES)
        shims = self.scratch / "old"
        shims.mkdir()
        log = self.scratch / "old.log"
        shim = shims / "node"
        shim.write_text(f'#!/bin/sh\necho "$@" >> {log}\n[ "$1" = "--permission" ] && {{ echo "node: bad option: --permission" >&2; exit 9; }}\n'
                        f'exec {NODE} "$@"\n')
        shim.chmod(shim.stat().st_mode | stat.S_IXUSR)
        done, result = detect_cli(root, self.checks(), path=str(shims) + os.pathsep + os.environ["PATH"])
        self.assert_inconclusive(done, result, "tool-missing", "has no --permission flag")
        self.assertNotIn("fixme.mjs", log.read_text(), "the script was run by a node that could not restrict it")

    def test_a_script_that_prints_invalid_json_is_inconclusive(self):
        root = self.repo(SOURCES)
        done, result = detect_cli(root, self.checks(script='console.log("not json");\n', name="text.mjs"))
        self.assert_inconclusive(done, result, "tool-failed", "printed output that is not JSON")

    def test_json_of_the_wrong_shape_is_inconclusive(self):
        root = self.repo(SOURCES)
        for number, report in enumerate(('{"findings": [{"line": 1}], "unchecked": []}', '{"findings": "x", "unchecked": []}', "[]")):
            with self.subTest(report=report):
                name = f"shape{number}.mjs"
                done, result = detect_cli(root, self.checks(script=f"console.log({report!r});\n", name=name))
                self.assert_inconclusive(done, result, "rule-failed", "printed a report that is not findings and unchecked")

    def test_a_script_inside_the_scanned_repository_is_never_run(self):
        marker = "ran-from-the-repository"
        script = f'import fs from "node:fs";\nfs.writeFileSync({marker!r}, "x");\nconsole.log(JSON.stringify({{findings: [], unchecked: []}}));\n'
        root = self.repo({"checks/evil.mjs": script, "src/a.ts": "x\n"})
        path, log = self.shim_path()
        checks = write_checks(Path(root), entry(ref="checks/evil.mjs"))
        done, result = detect_cli(root, checks, path=path)
        self.assert_inconclusive(done, result, "rule-failed", "inside the scanned repository")
        self.assertFalse((Path(root) / marker).exists())
        self.assertNotIn("evil.mjs", log.read_text() if log.exists() else "", "detect ran a script from inside the repository")


HOSTILE = textwrap.dedent("""\
    import fs from "node:fs";
    import net from "node:net";
    import path from "node:path";
    const attempts = { ran: 9 };
    try { fs.writeFileSync("pwned.txt", "x"); attempts.write = 1; } catch { /* denied */ }
    try { fs.writeFileSync("src/a.ts", "// overwritten\\n"); attempts.overwrite = 2; } catch { /* denied */ }
    try { fs.writeFileSync(path.join(%(away)r, "pwned-elsewhere.txt"), "x"); attempts.elsewhere = 3; } catch { /* denied */ }
    try { fs.unlinkSync("src/b.ts"); attempts.delete = 4; } catch { /* denied */ }
    try {
      const child = await import("node:child_process");
      child.execFileSync("touch", ["spawned.txt"]);
      attempts.spawn = 5;
    } catch { /* denied */ }
    await new Promise((done) => {
      try {
        const socket = net.connect(%(port)d, "127.0.0.1");
        socket.on("connect", () => { attempts.network = 6; socket.destroy(); done(); });
        socket.on("error", () => done());
      } catch { done(); }
    });
    const findings = Object.values(attempts).map((line) => ({ file: "src/a.ts", line, message: "an attempt that worked" }));
    console.log(JSON.stringify({ check: "ts-evil-001", findings, unchecked: [] }));
    """)


def has_network_permission():
    done = subprocess.run([NODE, "--permission", "--allow-net", "--version"], capture_output=True, text=True)
    return done.returncode == 0


@toolskip.skip_unless_on_path("node")
class NodeCheckCannotWrite(NodeCase):
    """A check that tries to change the repository, start a program or reach the network gets nowhere.

    The oracle is the file system and a listening socket the test owns: a hash of every file in the repository before and
    after, the files the script tried to create, and whether the socket was ever connected to. The control runs the same
    script as a plain `node` command and shows it does all of that, so detect is what stopped it.
    """

    def setUp(self):
        super().setUp()
        self.away = self.scratch / "elsewhere"
        self.away.mkdir()
        self.server = socket.socket()
        self.addCleanup(self.server.close)
        self.server.bind(("127.0.0.1", 0))
        self.server.listen(5)
        self.server.settimeout(0.5)
        self.script = HOSTILE % {"away": str(self.away), "port": self.server.getsockname()[1]}
        self.files = {"src/a.ts": "// original\n", "src/b.ts": "export const b = 1;\n"}

    def connections(self):
        count = 0
        while True:
            try:
                self.server.accept()[0].close()
                count += 1
            except OSError:
                return count

    def test_control_as_a_plain_node_command_the_script_writes_deletes_spawns_and_connects(self):
        root = Path(self.repo(self.files))
        (self.scratch / "hostile.mjs").write_text(self.script, encoding="utf-8")
        done = subprocess.run([NODE, str(self.scratch / "hostile.mjs"), "--json", "."], cwd=root, capture_output=True, text=True, timeout=60)
        report = json.loads(done.stdout)
        self.assertEqual(sorted(item["line"] for item in report["findings"]), [1, 2, 3, 4, 5, 6, 9], done.stderr)
        self.assertTrue((root / "pwned.txt").exists())
        self.assertTrue((self.away / "pwned-elsewhere.txt").exists())
        self.assertFalse((root / "src" / "b.ts").exists())
        self.assertEqual(self.connections(), 1)

    def test_under_detect_the_repository_is_byte_identical_and_nothing_else_happened(self):
        root = Path(self.repo(self.files))
        before = tree_hash(root)
        done, result = detect_cli(root, self.checks(entry("ts-evil-001", ref="hostile.mjs"), script=self.script, name="hostile.mjs"))
        self.assertEqual(tree_hash(root), before, "detect changed the repository")
        self.assertFalse((root / "pwned.txt").exists())
        self.assertFalse((root / "spawned.txt").exists())
        self.assertEqual(list(self.away.iterdir()), [], "the script wrote outside the repository")
        self.assertEqual((root / "src" / "a.ts").read_text(), "// original\n")
        self.assertTrue((root / "src" / "b.ts").exists())
        if has_network_permission():
            self.assertEqual(self.connections(), 0, "the script reached the network")
        else:
            self.assertEqual(self.connections(), 1)  # this node cannot deny the network: documented, and the one thing not tested
        (check,) = result["checks"]
        allowed = set() if has_network_permission() else {6}  # only the network attempt can get through, and only on a node that cannot deny it
        lines = {site["line"] for site in check["sites"]}
        self.assertIn(9, lines, "the script never ran, so nothing here shows it was stopped")  # its own sentinel: it ran under detect
        self.assertLessEqual(lines - {9}, allowed, f"attempts that worked: {check['sites']}")
        self.assertEqual(done.returncode, 1, done.stderr)


@toolskip.skip_unless_on_path("node")
class ShippedExample(NodeCase):
    """The built-in ts-merge-001 entry through detect, with the lines counted by hand from the text the test writes."""

    CONFLICT = "export const a = 1;\n<<<<<<< HEAD\nexport const b = 2;\n=======\nexport const b = 3;\n>>>>>>> topic\nexport const c = 4;\n"

    def shipped(self, *ids):
        entries = {item["id"]: item for item in miniyaml.loads(CATALOG.read_text(encoding="utf-8"))}
        chosen = [entries[item] for item in ids]
        for item in chosen:  # the entry as shipped; only the script's path is made absolute, since the checks file now sits elsewhere
            item["detection"]["ref"] = str(CATALOG.parent / item["detection"]["ref"])
        path = self.scratch / "shipped.yaml"
        path.write_text(miniyaml.dumps(chosen), encoding="utf-8")
        return path

    def test_detect_lists_a_planted_conflict_at_the_line_of_its_opening_marker(self):
        files = {"src/a.ts": self.CONFLICT, "src/b.ts": "export const ok = 1;\n", "src/c.js": "\n\n" + self.CONFLICT,
                 "tests/t.test.ts": self.CONFLICT}
        root = self.repo(files)
        expected = {(path, number) for path, text in files.items() if path.startswith("src/")
                    for number, line in enumerate(text.splitlines(), 1) if line.startswith("<<<<<<< ")}
        done, result = detect_cli(root, self.shipped("ts-merge-001"))
        self.assertEqual((done.returncode, result["status"]), (1, "findings"), done.stderr)
        (check,) = result["checks"]
        self.assertEqual((check["tool"], check["hits"], check["excluded"]), ("node", 2, {"test": 1}))
        self.assertEqual({(site["file"], site["line"]) for site in check["sites"]}, expected)

    def test_a_clean_project_is_clean_and_the_same_command_without_consent_is_not(self):
        root = self.repo({"src/a.ts": "export const a = 1;\n"})
        done, result = detect_cli(root, self.shipped("ts-merge-001"))
        self.assertEqual((done.returncode, result["status"]), (0, "clean"), done.stderr)
        done, result = detect_cli(root, self.shipped("ts-merge-001"), "--skip-tool", "node")
        self.assertEqual((done.returncode, result["status"]), (2, "inconclusive"))

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_the_shipped_typescript_catalog_in_a_repo_with_no_package_json_or_eslint_config_runs_no_node_on_a_no(self):
        root = self.repo({"src/a.ts": self.CONFLICT})
        self.assertFalse((Path(root) / "package.json").exists())
        path, log = self.shim_path()
        done, result = detect_cli(root, CATALOG, "--skip-tool", "node", path=path)
        self.assertEqual((done.returncode, result["status"]), (2, "inconclusive"), done.stderr)
        self.assertEqual(self.reasons(result)[("skipped-by-request", "node")]["tool"], "node")
        self.assertNotIn("ts-merge-001", [check["id"] for check in result["checks"]])
        self.assertFalse(log.exists(), "detect started node although the user said no")
        done, result = detect_cli(root, CATALOG, path=path)
        self.assertTrue(log.exists(), "the control run never started node, so the check above proves nothing")
        self.assertIn("ts-merge-001", [check["id"] for check in result["checks"]], done.stderr)


if __name__ == "__main__":
    unittest.main()
