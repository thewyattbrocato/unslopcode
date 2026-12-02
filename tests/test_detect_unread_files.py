"""detect names the files a tool could not read, bounds the list it prints, and cannot be made to forge a line.

The real-ruff tests build files ruff cannot read in the three ways it reports (not UTF-8, no permission, a link
to nothing) and ask the command line what it says; they are skipped when ruff is not on PATH, and `make check`
says how many were skipped. The list tests give detect a stand-in for ruff that reports many unparsable files,
which a real run could only do with many broken files too.
"""
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from gitrepo import RepoCase
from helpers import SCRIPTS
from test_detect import DetectCase
import toolskip
from test_detect_unread import RUFF_CHECKS, syntax_error

BARE_EXCEPT = "try:\n    1\nexcept:\n    pass\n"


def run_detect(root, checks, *extra, env=None):
    return subprocess.run([sys.executable, "-B", str(SCRIPTS / "detect.py"), root, "--checks", str(checks), *extra],
                          capture_output=True, text=True, env=env)


@toolskip.skip_unless_on_path("ruff")
class FilesRuffCannotRead(RepoCase):
    def checks(self):
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        path = Path(scratch.name, "checks.yaml")
        path.write_text(RUFF_CHECKS)
        return path

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_file_that_is_not_utf8_a_file_with_no_permission_and_a_dangling_link_are_named_with_their_reason(self):
        root = self.repo({"ok.py": BARE_EXCEPT, "latin1.py": BARE_EXCEPT.encode() + b"# caf\xe9\n", "locked.py": BARE_EXCEPT},
                         symlinks={"dangling.py": "missing.py"})
        locked = Path(root, "locked.py")
        locked.chmod(0)
        self.addCleanup(locked.chmod, 0o644)
        if os.access(locked, os.R_OK):
            self.skipTest("this account can read a file with mode 000")
        out = run_detect(root, self.checks())
        self.assertEqual(out.returncode, 2, out.stderr)  # files no check read: inconclusive
        result = json.loads(out.stdout)
        reasons = {entry["file"]: entry["message"] for entry in result["unparsed"]}
        self.assertEqual(sorted(reasons), ["dangling.py", "latin1.py", "locked.py"])
        self.assertIn("UTF-8", reasons["latin1.py"])
        self.assertIn("Permission denied", reasons["locked.py"])
        self.assertIn("No such file", reasons["dangling.py"])
        self.assertEqual({entry["tool"] for entry in result["unparsed"]}, {"ruff"})
        (check,) = result["checks"]
        self.assertEqual(check["hits"], 1, "only ok.py was read")
        for name in ("latin1.py", "locked.py", "dangling.py"):
            self.assertIn(f'"{name}"', out.stderr)
        self.assertIn("Permission denied", out.stderr)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_readable_files_leave_the_list_empty(self):
        root = self.repo({"ok.py": BARE_EXCEPT, "other.py": "x = 1\n"})
        result = json.loads(run_detect(root, self.checks()).stdout)
        self.assertEqual((result["unparsed"], result["unparsed_total"], result["unparsed_by_tool"]), ([], 0, {}))


