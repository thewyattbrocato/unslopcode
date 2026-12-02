"""conventions.py on hostile repositories: odd names, loops, binary and unreadable files, huge counts.

Every file the script cannot read is counted by reason; none is skipped silently and none gives a traceback.

# Assisted-by: Claude Code (agent worker), approved by the project owner
"""
import os
import unittest

from convrepo import ConventionCase, copy_without_git, module

FN = "py-conv-function-case-001"
TN = "py-conv-test-names-001"


class OddNames(ConventionCase):
    NAMES = ["test_new\nline.py", "test_tab\there.py", 'test_"quote".py', "test_ünï.py", "test_ space.py"]

    def build(self):
        repo = self.repo()
        repo.commit("alder", {f"tests/test_a{i}.py": "x = 1\n" for i in range(4)})
        repo.commit("birch", {f"tests/{name}": "x = 1\n" for name in self.NAMES})
        repo.commit("alder", {f"tests/test_b{i}.py": "x = 1\n" for i in range(3)})
        repo.commit("birch", {"tests/test_c0.py": "x = 1\n", "tests/test_c1.py": "x = 1\n", "src/-dash.py": module(1, 0)})
        return repo

    def test_names_with_newlines_tabs_quotes_and_unicode_are_counted_in_the_tree_and_the_history(self):
        data = self.conv(self.build().dir)
        result = self.practice(data, TN)
        self.assertEqual(result["sites"]["total"], 14)
        # four commits, two per half: the oddly named files came in the second commit
        self.assertEqual((result["trend"]["older"]["sites"], result["trend"]["newer"]["sites"]), (9, 5))
        self.assertEqual(result["authors"]["following"], 2)

    def test_the_same_names_in_a_directory_without_git(self):
        repo = self.build()
        plain = copy_without_git(repo.dir, self.tmp() / "plain")
        self.assertEqual(self.practice(self.conv(plain), TN)["sites"]["total"], 14)

    def test_a_file_with_a_leading_dash_is_read(self):
        data = self.conv(self.build().dir)
        self.assertEqual(data["scan"]["not_read"], {})
        self.assertEqual(self.practice(data, FN)["sites"]["total"], 1)


