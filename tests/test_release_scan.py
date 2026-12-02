"""scripts/release_scan.py finds what it is for, and never prints what it found.

The scratch repository holds one planted hit of each kind, in a real commit: in a file at the tip, in a file an
older commit added and a later commit removed, in a commit message, in an author name, in a committer name, in a
tag annotation, in a tag name, in a binary file, in a renamed path, in a branch name, and the generic path, id and
email patterns. Every expectation is worked out with plain git or plain grep, not with the scanner's own code, and
every run's output is searched for the planted terms: the report must name a category and a short hash, never the term.
Planted paths and ids are built from fragments, so this file does not itself contain what the scanner looks for.
"""
import json
import os
import re
import stat
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from typing import Dict, List, Set, Tuple

from releasekit import SCAN, Repo, ScratchCase, clean_env, path_id, short_id

# Assisted-by: Claude Code (agent worker), approved by the project owner

EMPLOYER = "Plarbnox"
BOOK = "The Gleaming Flumph Handbook"
PERSON = "Veronika Quillfeather"
COMMITTER = "Gorbo Thunderwhistle"
TAGGER = "Hortense Bumblewick"
PRIVATE_EMAIL = "vq.private" + "@" + "plarbnox-mail.test"
REGEX_HIT = "ACME" + "-" + "1234"
HOME = "/" + "Users" + "/" + "mallory-test" + "/code"
LINUX_HOME = "/" + "home" + "/" + "mallory-test" + "/code"
TEMP = "/" + "tmp" + "/" + "scratch-xyz"
# Made-up naming schemes: the scanner has no built-in pattern for them, so they only exist in a user-supplied list.
POOL = "/x/.zzqpool/slot-abc123/3/repo"
TASK_ID = "zzq-zebra-pr77"
BRANCH = "qzx/plant-branch"
STRAY_EMAIL = "mallory" + "@" + "corp-private.com"
SLUG = PERSON.lower().replace(" ", "-")

REGEX_ID = short_id("re:" + r"ACME-\d{4}")
NAMING = r"""# internal naming schemes, made up for this test
[worktree-pool] re:\.zzqpool\b
[task-id] re:(?<![A-Za-z0-9_])zzq-[a-z][a-z0-9]*(?:-[a-z0-9]+)*-(?:pr)?[0-9]+(?![A-Za-z0-9_])
[branch-name] re:(?<![A-Za-z0-9_])qzx/[A-Za-z0-9._/-]+
"""
PATTERNS = NAMING + f"""# private terms, one per line
[employer] {EMPLOYER}
[book] {BOOK}
[person] {PERSON}
[person] {COMMITTER}
[person] {TAGGER}
[email] {PRIVATE_EMAIL}
[employer] re:ACME-\\d{{4}}
"""
TERMS = {EMPLOYER: "employer", BOOK: "book", PERSON: "person", COMMITTER: "person", TAGGER: "person",
         PRIVATE_EMAIL: "email"}
EVERYTHING_PLANTED = [EMPLOYER, BOOK, PERSON, COMMITTER, TAGGER, PRIVATE_EMAIL, REGEX_HIT, HOME, LINUX_HOME, TEMP, POOL,
                      TASK_ID, BRANCH, STRAY_EMAIL, SLUG, "mallory", "plarbnox", "quillfeather", "thunderwhistle",
                      "bumblewick", "flumph", "zebra"]


def term_regex(term: str) -> "re.Pattern":
    """What the scanner promises to find for a literal term: its words, with no or any number of spaces, tabs, dots, dashes
    or underscores between, all on one line."""
    return re.compile(r"(?:[^\S\r\n]|[_.\-])*".join(re.escape(word) for word in term.split()), re.IGNORECASE)


def build(repo: Repo) -> Dict[str, str]:
    """Plant every hit in a real commit; returns the commit ids by name."""
    c: Dict[str, str] = {}
    repo.write("README.md", "A clean readme.\n")
    repo.write("notes/ok.txt", "nothing to see\n")
    c["root"] = repo.commit("first commit")
    repo.write("doc/legacy.txt", f"one\ntwo\nWorked at {EMPLOYER} Industries for years\n")
    c["old_add"] = repo.commit("add legacy notes")
    repo.remove("doc/legacy.txt")
    c["old_remove"] = repo.commit("remove legacy notes")
    repo.write("notes/ok.txt", "nothing to see, again\n")
    c["message"] = repo.commit(f"add outline\n\nbased on {BOOK}, chapter two\n")
    repo.write("notes/ok.txt", "third\n")
    c["author"] = repo.commit("tweak", author=(PERSON, "clean@example.test"))
    repo.write("notes/ok.txt", "fourth\n")
    c["committer"] = repo.commit("tweak again", committer=(COMMITTER, "clean@example.test"))
    repo.write("assets/blob.bin", b"\x00\x01\x02\x03" + EMPLOYER.lower().encode() + b"\x00\xff\xfe\xfd")
    c["binary"] = repo.commit("add an asset")
    repo.write("clean-dir/alpha.txt", "alpha content\n")
    c["rename_a"] = repo.commit("add alpha")
    repo.git("mv", "clean-dir", EMPLOYER.lower() + "-archive")
    c["rename_b"] = repo.commit("move alpha")
    repo.write("build/paths.txt", "\n".join([
        f"home {HOME}", f"linux {LINUX_HOME}", f"temp {TEMP}", f"pool {POOL}", f"task {TASK_ID}", f"branch {BRANCH}",
        f"email {STRAY_EMAIL}", f"custom {REGEX_HIT}", "fine someone@example.test", "generic /" + "home" + "/user/project",
        "version pkg@1.2.3 actions/checkout@v4", ""]))
    c["builtin"] = repo.commit("add build notes")
    repo.git("branch", "side", c["root"])
    repo.git("checkout", "-q", "side")
    repo.write("side/blob.txt", f"side file about {EMPLOYER}\n")
    c["side"] = repo.commit("work on the side branch")
    repo.git("checkout", "-q", "main")
    repo.git("merge", "-q", "--no-ff", "-m", "merge side", "side")
    c["merge"] = repo.head()
    repo.git("branch", "side2", c["root"])
    repo.git("checkout", "-q", "side2")
    repo.write("side2/ok.txt", "clean side file\n")
    c["side2"] = repo.commit("a second side branch")
    repo.git("checkout", "-q", "main")
    repo.git("merge", "-q", "--no-ff", "--no-commit", "side2")
    repo.write("merge-only.txt", f"added while merging, by {PERSON}\n")
    c["evil_merge"] = repo.commit("merge side2")
    repo.write("docs/current.md", f"line one\nsigned {PERSON}\nwrite to {PRIVATE_EMAIL}\n")
    c["tip"] = repo.commit("add current notes")
    repo.git("tag", "-a", "v0.1", "-m", f"notes about {EMPLOYER}", c["root"])
    repo.git("tag", f"thanks-{SLUG}", c["root"])
    repo.git("tag", "-a", "v0.2", "-m", "plain annotation", c["root"],
             env=clean_env(GIT_COMMITTER_NAME=TAGGER, GIT_COMMITTER_EMAIL="tagger@example.test"))
    repo.git("branch", BRANCH, c["root"])
    return c