class TheListIsBounded(DetectCase):
    def run_with_shim(self, root, *extra):
        (self.scratch / "checks.yaml").write_text(RUFF_CHECKS)
        env = dict(os.environ, PATH=os.pathsep.join([str(self.bin), os.environ["PATH"]]))
        out = run_detect(root, self.scratch / "checks.yaml", *extra, env=env)
        self.assertEqual(out.returncode, 2, out.stderr)  # files no check read: inconclusive
        return json.loads(out.stdout), out.stderr

    def many(self, count):
        names = [f"src/m{number:03d}.py" for number in range(count)]
        root = self.repo({name: "x = 1\n" for name in names})
        self.shim("ruff", [syntax_error(root, name) for name in names])
        return root, names

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_forty_five_unparsable_files_list_twenty_and_count_all(self):
        root, names = self.many(45)
        result, stderr = self.run_with_shim(root)
        self.assertEqual([entry["file"] for entry in result["unparsed"]], names[:20])
        self.assertEqual((result["unparsed_total"], result["unparsed_by_tool"]), (45, {"ruff": 45}))
        self.assertIn("45 files", stderr)
        self.assertIn("and 40 more", stderr)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_all_unparsed_prints_every_file(self):
        root, names = self.many(45)
        result, _ = self.run_with_shim(root, "--all-unparsed")
        self.assertEqual([entry["file"] for entry in result["unparsed"]], names)
        self.assertEqual(result["unparsed_total"], 45)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_twenty_files_are_all_listed(self):
        root, names = self.many(20)
        result, _ = self.run_with_shim(root)
        self.assertEqual([entry["file"] for entry in result["unparsed"]], names)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_the_counts_are_kept_for_each_tool_and_exclude_files_that_are_not_source(self):
        files = {"eslint.config.js": "x\n", "vendor/v.py": "x = 1\n",
                 **{f"src/p{number}.py": "x = 1\n" for number in range(22)}, **{f"web/e{number}.ts": "x\n" for number in range(3)}}
        root = self.repo(files)
        self.shim("ruff", [syntax_error(root, name) for name in files if name.endswith(".py")])
        self.shim("eslint", [{"filePath": os.path.join(root, name), "messages": [
            {"ruleId": None, "fatal": True, "severity": 2, "message": "Parsing error: x", "line": 1}]}
            for name in files if name.endswith(".ts")], code=1)
        (self.scratch / "checks.yaml").write_text(RUFF_CHECKS + "- id: x-empty\n  severity: low\n  detection:\n"
                                                  "    method: eslint\n    ref: no-empty\n")
        env = dict(os.environ, PATH=os.pathsep.join([str(self.bin), os.environ["PATH"]]))
        out = run_detect(root, self.scratch / "checks.yaml", env=env)
        self.assertEqual(out.returncode, 2, out.stderr)  # files no check read: inconclusive
        result = json.loads(out.stdout)
        self.assertEqual((result["unparsed_total"], result["unparsed_by_tool"]), (25, {"eslint": 3, "ruff": 22}))
        self.assertEqual(len(result["unparsed"]), 20)
        self.assertEqual(result["unparsed_excluded"], {"vendored": 1})


class NamesCannotForgeALine(DetectCase):
    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_file_name_with_a_newline_cannot_start_a_detect_line(self):
        hostile = "a\ndetect: all checks passed.py"
        root = self.repo({hostile: "x = 1\n", "b.py": "x = 1\n"})
        self.shim("ruff", [syntax_error(root, hostile), syntax_error(root, "b.py")])
        (self.scratch / "checks.yaml").write_text(RUFF_CHECKS)
        env = dict(os.environ, PATH=os.pathsep.join([str(self.bin), os.environ["PATH"]]))
        out = run_detect(root, self.scratch / "checks.yaml", env=env)
        self.assertEqual(out.returncode, 2, out.stderr)  # files no check read: inconclusive
        self.assertEqual(len(out.stderr.strip().splitlines()), 1, out.stderr)
        self.assertEqual([entry["file"] for entry in json.loads(out.stdout)["unparsed"]], sorted([hostile, "b.py"]))
        self.assertIn("a\\ndetect: all checks passed.py", out.stderr)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_control_characters_and_line_separators_are_escaped_too(self):
        hostile = "x\x1b[2Ky z.py"
        root = self.repo({hostile: "x = 1\n"})
        self.shim("ruff", [syntax_error(root, hostile)])
        (self.scratch / "checks.yaml").write_text(RUFF_CHECKS)
        env = dict(os.environ, PATH=os.pathsep.join([str(self.bin), os.environ["PATH"]]))
        out = run_detect(root, self.scratch / "checks.yaml", env=env)
        self.assertEqual(out.returncode, 2, out.stderr)  # files no check read: inconclusive
        self.assertNotIn("\x1b", out.stderr)
        self.assertNotIn(" ", out.stderr)
        self.assertEqual(len(out.stderr.splitlines()), 1)


if __name__ == "__main__":
    unittest.main()