class Unreadable(ConventionCase):
    def build(self, extra):
        repo = self.repo()
        repo.commit("alder", {"app/ok.py": module(4, 0, "ok"), **extra})
        return repo

    def reasons(self, repo, *args):
        data = self.conv(repo.dir, *args)
        return data["scan"], self.practice(data, FN)

    def test_a_binary_file_is_counted_not_read(self):
        scan, result = self.reasons(self.build({"blob.py": b"def snake_case_name():\0\0\0 binary\n"}))
        self.assertEqual(scan["not_read"], {"binary": 1})
        self.assertEqual(scan["not_read_examples"], {"binary": ["blob.py"]})
        self.assertEqual(result["sites"]["total"], 4)

    def test_a_file_over_two_mebibytes_is_counted_not_read(self):
        scan, result = self.reasons(self.build({"big.py": "# filler\n" * 300000 + module(3, 0, "big")}))
        self.assertEqual(scan["not_read"], {"over_2_mib": 1})
        self.assertEqual(result["sites"]["total"], 4)

    def test_a_tracked_file_deleted_from_the_working_tree_is_counted(self):
        repo = self.build({"gone.py": module(2, 0, "gone")})
        (repo.dir / "gone.py").unlink()
        scan, result = self.reasons(repo)
        self.assertEqual(scan["not_read"], {"missing_or_unreadable": 1})
        self.assertEqual(result["sites"]["total"], 4)

    @unittest.skipIf(hasattr(os, "geteuid") and os.geteuid() == 0, "root can read any file")
    def test_a_file_without_read_permission_is_counted(self):
        repo = self.build({"locked.py": module(2, 0, "locked")})
        locked = repo.dir / "locked.py"
        locked.chmod(0)
        self.addCleanup(locked.chmod, 0o644)
        scan, result = self.reasons(repo)
        self.assertEqual(scan["not_read"], {"missing_or_unreadable": 1})
        self.assertEqual(result["sites"]["total"], 4)

    def test_symlink_loops_are_counted_and_never_followed(self):
        repo = self.repo()
        repo.commit("alder", {"app/ok.py": module(4, 0, "ok")},
                    symlinks={"a.py": "b.py", "b.py": "a.py", "d.py": ".", "up.py": "../../etc/passwd"})
        scan, result = self.reasons(repo)
        self.assertEqual(scan["not_read"], {"symlink": 4})
        self.assertEqual(result["sites"]["total"], 4)
        plain = copy_without_git(repo.dir, self.tmp() / "plain")
        data = self.conv(plain)
        self.assertEqual(data["scan"]["not_read"], {"symlink": 4})
        self.assertEqual(self.practice(data, FN)["sites"]["total"], 4)

    def test_invalid_utf8_is_read_with_replacement_and_does_not_stop_the_run(self):
        scan, result = self.reasons(self.build({"latin.py": b"# caf\xe9 \xff\ndef snake_name():\n    pass\n"}))
        self.assertEqual(scan["not_read"], {})
        self.assertEqual(result["sites"]["total"], 5)

    def test_a_very_long_line_is_skipped_and_counted_but_the_rest_of_the_file_is_read(self):
        scan, result = self.reasons(self.build({"min.py": "x = '" + "a" * 5000 + "'\n" + module(2, 0, "min")}))
        self.assertEqual(scan["long_lines_skipped"], 1)
        self.assertEqual(result["sites"]["total"], 6)

    def test_files_marked_vendored_in_gitattributes_are_not_counted(self):
        repo = self.build({"third/v.py": module(9, 0, "v"), ".gitattributes": "third/** linguist-vendored\n"})
        scan, result = self.reasons(repo)
        self.assertEqual(result["sites"]["total"], 4)

    def test_pipes_and_unreadable_directories_without_git_never_hang_the_scan(self):
        plain = self.tmp() / "plain"
        (plain / "app").mkdir(parents=True)
        (plain / "app" / "ok.py").write_text(module(4, 0, "ok"))
        os.mkfifo(plain / "app" / "pipe.py")
        (plain / ".ssh").mkdir()
        os.mkfifo(plain / ".ssh" / "pipe.py")
        (plain / "node_modules" / "x").mkdir(parents=True)
        (plain / "node_modules" / "x" / "v.py").write_text(module(30, 0, "v"))
        (plain / ".git" / "hooks").mkdir(parents=True)
        (plain / ".git" / "hooks" / "h.py").write_text(module(30, 0, "h"))
        data = self.conv(plain)
        self.assertEqual(data["mode"], "walk")
        self.assertEqual(data["scan"]["not_read"], {"not_a_regular_file": 1})
        self.assertEqual(self.practice(data, FN)["sites"]["total"], 4)
        if not (hasattr(os, "geteuid") and os.geteuid() == 0):
            closed = plain / "closed"
            closed.mkdir()
            closed.chmod(0)
            self.addCleanup(closed.chmod, 0o755)
            self.assertEqual(self.conv(plain)["scan"]["directories_unreadable"], 1)


class Huge(ConventionCase):
    def test_a_large_file_count_is_read_only_up_to_the_cap(self):
        repo = self.repo()
        repo.commit("alder", {f"src/f{i:04d}.py": f"def item_{i}():\n    return {i}\n" for i in range(1500)})
        data = self.conv(repo.dir, "--max-files", "100")
        scan = data["scan"]
        self.assertEqual((scan["paths"], scan["files_to_read"], scan["files_read"], scan["sampled"]), (1500, 1500, 100, True))
        self.assertEqual(self.practice(data, FN)["sites"]["total"], 100)


if __name__ == "__main__":
    unittest.main()