def pairs(hits: List[dict], term_id: str, where: str) -> Set[Tuple[str, str]]:
    """The history hits of one term in one place, as (commit, path id); the tree scan's hits are left out."""
    return {(h["commit"], h["path_id"]) for h in hits if h["id"] == term_id and h["where"] == where and h["commit"] != "worktree"}


class Oracle:
    """Plain git and plain grep: what the scanner should find, worked out without its code."""

    def __init__(self, repo: Repo):
        self.repo = repo
        self.commits = repo.git("rev-list", "--reverse", "--topo-order", "--all").split()

    def introductions(self, term: str, in_paths: bool) -> Set[Tuple[str, str]]:
        """{(first commit that holds it, path id)} for a term in a blob (git grep) or in a path name (git ls-tree)."""
        rx = term_regex(term)
        first: Dict[Tuple[str, str], str] = {}
        for commit in self.commits:
            if in_paths:
                paths = [p for p in self.repo.git("ls-tree", "-r", "--name-only", commit).splitlines() if rx.search(p)]
            else:
                done = subprocess.run(["git", "-C", str(self.repo.dir), "grep", "-a", "-i", "-E", "-l", ere(term), commit],
                                      capture_output=True, text=True, env=clean_env())
                paths = [line.split(":", 1)[1] for line in done.stdout.splitlines()]
            for path in paths:
                blob = self.repo.git("rev-parse", f"{commit}:{path}").strip()
                first.setdefault((path, blob), commit)
        return {(commit[:12], path_id(path)) for (path, _), commit in first.items()}

    def commits_with(self, option: str, term: str) -> Set[str]:
        out = self.repo.git("log", "--all", "-i", "-E", option + "=" + ere(term), "--format=%H")
        return {line[:12] for line in out.split()}

    def tree_files(self, term: str) -> Set[str]:
        """Working-tree files holding the term, by plain grep over the folder."""
        done = subprocess.run(["grep", "-r", "-a", "-i", "-E", "-l", "--exclude-dir=.git", ere(term), "."],
                              capture_output=True, text=True, cwd=self.repo.dir)
        return {line[2:] for line in done.stdout.splitlines()}


def ere(term: str) -> str:
    """A term as a POSIX extended regular expression with the same separators the scanner promises."""
    return "[[:space:]_.-]*".join("".join(ch if ch.isalnum() else "[" + ch + "]" for ch in word) for word in term.split())


