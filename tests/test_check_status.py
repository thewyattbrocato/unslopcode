"""The project-written check scripts exit 0 clean, 1 findings, 2 inconclusive, and say why in the JSON.

Each test runs the script's own command line, on all three shipped scripts, on a throwaway tree it writes. The
expected findings are counted by hand: the one planted violation of each script is on the line named in LINE, and
a file a script cannot read is listed by name. Nothing here reads the script's source.
"""
import json
import tempfile
import unittest
from pathlib import Path

from checkrun import run, script_of
from test_check_cli_contract import IDS, LINE, VIOLATING


class StatusCase(unittest.TestCase):
    def tree(self, check_id, files):
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        root = Path(scratch.name)
        for relative, text in files.items():
            path = root / relative
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text.replace("<violation>", VIOLATING[check_id]), encoding="utf-8")
        return root

    def json_run(self, check_id, root, *args):
        done = run(script_of(check_id), "--json", *args, cwd=root)
        return done, json.loads(done.stdout)


class CleanFindingsInconclusive(StatusCase):
    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_clean_tree_exits_0_in_both_modes_with_status_clean_and_no_reasons(self):
        for check_id in IDS:
            with self.subTest(check_id):
                root = self.tree(check_id, {"a.py": "x = 1\n", "pkg/b.py": "y = 2\n"})
                self.assertEqual(run(script_of(check_id), cwd=root).returncode, 0)
                done, report = self.json_run(check_id, root)
                self.assertEqual(done.returncode, 0, done.stderr)
                self.assertEqual((report["status"], report["reasons"], report["findings"], report["unchecked"]),
                                 ("clean", [], [], []))

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_one_planted_finding_exits_1_in_both_modes_with_exactly_that_finding(self):
        for check_id in IDS:
            with self.subTest(check_id):
                root = self.tree(check_id, {"pkg/a.py": "<violation>", "pkg/clean.py": "x = 1\n"})
                plain = run(script_of(check_id), cwd=root)
                self.assertEqual(plain.returncode, 1, plain.stderr)
                self.assertEqual(len(plain.stdout.splitlines()), 1)
                done, report = self.json_run(check_id, root)
                self.assertEqual(done.returncode, 1, done.stderr)
                self.assertEqual((report["status"], report["reasons"]), ("findings", []))
                self.assertEqual([(item["file"], item["line"]) for item in report["findings"]], [("pkg/a.py", LINE[check_id])])

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_file_that_cannot_be_checked_beside_clean_files_exits_2_not_0(self):
        for check_id in IDS:
            with self.subTest(check_id):
                root = self.tree(check_id, {"ok.py": "x = 1\n", "broken.py": "def (:\n"})
                plain = run(script_of(check_id), cwd=root)
                self.assertEqual(plain.returncode, 2, plain.stderr)
                self.assertEqual(plain.stdout, "")
                self.assertIn("broken.py: not checked", plain.stderr)
                done, report = self.json_run(check_id, root)
                self.assertEqual(done.returncode, 2)
                self.assertEqual((report["status"], report["findings"], report["unchecked"]), ("inconclusive", [], ["broken.py"]))
                self.assertEqual([(r["kind"], r["count"]) for r in report["reasons"]], [("unchecked", 1)])

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_file_that_cannot_be_checked_beside_a_finding_exits_2_and_still_lists_the_finding(self):
        for check_id in IDS:
            with self.subTest(check_id):
                root = self.tree(check_id, {"ok.py": "<violation>", "broken.py": "def (:\n"})
                plain = run(script_of(check_id), cwd=root)
                self.assertEqual(plain.returncode, 2, plain.stderr)
                self.assertTrue(plain.stdout.startswith(f"ok.py:{LINE[check_id]}: {check_id}: "), plain.stdout)
                done, report = self.json_run(check_id, root)
                self.assertEqual((done.returncode, report["status"]), (2, "inconclusive"))
                self.assertEqual([(item["file"], item["line"]) for item in report["findings"]], [("ok.py", LINE[check_id])])
                self.assertEqual(report["unchecked"], ["broken.py"])

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_tree_where_not_one_file_could_be_read_exits_2(self):
        for check_id in IDS:
            with self.subTest(check_id):
                root = self.tree(check_id, {"old.py": "print 'python two'\n", "older.py": "exec 'x' in y\n"})
                done, report = self.json_run(check_id, root)
                self.assertEqual((done.returncode, report["status"], report["unchecked"]), (2, "inconclusive", ["old.py", "older.py"]))
                self.assertEqual(run(script_of(check_id), cwd=root).returncode, 2)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_path_that_does_not_exist_exits_2(self):
        for check_id in IDS:
            with self.subTest(check_id):
                root = self.tree(check_id, {"a.py": "x = 1\n"})
                self.assertEqual(run(script_of(check_id), "no-such-dir", cwd=root).returncode, 2)
                self.assertEqual(run(script_of(check_id), "--json", "no-such-dir", cwd=root).returncode, 2)


if __name__ == "__main__":
    unittest.main()
