"""The scan's one narrow exception for a private term: an `approved-line` entry lets through the exact line named by its
path and the SHA-256 of its text, and nothing else.

The owner chose to show their own name in the site's footer link. The private patterns file lists that name, so the
scan has to let that one line through and keep catching the name everywhere else. These tests plant a made-up name in
small real repositories, run the real scanner as a command, and compare what it reports with what was planted. The hash
in an entry is computed here with the standard library, not by the scanner. `OnThisRepository` does the same with the
real name (read from the site test helper, so this file does not hold it) on this repository's own files.
"""
# Assisted-by: Claude Code (agent worker), approved by the project owner
from __future__ import annotations

import hashlib
import json
import re
import unittest
from typing import List

from releasekit import PUBLIC_EMAIL, SCAN, Repo, ScratchCase
from sitekit import FOOTER_TEXT

ALLOWLIST = "release/scan-allowlist.txt"
NAME = "Casey" + " " + "Fixture"
LINE = f'<p><a href="https://example.test/" rel="noopener">Made by {NAME}</a></p>'
PAGE = f"<html>\n<body>\n{LINE}\n</body>\n</html>\n"


def entry(path: str, line: str) -> str:
    return f"approved-line {path} {hashlib.sha256(line.encode('utf-8')).hexdigest()}\n"


def hits_of(done) -> List[dict]:
    return json.loads(done.stdout)["hits"]


class Small(ScratchCase):
    made = 0

    def repo_with(self, files, allowlist, name=None) -> Repo:
        Small.made += 1
        repo = self.new_repo(name or f"repo{Small.made}")  # a new folder each time: a subtest must not add to an earlier history
        for path, text in files.items():
            repo.write(path, text)
        repo.write(ALLOWLIST, allowlist)
        repo.commit("one")
        return repo

    def scan(self, repo: Repo, *args: str):
        patterns = self.outside("patterns.txt", f"[personal] {NAME}\n")
        # --ref names the history to scan and so the allowlist inside it: the tree and every blob are read with that list
        return self.run_tool(SCAN, "--repo", str(repo.dir), "--ref", "main", "--json", "--patterns-file", str(patterns), *args)

    def found(self, files, allowlist=None, *args):
        """(path, line) of every hit, for the tree and the history, with the entry for PAGE's line unless another is given."""
        text = entry("site/index.html", LINE) if allowlist is None else allowlist
        done = self.scan(self.repo_with(files, text), *args)
        return sorted((h["where"], h["path"], h["line"]) for h in hits_of(done)), done

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_the_exact_line_at_the_named_path_passes_in_the_tree_and_in_the_history_and_is_counted(self):
        found, done = self.found({"site/index.html": PAGE})
        self.assertEqual((done.returncode, found), (0, []), done.stdout)
        notes = json.loads(done.stdout)["notes"]
        self.assertTrue(any("suppressed" in note and "allowlist" in note for note in notes), notes)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_the_name_anywhere_else_in_the_same_file_is_still_found_at_its_own_line(self):
        page = f"{PAGE}<p>{NAME}</p>\n<!-- written by {NAME} -->\n"
        found, done = self.found({"site/index.html": page})
        self.assertEqual(done.returncode, 1)
        self.assertEqual(found, [("blob", "site/index.html", 6), ("blob", "site/index.html", 7),
                                 ("worktree", "site/index.html", 6), ("worktree", "site/index.html", 7)])

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_line_that_differs_by_one_character_from_the_approved_one_is_found(self):
        changed = {
            "an extra space": LINE.replace("Made by", "Made  by"),
            "other words": LINE.replace("Made by", "Built by"),
            "a trailing space": LINE + " ",
            "a leading space": " " + LINE,
            "a second link on the line": LINE + '<a href="https://example.test/x">x</a>',
            "another address": LINE.replace("example.test/", "example.test/other"),
        }
        for label, line in changed.items():
            with self.subTest(label):
                found, done = self.found({"site/index.html": f"<html>\n{line}\n</html>\n"})
                self.assertEqual(done.returncode, 1)
                self.assertEqual(found, [("blob", "site/index.html", 2), ("worktree", "site/index.html", 2)])

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_the_same_line_in_another_file_is_found_and_so_is_the_name_in_a_path_or_a_message(self):
        repo = self.repo_with({"site/index.html": PAGE, "site/other.html": PAGE, f"notes/{NAME}.txt": "fine\n"},
                              entry("site/index.html", LINE))
        repo.write("site/third.html", PAGE)
        repo.commit(f"thanks {NAME}")
        done = self.scan(repo)
        found = hits_of(done)
        paths = {(h["where"], h["path"]) for h in found}
        self.assertEqual(done.returncode, 1)
        for place in (("worktree", "site/other.html"), ("worktree", "site/third.html"), ("blob", "site/other.html"),
                      ("blob", "site/third.html"), ("message", None)):
            self.assertIn(place, paths)
        self.assertTrue(any(h["where"] == "path" for h in found), "the name in a file name is still found")
        self.assertNotIn(("worktree", "site/index.html"), paths, "the approved file and line itself passes")
        self.assertNotIn(("blob", "site/index.html"), paths)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_with_no_ref_the_entry_covers_the_working_tree_and_not_the_history(self):
        repo = self.repo_with({"site/index.html": PAGE}, entry("site/index.html", LINE))
        patterns = self.outside("patterns.txt", f"[personal] {NAME}\n")
        done = self.run_tool(SCAN, "--repo", str(repo.dir), "--json", "--patterns-file", str(patterns))
        self.assertEqual(done.returncode, 1)
        self.assertEqual({(h["where"], h["path"]) for h in hits_of(done)}, {("blob", "site/index.html")})

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_line_with_windows_line_endings_is_the_same_line(self):
        found, done = self.found({"site/index.html": PAGE.replace("\n", "\r\n")})
        self.assertEqual((done.returncode, found), (0, []), done.stdout)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_it_lets_through_a_private_term_only_and_a_built_in_hit_on_the_same_line_is_still_found(self):
        line = LINE + " mail " + "someone" + "@" + "corp-private.com"
        found, done = self.found({"site/index.html": f"<html>\n{line}\n</html>\n"}, entry("site/index.html", line))
        self.assertEqual(done.returncode, 1)
        self.assertEqual({(h["category"], h["where"]) for h in hits_of(done)}, {("email", "blob"), ("email", "worktree")})

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_an_entry_for_a_line_that_is_not_there_changes_nothing(self):
        found, done = self.found({"site/index.html": PAGE}, entry("site/index.html", "a line that is not in the file"))
        self.assertEqual(done.returncode, 1)
        self.assertEqual(found, [("blob", "site/index.html", 3), ("worktree", "site/index.html", 3)])

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_without_the_entry_or_with_the_allowlist_off_the_line_is_found(self):
        found, done = self.found({"site/index.html": PAGE}, "")
        self.assertEqual(done.returncode, 1)
        off, off_done = self.found({"site/index.html": PAGE}, None, "--no-allowlist")
        self.assertEqual(off_done.returncode, 1)
        self.assertEqual(off, found)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_malformed_entry_is_a_usage_error_that_names_the_line_and_prints_none_of_it(self):
        good = hashlib.sha256(LINE.encode("utf-8")).hexdigest()
        cases = [
            (f"approved-line site/zzpath.html {good[:-1]}\n", ["zzpath"]),
            (f"approved-line site/zzpath.html {good.upper()}\n", ["zzpath"]),
            (f"approved-line site/zzpath.html {'g' * 64}\n", ["zzpath"]),
            (f"approved-line site/*.html {good}\n", ["zzglob"]),
            (f"approved-line {good}\n", [good]),
            (f"approved-line site/zzpath.html {good} zzextra\n", ["zzextra", "zzpath"]),
            (f"zzkind site/zzpath.html {good}\n", ["zzkind", "zzpath"]),
        ]
        for number, (text, secrets) in enumerate(cases):
            with self.subTest(text):
                repo = self.repo_with({"a.txt": "fine\n"}, "# comment\n" + text)
                done = self.scan(repo)
                self.assertEqual(done.returncode, 2, done.stdout)
                self.assertIn("line 2", done.stderr)
                for secret in secrets:
                    self.assertNotIn(secret, done.stderr + done.stdout)