class PlantedHits(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.scratch = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls.scratch.cleanup)
        cls.repo = Repo(Path(cls.scratch.name) / "repo")
        cls.c = build(cls.repo)
        cls.patterns = Path(cls.scratch.name) / "outside" / "patterns.txt"
        cls.patterns.parent.mkdir()
        cls.patterns.write_text(PATTERNS, encoding="utf-8")
        cls.oracle = Oracle(cls.repo)
        cls.before = cls.repo.snapshot()
        cls.done = cls.scan("--json")
        cls.report = json.loads(cls.done.stdout)
        cls.text = cls.scan()
        cls.after = cls.repo.snapshot()

    @classmethod
    def scan(cls, *args: str, patterns=True):
        argv = ["--repo", str(cls.repo.dir)] + (["--patterns-file", str(cls.patterns)] if patterns else [])
        done = subprocess.run([sys.executable, "-B", str(SCAN), *argv, *args], capture_output=True, text=True, env=clean_env())
        return done

    def hits(self, where: str, category: str = None) -> List[dict]:
        return [h for h in self.report["hits"] if h["where"] == where and (category is None or h["category"] == category)]

    def term_id(self, term: str) -> str:
        return short_id(" ".join(term.split()))

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    # a hit in a file at the tip, found by the tree scan, against plain grep over the folder
    def test_a_file_in_the_working_tree_is_found(self):
        for term in (PERSON, EMPLOYER):
            with self.subTest(term):
                expected = self.oracle.tree_files(term)
                found = {h["path"] for h in self.hits("worktree") if h["id"] == self.term_id(term)}
                self.assertTrue(expected, "the plant must exist")
                self.assertEqual(found, expected)
        self.assertEqual({h["commit"] for h in self.hits("worktree")}, {"worktree"})

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    # a hit in a file an older commit added and a later commit removed: only the history can find it
    def test_a_file_that_a_later_commit_removed_is_found_in_the_history(self):
        expected = self.oracle.introductions(EMPLOYER, in_paths=False)
        self.assertIn((self.c["old_add"][:12], path_id("doc/legacy.txt")), expected)
        self.assertFalse((self.repo.dir / "doc" / "legacy.txt").exists())
        self.assertEqual(pairs(self.report["hits"], self.term_id(EMPLOYER), "blob"), expected)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_hit_has_a_line_number_for_text_and_a_byte_offset_for_a_binary_file(self):
        legacy = [h for h in self.hits("blob") if h["path"] == "doc/legacy.txt"]
        self.assertEqual([h["line"] for h in legacy], [3])
        binary = [h for h in self.hits("blob") if h["path"] == "assets/blob.bin"]
        self.assertEqual([(h["line"], h["offset"]) for h in binary], [(None, 4)])

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_binary_file_is_read_by_bytes(self):
        expected = self.oracle.introductions(EMPLOYER, in_paths=False)
        self.assertIn((self.c["binary"][:12], path_id("assets/blob.bin")), expected)
        self.assertIn((self.c["binary"][:12], path_id("assets/blob.bin")), pairs(self.report["hits"], self.term_id(EMPLOYER), "blob"))

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_hit_in_a_commit_message_is_found(self):
        expected = self.oracle.commits_with("--grep", BOOK)
        self.assertEqual(expected, {self.c["message"][:12]})
        found = {h["commit"] for h in self.hits("message") if h["id"] == self.term_id(BOOK)}
        self.assertEqual(found, expected)
        self.assertEqual([h["line"] for h in self.hits("message") if h["id"] == self.term_id(BOOK)], [3])

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_hit_in_an_author_name_is_found(self):
        expected = self.oracle.commits_with("--author", PERSON)
        self.assertEqual(expected, {self.c["author"][:12]})
        self.assertEqual({h["commit"] for h in self.hits("author")}, expected)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_hit_in_a_committer_name_is_found(self):
        expected = self.oracle.commits_with("--committer", COMMITTER)
        self.assertEqual(expected, {self.c["committer"][:12]})
        self.assertEqual({h["commit"] for h in self.hits("committer")}, expected)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_hit_in_a_tag_annotation_and_in_a_tagger_name_is_found(self):
        by_tag = {name: self.repo.git("cat-file", "-p", name) for name in ("refs/tags/v0.1", "refs/tags/v0.2")}
        self.assertRegex(by_tag["refs/tags/v0.1"], "(?i)" + EMPLOYER)
        self.assertRegex(by_tag["refs/tags/v0.2"], "(?i)" + TAGGER)
        found = {(h["ref"], h["id"]) for h in self.hits("tag")}
        self.assertIn(("refs/tags/v0.1", self.term_id(EMPLOYER)), found)
        self.assertIn(("refs/tags/v0.2", self.term_id(TAGGER)), found)
        self.assertNotIn("refs/tags/v0.2", {ref for ref, term in found if term == self.term_id(EMPLOYER)})

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_hit_in_a_tag_name_and_in_a_branch_name_is_found(self):
        names = self.repo.git("for-each-ref", "--format=%(refname)").split()
        tag = [n for n in names if SLUG in n]
        branch = [n for n in names if n.startswith("refs/heads/qzx/")]
        self.assertEqual((len(tag), len(branch)), (1, 1))
        refs = {(h["ref_id"], h["category"]) for h in self.hits("ref-name")}
        self.assertIn((path_id(tag[0]), "person"), refs)
        self.assertIn((path_id(branch[0]), "branch-name"), refs)
        self.assertEqual({h["ref"] for h in self.hits("ref-name")}, {None})

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_hit_in_a_renamed_path_is_found(self):
        expected = self.oracle.introductions(EMPLOYER, in_paths=True)
        self.assertEqual(expected, {(self.c["rename_b"][:12], path_id(EMPLOYER.lower() + "-archive/alpha.txt"))})
        self.assertEqual(pairs(self.report["hits"], self.term_id(EMPLOYER), "path"), expected)
        self.assertEqual({h["path"] for h in self.hits("path")}, {None})

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_blob_that_came_in_through_a_merge_is_reported_once_at_the_commit_that_made_it(self):
        expected = self.oracle.introductions(EMPLOYER, in_paths=False)
        self.assertIn((self.c["side"][:12], path_id("side/blob.txt")), expected)
        self.assertNotIn(self.c["merge"][:12], {commit for commit, _ in expected})
        found = pairs(self.report["hits"], self.term_id(EMPLOYER), "blob")
        self.assertEqual(found, expected)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_blob_that_only_a_merge_commit_made_is_found(self):
        expected = self.oracle.introductions(PERSON, in_paths=False)
        self.assertIn((self.c["evil_merge"][:12], path_id("merge-only.txt")), expected)
        self.assertEqual(pairs(self.report["hits"], self.term_id(PERSON), "blob"), expected)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_the_regex_line_and_the_private_email_are_found_with_their_categories(self):
        regex = [h for h in self.hits("blob") if h["id"] == REGEX_ID]
        self.assertEqual({(h["path"], h["line"], h["category"]) for h in regex}, {("build/paths.txt", 8, "employer")})
        category_of = {h["id"]: h["category"] for h in self.report["hits"]}
        for term, category in TERMS.items():
            term_hits = [h for h in self.report["hits"] if h["id"] == self.term_id(term)]
            with self.subTest(term):
                self.assertTrue(term_hits)
                self.assertEqual({h["category"] for h in term_hits} - {category}, set())
        self.assertEqual(category_of[self.term_id(BOOK)], "book")

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_the_generic_patterns_find_their_plants_and_leave_the_clean_lines_alone(self):
        generic = [h for h in self.hits("blob") if h["path"] == "build/paths.txt"]
        by_line = {h["line"]: h["category"] for h in generic if h["category"] != "employer"}
        self.assertEqual(by_line, {1: "home-path", 2: "home-path", 3: "temp-path", 4: "worktree-pool", 5: "task-id",
                                   6: "branch-name", 7: "email"})
        # lines 9 to 11: a reserved-domain address, a placeholder home folder, and package pins are not private
        self.assertEqual({h["line"] for h in generic} & {9, 10, 11}, set())
        # the pool path also holds a folder under a home path that is not one; line 4 is one finding of its own kind
        self.assertEqual([h["category"] for h in generic if h["line"] == 4], ["worktree-pool"])

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_the_two_scopes_can_be_scanned_apart(self):
        history = json.loads(self.scan("--json", "--no-tree").stdout)
        self.assertEqual([h for h in history["hits"] if h["where"] == "worktree"], [])
        self.assertTrue([h for h in history["hits"] if h["where"] == "blob"])
        tree = json.loads(self.scan("--json", "--no-history").stdout)
        self.assertEqual({h["where"] for h in tree["hits"]}, {"worktree", "path"})
        self.assertEqual({h["commit"] for h in tree["hits"]}, {"worktree"})
        self.assertNotIn(self.c["old_add"][:12], json.dumps(tree))
        # the file the later commit removed is not in the tree, so only the history scan has it
        self.assertNotIn("doc/legacy.txt", {h["path"] for h in tree["hits"] if h["id"] == self.term_id(EMPLOYER)})
        self.assertIn("doc/legacy.txt", {h["path"] for h in history["hits"] if h["id"] == self.term_id(EMPLOYER)})

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_scan_of_one_branch_sees_only_its_history(self):
        done = self.scan("--json", "--no-tree", "--ref", "side")
        found = json.loads(done.stdout)
        commits = {h["commit"] for h in found["hits"] if h["commit"]}
        self.assertEqual(commits, {self.c["side"][:12]})
        self.assertEqual(done.returncode, 1)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_the_exit_status_is_one_for_a_hit_and_the_report_says_how_many(self):
        self.assertEqual(self.done.returncode, 1)
        self.assertEqual(self.report["clean"], False)
        self.assertEqual(self.text.returncode, 1)
        self.assertIn(f"{len(self.report['hits'])} hit", self.text.stdout)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_the_text_report_names_a_category_and_an_id_for_every_hit(self):
        lines = [line for line in self.text.stdout.splitlines() if line.startswith("hit ")]
        self.assertEqual(len(lines), len(self.report["hits"]))
        for line in lines:
            self.assertRegex(line, r"^hit category=[a-z-]+ id=[0-9a-f]{8} where=[a-z-]+ ")

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_no_report_ever_prints_a_planted_term(self):
        outputs = [self.done.stdout, self.done.stderr, self.text.stdout, self.text.stderr]
        for args in (("--json",), ("--json", "--no-tree"), ("--list-patterns",), ("--limit", "3")):
            done = self.scan(*args)
            outputs += [done.stdout, done.stderr]
        blob = "\n".join(outputs).lower()
        for planted in EVERYTHING_PLANTED:
            with self.subTest(planted):
                self.assertNotIn(planted.lower(), blob)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_term_id_is_the_short_hash_of_the_lower_case_term(self):
        ids = {h["id"] for h in self.report["hits"]}
        for term in (EMPLOYER, BOOK, PERSON, COMMITTER, TAGGER):
            self.assertIn(self.term_id(term), ids)
        listing = self.scan("--list-patterns").stdout
        for term in TERMS:
            self.assertIn(f"id={self.term_id(term)}", listing)
        self.assertIn("id=" + REGEX_ID, listing)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_the_scan_changed_nothing_in_the_repository(self):
        self.assertEqual(self.before, self.after)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_clean_history_exits_zero(self):
        done = self.scan("--ref", self.c["root"], "--no-tree")
        self.assertEqual((done.returncode, done.stderr), (0, ""))
        self.assertIn("0 hits", done.stdout)
        self.assertIn("1 commits", done.stdout)


