"""The command line every project-written check script shares, run on all of them."""
# Assisted-by: Claude Code (agent worker), approved by the project owner
import json
import os
import stat
import tempfile
import unittest
from pathlib import Path

from checkrun import run, script_of

# The mutant harness sets CHECKS_ONLY to the one check it weakened, so a run does not repeat the other two.
IDS = tuple((os.environ.get("CHECKS_ONLY") or "py-err-005,py-init-001,py-cplx-003").split(","))
# A file each check reports exactly once: the first hand-marked fixture line is its only expected finding.
VIOLATING = {
    "py-err-005": "try:\n    int('1')\nexcept Exception:\n    pass\nexcept ValueError:\n    pass\n",
    "py-init-001": "class A:\n    def __init__(self):\n        self.x = 1\n\n\nclass B(A):\n    def __init__(self):\n        self.y = 2\n",
    "py-cplx-003": "def f(a, b, c, d, e):\n    if a:\n        for x in b:\n            if x:\n                for y in c:\n"
                   "                    if y:\n                        for z in d:\n                            if z:\n"
                   "                                return e\n",
}
LINE = {"py-err-005": 5, "py-init-001": 7, "py-cplx-003": 1}
# A file whose analysis recurses past the interpreter's limit: it must be listed, never crash the script.
DEEP = {
    "py-err-005": "class C0(Exception):\n    pass\n" + "".join(f"class C{n}(C{n - 1}):\n    pass\n" for n in range(1, 3000))
                  + "try:\n    pass\nexcept C0:\n    pass\nexcept C2999:\n    pass\n",
    "py-init-001": "class C0:\n    def __init__(self):\n        self.x = 1\n"
                   + "".join(f"class C{n}(C{n - 1}):\n    pass\n" for n in range(1, 3000))
                   + "class Last(C2999):\n    def __init__(self):\n        self.y = 2\n",
    "py-cplx-003": "def f(a):\n    return a" + " + 1" * 20000 + "\n",
}
SIZE_CAP = 2_000_000  # bytes; a larger file is listed as not checked instead of being read


