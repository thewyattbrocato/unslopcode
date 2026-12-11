"""Properties of the repository commands that hold for every spelling of the same input.

The expected answers are written next to the files each test builds: the count of files under a folder is
counted by hand here, not read back from inventory.
"""
import itertools
import random
import unittest

from gitrepo import RepoCase
import inventory

FILES = {"a/one.py": "x = 1\n", "a/b/two.py": "y = 2\n", "a/b/three.py": "z = 3\n", "c/four.py": "w = 4\n", "five.py": "v = 5\n"}


class ScopeSpellings(RepoCase):
    def counted(self, root, scope):
        found = inventory.collect(root, scope=scope)
        return found["languages"]["python"]["files"] if "languages" in found else found

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_every_spelling_of_one_folder_counts_the_same_files(self):
        root = self.repo(FILES)
        by_hand = {"a": 3, "a/b": 2, "c": 1, ".": 5}
        for folder, count in by_hand.items():
            stem = "" if folder == "." else folder
            spellings = {f"{stem}/", f"./{stem}", f"./{stem}/", f"{stem}//", f"{stem}/.", f"{stem}/../{stem.rpartition('/')[2]}"} if stem else {".", "./", ".//", "a/.."}
            spellings.add(folder)
            for spelling in sorted(spellings):
                self.assertIsNone(inventory.scope_problem(root, spelling), spelling)
                self.assertEqual(self.counted(root, spelling), count, f"--scope {spelling!r}")

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_scope_that_names_nothing_or_leaves_the_repository_is_refused(self):
        root = self.repo(FILES)
        rng = random.Random(7)
        names = ["nope", "a/nope", "a/b/missing.py", "../outside", "a/../../x", "/", "/etc", ".." ]
        names += ["".join(rng.choice("abc/.-_") for _ in range(rng.randint(3, 9))) + "zz" for _ in range(40)]
        for name in names:
            if name in {"a", "c"}:
                continue
            self.assertIsNotNone(inventory.scope_problem(root, name), name)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_the_files_under_the_folders_and_beside_them_add_up_to_the_whole(self):
        root = self.repo(FILES)
        whole = self.counted(root, ".")
        parts = sum(self.counted(root, folder) for folder in ("a", "c")) + self.counted(root, "five.py")
        self.assertEqual(parts, whole)
        for first, second in itertools.permutations(["a", "c", "five.py"], 2):
            self.assertLessEqual(self.counted(root, first) + self.counted(root, second), whole)


if __name__ == "__main__":
    unittest.main()