class Safety(ScratchCase):
    def planted_repo(self):
        repo = self.new_repo()
        repo.write("a.txt", f"has {EMPLOYER}\n")
        repo.commit("one")
        patterns = self.outside("patterns.txt", f"{EMPLOYER}\n")
        return repo, patterns

    def scan(self, repo, patterns, *args):
        return self.run_tool(SCAN, "--repo", str(repo.dir), "--patterns-file", str(patterns), *args)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_nothing_the_repository_configures_is_run(self):
        repo, patterns = self.planted_repo()
        marker = self.tmp / "ran"
        hook = self.tmp / "hook.sh"
        hook.write_text(f"#!/bin/sh\ntouch '{marker}'\n", encoding="utf-8")
        hook.chmod(hook.stat().st_mode | stat.S_IXUSR)
        repo.git("config", "core.fsmonitor", str(hook))
        repo.git("config", "core.fsmonitorHookVersion", "2")
        repo.git("config", "diff.external", str(hook))
        repo.git("config", "core.pager", str(hook))
        repo.write(".gitattributes", "* diff=evil filter=evil\n")
        repo.git("config", "diff.evil.textconv", str(hook))
        repo.git("config", "filter.evil.smudge", str(hook))
        repo.write("untracked.txt", f"{EMPLOYER}\n")
        before = repo.snapshot()
        done = self.scan(repo, patterns)
        self.assertEqual(done.returncode, 1, done.stderr)
        self.assertFalse(marker.exists(), "the scan ran a program the repository configured")
        self.assertEqual(repo.snapshot(), before)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_hit_in_the_very_first_commit_is_found(self):
        repo = self.new_repo()
        repo.write("first.txt", f"{EMPLOYER}\n")
        first = repo.commit("one")
        repo.git("rm", "-q", "first.txt")
        repo.commit("two")
        patterns = self.outside("patterns.txt", f"{EMPLOYER}\n")
        done = self.scan(repo, patterns, "--json", "--no-tree")
        self.assertEqual({(h["commit"], h["path"]) for h in json.loads(done.stdout)["hits"]}, {(first[:12], "first.txt")})

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_an_untracked_file_is_scanned_and_an_ignored_one_is_not(self):
        repo, patterns = self.planted_repo()
        repo.write(".gitignore", "ignored/\n")
        repo.commit("ignore")
        repo.write("ignored/x.txt", f"{EMPLOYER}\n")
        repo.write("new/y.txt", f"{EMPLOYER}\n")
        done = self.scan(repo, patterns, "--json", "--no-history")
        paths = {h["path"] for h in json.loads(done.stdout)["hits"]}
        self.assertEqual(paths, {"a.txt", "new/y.txt"})

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_symlink_is_read_as_a_link_and_not_followed(self):
        repo, patterns = self.planted_repo()
        outside = self.outside("secret.txt", f"{EMPLOYER}\n")
        os.symlink("../outside/" + outside.name, repo.dir / "link.txt")
        done = self.scan(repo, patterns, "--json", "--no-history")
        self.assertEqual({h["path"] for h in json.loads(done.stdout)["hits"]}, {"a.txt"})

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_patterns_file_inside_the_repository_is_refused(self):
        repo, _ = self.planted_repo()
        inside = repo.dir / "patterns.txt"
        inside.write_text(f"{EMPLOYER}\n", encoding="utf-8")
        done = self.scan(repo, inside)
        self.assertEqual(done.returncode, 2)
        self.assertIn("inside the repository", done.stderr)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_missing_or_empty_patterns_file_and_a_bad_regex_are_refused_with_a_line_number(self):
        repo, patterns = self.planted_repo()
        done = self.scan(repo, self.tmp / "absent.txt")
        self.assertEqual(done.returncode, 2)
        empty = self.outside("empty.txt", "# only a comment\n\n")
        done = self.scan(repo, empty)
        self.assertEqual(done.returncode, 2)
        self.assertIn("no terms", done.stderr)
        bad = self.outside("bad.txt", "fine term\nre:(unclosed\n")
        done = self.scan(repo, bad)
        self.assertEqual(done.returncode, 2)
        self.assertIn("line 2", done.stderr)
        self.assertNotIn("unclosed", done.stderr)
        everywhere = self.outside("everywhere.txt", "re:x*\n")
        done = self.scan(repo, everywhere)
        self.assertEqual(done.returncode, 2)
        self.assertIn("line 1", done.stderr)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_no_patterns_file_scans_the_generic_patterns_and_says_the_terms_were_not_checked(self):
        repo, _ = self.planted_repo()
        repo.write("p.txt", "see " + HOME + "\n")
        repo.commit("two")
        done = self.run_tool(SCAN, "--repo", str(repo.dir), "--json")
        report = json.loads(done.stdout)
        self.assertEqual({h["category"] for h in report["hits"]}, {"home-path"})
        self.assertTrue(any("no patterns file" in note for note in report["notes"]), report["notes"])

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_bad_ref_or_a_missing_repository_is_a_usage_error_not_a_pass(self):
        repo, patterns = self.planted_repo()
        done = self.scan(repo, patterns, "--ref", "no-such-ref")
        self.assertEqual(done.returncode, 2)
        done = self.scan(repo, patterns, "--ref", "--upload-pack=x")
        self.assertEqual(done.returncode, 2)
        done = self.run_tool(SCAN, "--repo", str(self.tmp / "nowhere"), "--patterns-file", str(patterns))
        self.assertEqual(done.returncode, 2)
        done = self.run_tool(SCAN, "--nonsense")
        self.assertEqual(done.returncode, 2)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_huge_blob_is_bounded_and_reported_as_not_fully_scanned(self):
        repo, patterns = self.planted_repo()
        repo.write("big.txt", "x" * 4000 + f"\n{EMPLOYER} at the very end\n")
        repo.commit("big")
        done = self.scan(repo, patterns, "--json", "--no-tree", "--max-blob-bytes", "1000")
        report = json.loads(done.stdout)
        kinds = {(h["where"], h["category"]) for h in report["hits"] if h["path"] == "big.txt"}
        self.assertEqual(kinds, {("blob", "unscanned")})
        done = self.scan(repo, patterns, "--json", "--no-tree", "--max-blob-bytes", "100000")
        found = {(h["path"], h["line"]) for h in json.loads(done.stdout)["hits"]}
        self.assertIn(("big.txt", 2), found)
        self.assertEqual({h["category"] for h in json.loads(done.stdout)["hits"]}, {"private-term"})

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_large_file_is_read_up_to_the_bound_only(self):
        repo, patterns = self.planted_repo()
        repo.write("big.txt", f"{EMPLOYER} first\n" + "x" * 5000)
        repo.commit("big")
        done = self.scan(repo, patterns, "--json", "--no-history", "--max-blob-bytes", "1000")
        found = {(h["path"], h["category"]) for h in json.loads(done.stdout)["hits"]}
        self.assertEqual(found, {("a.txt", "private-term"), ("big.txt", "private-term"), ("big.txt", "unscanned")})

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_working_tree_file_exactly_at_the_size_bound_is_scanned_and_one_byte_over_is_not(self):
        repo, patterns = self.planted_repo()
        head = f"{EMPLOYER} first\n"
        for name, size in (("exact.txt", 1000), ("over.txt", 1001)):
            repo.write(name, head + "x" * (size - len(head.encode())))
            self.assertEqual((repo.dir / name).stat().st_size, size)
        repo.commit("sizes")
        done = self.scan(repo, patterns, "--json", "--no-history", "--max-blob-bytes", "1000")
        found = {(h["path"], h["category"]) for h in json.loads(done.stdout)["hits"]}
        self.assertEqual(found, {("a.txt", "private-term"), ("exact.txt", "private-term"),
                                 ("over.txt", "private-term"), ("over.txt", "unscanned")})

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_an_address_is_on_a_reserved_domain_only_when_the_whole_domain_is_reserved(self):
        repo = self.new_repo()
        at = "@"  # the addresses are built from parts, so this file holds no address shape of its own
        reserved = [f"a{at}{domain}" for domain in ("example.com", "example.org", "example.net", "mail.example.com", "x.test",
                                                  "example", "x.invalid", "localhost", "dev.localhost")]
        lookalike = [f"a{at}{domain}" for domain in ("example.com.attacker.net", "test.attacker.net", "localhost.attacker.net",
                                                    "example.org.evil.io", "invalid.attacker.net", "example.comx.net")]
        lines = [f"mail {address}" for address in reserved + lookalike]
        repo.write("mails.txt", "\n".join(lines) + "\n")
        repo.commit("mails")
        done = self.run_tool(SCAN, "--repo", str(repo.dir), "--json", "--no-history")
        hit_lines = sorted(h["line"] for h in json.loads(done.stdout)["hits"] if h["category"] == "email")
        first = len(reserved) + 1
        self.assertEqual(hit_lines, list(range(first, first + len(lookalike))))

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_git_lfs_pointer_is_noted_not_treated_as_content(self):
        repo = self.new_repo()
        pointer = "version https://git-lfs.github.com/spec/v1\noid sha256:" + "ab" * 32 + "\nsize 12345\n"
        repo.write("assets/model.bin", pointer)
        repo.commit("pointer")
        patterns = self.outside("patterns.txt", f"{EMPLOYER}\n")
        done = self.scan(repo, patterns, "--json")
        report = json.loads(done.stdout)
        self.assertEqual((done.returncode, report["hits"]), (0, []))
        self.assertTrue(any("lfs" in note.lower() for note in report["notes"]), report["notes"])

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_hit_inside_a_path_hides_the_path_but_a_clean_path_is_shown(self):
        repo = self.new_repo()
        repo.write(f"{EMPLOYER.lower()}/inner.txt", f"{EMPLOYER}\n")
        repo.write("clean/inner.txt", f"{EMPLOYER}\n")
        repo.commit("two")
        patterns = self.outside("patterns.txt", f"{EMPLOYER}\n")
        done = self.scan(repo, patterns)
        self.assertNotIn(EMPLOYER.lower(), done.stdout.lower())
        self.assertIn("clean/inner.txt", done.stdout)
        self.assertIn("path=(hidden)#" + path_id(f"{EMPLOYER.lower()}/inner.txt"), done.stdout)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_an_address_on_a_reserved_domain_is_fine_and_allow_email_clears_a_project_address(self):
        repo = self.new_repo()
        project = "hello" + "@" + "project-site.org"
        repo.write("a.txt", f"mail {project} and nobody@example.test\n")
        repo.commit("one", author=("Project", project), committer=("Project", project))
        done = self.run_tool(SCAN, "--repo", str(repo.dir), "--json")
        found = json.loads(done.stdout)
        self.assertEqual({(h["category"], h["where"]) for h in found["hits"]},
                         {("email", "blob"), ("email", "worktree"), ("email", "author"), ("email", "committer")})
        done = self.run_tool(SCAN, "--repo", str(repo.dir), "--json", "--allow-email", project)
        self.assertEqual((done.returncode, json.loads(done.stdout)["hits"]), (0, []))
        done = self.run_tool(SCAN, "--repo", str(repo.dir), "--json", "--allow-email", "@project-site.org")
        self.assertEqual(done.returncode, 0)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_allow_email_never_lets_a_private_term_through(self):
        repo = self.new_repo()
        repo.write("a.txt", f"write to {PRIVATE_EMAIL}\n")
        repo.commit("one")
        patterns = self.outside("patterns.txt", f"[email] {PRIVATE_EMAIL}\n")
        for allowed in (PRIVATE_EMAIL, "@" + PRIVATE_EMAIL.split("@")[1]):
            with self.subTest(allowed):
                done = self.scan(repo, patterns, "--json", "--no-history", "--allow-email", allowed)
                self.assertEqual({(h["category"], h["id"]) for h in json.loads(done.stdout)["hits"]},
                                 {("email", short_id(PRIVATE_EMAIL))})

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_text_in_a_binary_file_is_found_in_utf_16_too(self):
        repo = self.new_repo()
        repo.write("data.bin", b"\x00\x00" + EMPLOYER.encode("utf-16-le") + b"\x00\x00")
        repo.commit("wide")
        patterns = self.outside("patterns.txt", f"{EMPLOYER}\n")
        done = self.scan(repo, patterns, "--json", "--no-tree")
        self.assertEqual({(h["where"], h["path"]) for h in json.loads(done.stdout)["hits"]}, {("blob", "data.bin")})

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    # the documented rule for a literal term of several words: its words with no, or any number of, spaces, dots, dashes
    # or underscores between them; the plain spellings below are the oracle, not the scanner's own expression
    def test_a_term_of_several_words_is_found_whether_or_not_separators_sit_between_the_words(self):
        repo = self.new_repo()
        found_spellings = {"spaced": "Gleaming Flumph", "dashed": "gleaming-flumph", "snake": "GLEAMING_FLUMPH",
                           "dotted": "gleaming.flumph", "joined": "GleamingFlumph", "lower": "gleamingflumph",
                           "in-a-url": "see https://host.test/gleamingflumph/path"}
        near_misses = {"apart": "Gleaming and Flumph", "cut": "Gleaming Flump", "reversed": "Flumph Gleaming"}
        for name, text in {**found_spellings, **near_misses}.items():
            repo.write(f"files/{name}.txt", text + "\n")
        repo.commit("spellings")
        patterns = self.outside("patterns.txt", "[company] Gleaming Flumph\n")
        done = self.scan(repo, patterns, "--json", "--no-history")
        paths = {h["path"] for h in json.loads(done.stdout)["hits"]}
        self.assertEqual(paths, {f"files/{name}.txt" for name in found_spellings})

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    # the words of a term must sit on one line: a title wrapped over two lines is not the title, and the line a hit is
    # reported on is the one that holds the whole term
    def test_a_term_of_several_words_is_not_joined_across_a_line_break(self):
        repo = self.new_repo()
        wrapped = {"lf": "Gleaming\nFlumph\n", "crlf": "Gleaming\r\nFlumph\r\n", "cr": "Gleaming\rFlumph\r",
                   "blank-line-between": "Gleaming\n\nFlumph\n", "ends-and-starts": "a line that ends with Gleaming\nFlumph starts the next\n",
                   "indented": "  Gleaming\n  Flumph\n"}
        for name, text in wrapped.items():
            repo.write(f"wrapped/{name}.txt", text)
        repo.write("same/spaced.txt", "first\nsecond\nsee Gleaming Flumph here\n")
        repo.write("same/dashed.txt", "x\ngleaming-flumph\n")
        repo.write("same/underscored.txt", "GLEAMING_FLUMPH\n")
        repo.write("same/dotted.txt", "a gleaming.flumph b\n")
        repo.write("same/tabbed.txt", "Gleaming\tFlumph\n")
        repo.write("same/many-spaces.txt", "Gleaming     Flumph\n")
        repo.write("same/mixed.txt", "gleaming _-. flumph\n")
        repo.write("same/after-a-wrap.txt", "Gleaming\nFlumph\nand then Gleaming Flumph on line three\n")
        repo.commit("one")
        patterns = self.outside("patterns.txt", "[company] Gleaming Flumph\n")
        done = self.scan(repo, patterns, "--json", "--no-history")
        found = {(h["path"], h["line"]) for h in json.loads(done.stdout)["hits"]}
        self.assertEqual(found, {("same/spaced.txt", 3), ("same/dashed.txt", 2), ("same/underscored.txt", 1),
                                 ("same/dotted.txt", 1), ("same/tabbed.txt", 1), ("same/many-spaces.txt", 1),
                                 ("same/mixed.txt", 1), ("same/after-a-wrap.txt", 3)})

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_term_wrapped_over_two_lines_in_a_commit_message_is_not_a_hit_and_on_one_line_it_is(self):
        repo = self.new_repo()
        repo.write("a.txt", "clean\n")
        repo.commit("subject\n\nthe notes say Gleaming\nFlumph in passing\n")
        repo.write("a.txt", "clean again\n")
        one_line = repo.commit("subject\n\nthe notes say Gleaming Flumph in passing\n")
        patterns = self.outside("patterns.txt", "[company] Gleaming Flumph\n")
        done = self.scan(repo, patterns, "--json", "--no-tree")
        hits = [(h["where"], h["commit"]) for h in json.loads(done.stdout)["hits"]]
        self.assertEqual(hits, [("message", one_line[:12])])

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_term_of_several_words_is_not_joined_across_a_line_break_in_utf_16_either(self):
        repo = self.new_repo()
        texts = {"wrapped-lf": "Gleaming\nFlumph", "wrapped-crlf": "Gleaming\r\nFlumph", "spaced": "Gleaming Flumph",
                 "dashed": "gleaming-flumph", "underscored": "GLEAMING_FLUMPH", "tabbed": "Gleaming\tFlumph"}
        for name, text in texts.items():
            repo.write(f"bin/{name}.bin", b"\x00\x00" + text.encode("utf-16-le") + b"\x00\x00")
        repo.commit("wide")
        patterns = self.outside("patterns.txt", "[company] Gleaming Flumph\n")
        done = self.scan(repo, patterns, "--json", "--no-tree")
        self.assertEqual({h["path"] for h in json.loads(done.stdout)["hits"]},
                         {"bin/spaced.bin", "bin/dashed.bin", "bin/underscored.bin", "bin/tabbed.bin"})

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_term_of_several_words_is_found_in_utf_16_with_or_without_separators_too(self):
        repo = self.new_repo()
        words = {"spaced": "Gleaming Flumph", "joined": "GleamingFlumph", "dashed": "gleaming-flumph",
                 "apart": "Gleaming and Flumph"}
        for name, text in words.items():
            repo.write(f"bin/{name}.bin", b"\x00\x00" + text.encode("utf-16-le") + b"\x00\x00")
        repo.commit("wide")
        patterns = self.outside("patterns.txt", "[company] Gleaming Flumph\n")
        done = self.scan(repo, patterns, "--json", "--no-tree")
        self.assertEqual({h["path"] for h in json.loads(done.stdout)["hits"]}, {"bin/spaced.bin", "bin/joined.bin", "bin/dashed.bin"})

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_the_report_limit_cuts_the_text_and_keeps_the_count(self):
        repo = self.new_repo()
        repo.write("a.txt", "\n".join(f"{EMPLOYER} {n}" for n in range(30)) + "\n")
        repo.commit("many")
        patterns = self.outside("patterns.txt", f"{EMPLOYER}\n")
        done = self.scan(repo, patterns, "--no-history", "--limit", "5")
        lines = [line for line in done.stdout.splitlines() if line.startswith("hit ")]
        self.assertEqual(len(lines), 5)
        self.assertIn("30 hits", done.stdout)
        self.assertIn("25 more", done.stdout)
        full = self.scan(repo, patterns, "--no-history", "--json", "--limit", "5")
        self.assertEqual(len(json.loads(full.stdout)["hits"]), 30)