class SharedCommandLine(unittest.TestCase):
    def tree(self, check_id, files):
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        root = Path(scratch.name)
        for relative, text in files.items():
            path = root / relative
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text.replace("<violation>", VIOLATING[check_id]), encoding="utf-8")
        return root

    def report(self, check_id, root, *args):
        """The --json report; its exit status must be the one its own status names (test_check_status.py counts those by hand)."""
        done = run(script_of(check_id), "--json", *args, cwd=root)
        found = json.loads(done.stdout)
        self.assertEqual(done.returncode, {"clean": 0, "findings": 1, "inconclusive": 2}[found["status"]], done.stderr)
        return found

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_help_describes_the_usage_and_exits_zero(self):
        for check_id in IDS:
            with self.subTest(check_id):
                done = run(script_of(check_id), "--help")
                self.assertEqual(done.returncode, 0)
                self.assertIn("--exclude", done.stdout)
                self.assertIn("PATH", done.stdout)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_path_that_does_not_exist_is_a_usage_error(self):
        for check_id in IDS:
            with self.subTest(check_id):
                done = run(script_of(check_id), "no-such-dir")
                self.assertEqual(done.returncode, 2)
                self.assertIn("no such path: no-such-dir", done.stderr)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_exit_status_is_1_for_findings_and_0_for_a_clean_tree(self):
        for check_id in IDS:
            with self.subTest(check_id):
                root = self.tree(check_id, {"pkg/a.py": "<violation>", "pkg/clean.py": "x = 1\n"})
                done = run(script_of(check_id), cwd=root)
                self.assertEqual(done.returncode, 1)
                self.assertTrue(done.stdout.startswith(f"pkg/a.py:{LINE[check_id]}: {check_id}: "), done.stdout)
                self.assertEqual(len(done.stdout.splitlines()), 1)
                self.assertEqual(len(self.report(check_id, root)["findings"]), 1)
                self.assertEqual(run(script_of(check_id), "pkg/clean.py", cwd=root).returncode, 0)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_directory_walk_skips_hidden_vendored_and_linked_files(self):
        for check_id in IDS:
            with self.subTest(check_id):
                skipped = [".hidden/a.py", "node_modules/a.py", "venv/a.py", "x/site-packages/a.py", "__pycache__/a.py"]
                root = self.tree(check_id, {"src/deep/a.py": "<violation>", "src/notes.txt": "<violation>",
                                            **{path: "<violation>" for path in skipped}})
                (root / "src" / "linked.py").symlink_to(root / "src" / "deep" / "a.py")
                found = self.report(check_id, root)
                self.assertEqual([item["file"] for item in found["findings"]], ["src/deep/a.py"])

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_exclude_skips_matching_paths_and_may_repeat(self):
        for check_id in IDS:
            with self.subTest(check_id):
                root = self.tree(check_id, {"a/x.py": "<violation>", "b/y.py": "<violation>", "c/z.py": "<violation>"})
                found = self.report(check_id, root, "--exclude", "a/*", "--exclude", "*/y.py")
                self.assertEqual([item["file"] for item in found["findings"]], ["c/z.py"])

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_file_that_is_not_python_is_listed_not_checked_and_never_hides_the_others(self):
        for check_id in IDS:
            with self.subTest(check_id):
                root = self.tree(check_id, {"ok.py": "<violation>", "broken.py": "def (:\n", "nul.py": "x = 1\n"})
                (root / "nul.py").write_bytes(b"x = 1\x00\n")
                (root / "latin.py").write_bytes(b"# coding: utf-8\nx = '\xff'\n")
                found = self.report(check_id, root)
                self.assertEqual([item["file"] for item in found["findings"]], ["ok.py"])
                self.assertEqual(sorted(found["unchecked"]), ["broken.py", "latin.py", "nul.py"])
                plain = run(script_of(check_id), cwd=root)
                self.assertEqual(plain.returncode, 2)  # a finding, and a path not checked: inconclusive
                self.assertIn("broken.py: not checked", plain.stderr)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_file_named_on_the_command_line_is_checked_even_if_hidden(self):
        for check_id in IDS:
            with self.subTest(check_id):
                root = self.tree(check_id, {".hidden/a.py": "<violation>"})
                found = self.report(check_id, root, ".hidden/a.py")
                self.assertEqual([item["file"] for item in found["findings"]], [".hidden/a.py"])

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_path_is_reported_in_its_plain_form_however_it_was_written(self):
        # detect and the exported gate both read these names back, so `./a.py` and `pkg/../a.py` must come out as `a.py`.
        for check_id in IDS:
            with self.subTest(check_id):
                root = self.tree(check_id, {"a.py": "<violation>", "pkg/b.py": "<violation>"})
                for given, shown in (("./a.py", "a.py"), ("pkg/../a.py", "a.py"), ("./pkg", "pkg/b.py"), ("pkg/./", "pkg/b.py")):
                    found = self.report(check_id, root, given)
                    self.assertEqual([item["file"] for item in found["findings"]], [shown], given)
                    plain = run(script_of(check_id), given, cwd=root)
                    self.assertTrue(plain.stdout.startswith(f"{shown}:"), plain.stdout)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_the_script_never_runs_the_code_it_reads(self):
        for check_id in IDS:
            with self.subTest(check_id):
                marker = "was-imported"
                root = self.tree(check_id, {"a.py": f"import pathlib\npathlib.Path({marker!r}).write_text('x')\n<violation>"})
                self.report(check_id, root)
                self.assertFalse((root / marker).exists())

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    @unittest.skipIf(hasattr(os, "geteuid") and os.geteuid() == 0, "root can read any directory")
    def test_a_directory_that_cannot_be_read_is_listed_as_not_checked(self):
        for check_id in IDS:
            with self.subTest(check_id):
                root = self.tree(check_id, {"ok.py": "<violation>", "locked/a.py": "<violation>"})
                locked = root / "locked"
                locked.chmod(0)
                self.addCleanup(locked.chmod, stat.S_IRWXU)
                found = self.report(check_id, root)
                self.assertEqual([item["file"] for item in found["findings"]], ["ok.py"])
                self.assertEqual(found["unchecked"], ["locked"])
                plain = run(script_of(check_id), cwd=root)
                self.assertEqual(plain.returncode, 2)  # a finding, and a folder not checked: inconclusive
                self.assertIn("locked: not checked", plain.stderr)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_named_pipe_called_x_py_does_not_hang_the_check_and_is_listed(self):
        for check_id in IDS:
            with self.subTest(check_id):
                root = self.tree(check_id, {"ok.py": "<violation>"})
                os.mkfifo(root / "pipe.py")
                done = run(script_of(check_id), "--json", cwd=root, timeout=10)
                self.assertEqual(done.returncode, 2, done.stderr)  # a finding, and a pipe not checked: inconclusive
                found = json.loads(done.stdout)
                self.assertEqual([item["file"] for item in found["findings"]], ["ok.py"])
                self.assertEqual(found["unchecked"], ["pipe.py"])

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_exit_status_is_2_when_not_one_file_could_be_read_and_stays_2_beside_a_good_one(self):
        for check_id in IDS:
            with self.subTest(check_id):
                root = self.tree(check_id, {"old.py": "print 'python two'\n", "older.py": "exec 'x' in y\n"})
                done = run(script_of(check_id), cwd=root)
                self.assertEqual((done.returncode, done.stdout), (2, ""), done.stderr)
                self.assertIn("old.py: not checked", done.stderr)
                self.assertEqual(json.loads(run(script_of(check_id), "--json", cwd=root).stdout)["unchecked"],
                                 ["old.py", "older.py"])
                (root / "fine.py").write_text("x = 1\n", encoding="utf-8")
                self.assertEqual(run(script_of(check_id), cwd=root).returncode, 2)  # two paths are still unchecked
                empty = root / "empty"
                empty.mkdir()
                self.assertEqual(run(script_of(check_id), "empty", cwd=root).returncode, 0)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_file_over_the_size_cap_is_listed_not_read_and_one_at_the_cap_is_read(self):
        for check_id in IDS:
            with self.subTest(check_id):
                root = self.tree(check_id, {})
                for name, extra in (("at_cap.py", 0), ("over_cap.py", 1)):
                    body = VIOLATING[check_id] + "# "
                    (root / name).write_text(body + "x" * (SIZE_CAP - len(body) - 1 + extra) + "\n", encoding="utf-8")
                self.assertEqual((root / "at_cap.py").stat().st_size, SIZE_CAP)
                found = self.report(check_id, root)
                self.assertEqual([item["file"] for item in found["findings"]], ["at_cap.py"])
                self.assertEqual(found["unchecked"], ["over_cap.py"])

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_file_that_nests_past_the_recursion_limit_is_listed_and_the_others_are_still_checked(self):
        for check_id in IDS:
            with self.subTest(check_id):
                root = self.tree(check_id, {"ok.py": "<violation>", "deep.py": DEEP[check_id]})
                found = self.report(check_id, root)
                self.assertEqual([item["file"] for item in found["findings"]], ["ok.py"])
                self.assertEqual(found["unchecked"], ["deep.py"])

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_path_that_looks_like_an_option_can_follow_a_double_dash(self):
        for check_id in IDS:
            with self.subTest(check_id):
                root = self.tree(check_id, {"--max=0/a.py": "<violation>", "other/b.py": "<violation>"})
                done = run(script_of(check_id), "--json", "--", "--max=0", cwd=root)
                self.assertEqual(done.returncode, 1, done.stderr)  # one planted finding, every path checked
                self.assertEqual([item["file"] for item in json.loads(done.stdout)["findings"]], ["--max=0/a.py"])


if __name__ == "__main__":
    unittest.main()