class OnThisRepository(ScratchCase):
    """This repository's own files, committed once, scanned with the committed allowlist and the real name as a private term."""

    def setUp(self):
        super().setUp()
        self.name = FOOTER_TEXT.removeprefix("Made by ")
        self.repo = Repo(self.copy_of_project())
        self.repo.commit("the tree of this repository, as one commit")
        # the written name with its space, as a regular expression: a plain term would also match the repository handle,
        # which this exception is not about (the README already carries it)
        self.patterns = self.outside("patterns.txt", f"[personal] re:{re.escape(self.name)}\n")

    def scan(self, *args: str):
        # the public identity's address is let through on the command line and nowhere else
        return self.run_tool(SCAN, "--repo", str(self.repo.dir), "--patterns-file", str(self.patterns), "--json",
                             "--allow-email", PUBLIC_EMAIL, *args)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_the_committed_allowlist_makes_the_scan_with_the_real_name_clean(self):
        for args in (("--ref", "main"), ("--allowlist", str(self.repo.dir / ALLOWLIST))):
            with self.subTest(args):
                done = self.scan(*args)
                self.assertEqual((done.returncode, hits_of(done)), (0, []), done.stdout)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_without_the_entries_the_name_is_found_in_exactly_the_footer_page_the_generator_line_and_the_notice_line(self):
        path = self.repo.dir / ALLOWLIST
        kept = [line for line in path.read_text(encoding="utf-8").splitlines(True) if not line.startswith("approved-line")]
        self.assertNotEqual(len(kept), len(path.read_text(encoding="utf-8").splitlines(True)), "the allowlist has entries to remove")
        path.write_text("".join(kept), encoding="utf-8")
        done = self.scan("--no-history", "--allowlist", str(path))
        self.assertEqual(done.returncode, 1)
        self.assertEqual({h["path"] for h in hits_of(done)}, {"site/index.html", "scripts/build_site.py", "NOTICE"})

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_the_name_planted_anywhere_else_is_still_found_with_the_committed_allowlist(self):
        page = (self.repo.dir / "site" / "index.html").read_text(encoding="utf-8")
        plants = {"a new file": ("elsewhere/page.html", f"<p>{FOOTER_TEXT}</p>\n"),
                  "another line of the approved page": ("site/index.html", page + f"<p>{self.name}</p>\n")}
        for label, (where, text) in plants.items():
            with self.subTest(label):
                self.repo.write(where, text)
                try:
                    done = self.scan("--no-history")
                    self.assertEqual(done.returncode, 1)
                    self.assertEqual({h["path"] for h in hits_of(done)}, {where})
                finally:
                    if where == "site/index.html":
                        self.repo.write(where, page)
                    else:
                        (self.repo.dir / where).unlink()


if __name__ == "__main__":
    unittest.main()