class NamingList(ScratchCase):
    """Internal naming schemes (task ids, branch names, tool folders) are not built in: they are read from a user-supplied
    list kept outside the repository. The shapes used here are made up."""

    BUILT_IN_CATEGORIES = {"home-path", "temp-path", "email"}

    def planted(self) -> Repo:
        repo = self.new_repo()
        repo.write("build/names.txt", f"task {TASK_ID}\nbranch {BRANCH}\npool {POOL}\nhome {HOME}\nclean line\n")
        repo.commit("add names")
        return repo

    def scan(self, repo: Repo, *args: str):
        done = self.run_tool(SCAN, "--repo", str(repo.dir), "--json", *args)
        return done, json.loads(done.stdout)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_with_the_list_the_planted_names_are_found_by_line_and_category_and_without_it_they_are_not(self):
        repo = self.planted()
        listed = self.outside("naming.txt", NAMING)
        done, report = self.scan(repo, "--no-history", "--patterns-file", str(listed))
        self.assertEqual(done.returncode, 1)
        self.assertEqual({(h["line"], h["category"]) for h in report["hits"]},
                         {(1, "task-id"), (2, "branch-name"), (3, "worktree-pool"), (4, "home-path")})
        other = self.outside("other.txt", "Unrelated Term\n")
        done, report = self.scan(repo, "--no-history", "--patterns-file", str(other))
        self.assertEqual((done.returncode, {(h["line"], h["category"]) for h in report["hits"]}), (1, {(4, "home-path")}))
        done, report = self.scan(repo, "--no-history")
        self.assertEqual((done.returncode, {(h["line"], h["category"]) for h in report["hits"]}), (1, {(4, "home-path")}))
        for output in (done.stdout, done.stderr):
            for planted in (TASK_ID, BRANCH, POOL):
                self.assertNotIn(planted, output)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_repository_with_only_the_planted_names_is_clean_without_the_list_and_not_with_it(self):
        repo = self.new_repo()
        repo.write("a.txt", f"{TASK_ID}\n{BRANCH}\n{POOL}\n")
        repo.commit("names only")
        done, report = self.scan(repo)
        self.assertEqual((done.returncode, report["hits"]), (0, []))
        listed = self.outside("naming.txt", NAMING)
        done, report = self.scan(repo, "--patterns-file", str(listed))
        self.assertEqual(done.returncode, 1)
        self.assertEqual({h["category"] for h in report["hits"]}, {"task-id", "branch-name", "worktree-pool"})

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_the_built_in_patterns_are_only_the_generic_ones(self):
        done = self.run_tool(SCAN, "--list-patterns")
        self.assertEqual(done.returncode, 0, done.stderr)
        categories = {m.group(1) for m in re.finditer(r"category[= ]+([a-z-]+)", done.stdout)}
        self.assertEqual(categories, self.BUILT_IN_CATEGORIES, done.stdout)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_the_list_patterns_report_shows_a_listed_pattern_with_its_category_and_no_text(self):
        listed = self.outside("naming.txt", NAMING)
        done = self.run_tool(SCAN, "--list-patterns", "--patterns-file", str(listed))
        self.assertEqual(done.returncode, 0, done.stderr)
        for category in ("task-id", "branch-name", "worktree-pool"):
            self.assertIn(category, done.stdout)
        for fragment in ("zzq", "qzx", "zzqpool"):
            self.assertNotIn(fragment, done.stdout)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_an_allowlist_entry_cannot_name_a_category_that_only_the_list_provides(self):
        repo = self.new_repo()
        repo.write("a.txt", f"{TASK_ID}\n")
        repo.write("release/scan-allowlist.txt", "task-id a.txt\n")
        repo.commit("one")
        listed = self.outside("naming.txt", NAMING)
        done = self.run_tool(SCAN, "--repo", str(repo.dir), "--no-history", "--patterns-file", str(listed))
        self.assertEqual(done.returncode, 2, done.stdout)
        self.assertIn("not a built-in category", done.stderr)


# Mounted-volume and tilde-user shapes, built from fragments so this file does not itself hold what the scanner finds.
VOLUME_PATH = "/" + "Volumes" + "/" + "mallory-disk" + "/code"
MOUNT_PATH = "/" + "mnt" + "/" + "mallory-disk" + "/code"
TILDE_PATH = "~" + "mallory-test" + "/code"


class MountedAndTildeHomes(ScratchCase):
    """A path on a mounted volume (macOS and Linux) and a `~user` home are private paths as much as a home folder is;
    the clean lines below hold the nearest things that are not. Expected lines are known from how the file is written."""

    PLANTED = [VOLUME_PATH, MOUNT_PATH, TILDE_PATH]
    CLEAN = ["install to ~/.claude/skills/tool and edit ~/.config/tool/x.toml",
             "a placeholder disk /" + "Volumes" + "/user/data and /" + "mnt" + "/example/data",
             "a longer path /usr/" + "mnt" + "/x and /opt/" + "Volumes" + "/y",
             "about ~5 minutes, roughly ~2/3 of it, a~b/c and a page at https://site.example/~someone/page",
             "the bare words Volumes and mnt with no folder, /" + "mnt" + " alone"]

    def scan(self, text: str):
        repo = self.new_repo()
        repo.write("notes.txt", text)
        repo.commit("notes")
        done = self.run_tool(SCAN, "--repo", str(repo.dir), "--json", "--no-history")
        return done, json.loads(done.stdout)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_each_shape_is_found_at_its_own_line_as_a_home_path_and_never_printed(self):
        done, report = self.scan("".join(f"see {path}\n" for path in self.PLANTED))
        self.assertEqual(done.returncode, 1)
        self.assertEqual({(h["line"], h["category"]) for h in report["hits"]},
                         {(1, "home-path"), (2, "home-path"), (3, "home-path")})
        for output in (done.stdout, done.stderr):
            for planted in self.PLANTED + ["mallory"]:
                self.assertNotIn(planted, output)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_the_nearest_clean_lines_are_not_found(self):
        done, report = self.scan("".join(line + "\n" for line in self.CLEAN))
        self.assertEqual((done.returncode, report["hits"]), (0, []))

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_planted_shape_among_the_clean_lines_is_the_only_hit(self):
        lines = list(self.CLEAN)
        lines.insert(2, f"copy to {VOLUME_PATH}/out")
        lines.insert(5, f"then {TILDE_PATH}/out")
        done, report = self.scan("".join(line + "\n" for line in lines))
        self.assertEqual(done.returncode, 1)
        self.assertEqual({h["line"] for h in report["hits"]}, {3, 6})

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_file_name_that_is_such_a_path_is_found_and_hidden(self):
        repo = self.new_repo()
        repo.write(TILDE_PATH + ".txt", "fine\n")
        repo.commit("named")
        done = self.run_tool(SCAN, "--repo", str(repo.dir), "--json", "--no-history")
        report = json.loads(done.stdout)
        self.assertEqual({(h["where"], h["category"], h["path"]) for h in report["hits"]}, {("path", "home-path", None)})
        self.assertNotIn("mallory", done.stdout)


if __name__ == "__main__":
    unittest.main()
