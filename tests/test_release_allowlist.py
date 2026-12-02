"""The scan's reviewed allowlist: known fixture paths are let through for their own category, and nothing else is.

Two kinds of test. `Small` builds tiny real repositories with a planted allowlist and checks which hits survive, against
what was planted: the oracle is the plant (which file, which line, which category), not the scanner's own code.
`OnThisRepository` takes the files of this repository, commits them once in a scratch repository and runs the real
commands of a release on it with the committed release/scan-allowlist.txt.
Planted paths, addresses and terms are built from fragments, so this file does not itself hold what the scanner looks for.
"""
import glob
import json
import os
import shlex
import subprocess
import sys
import unittest
from typing import List, Tuple

from releasekit import HISTORY, SCAN, Repo, ScratchCase, clean_env, path_id, short_id, PUBLIC_EMAIL, PUBLIC_NAME

# Assisted-by: Claude Code (agent worker), approved by the project owner

ALLOWLIST = "release/scan-allowlist.txt"
HOME = "/" + "Users" + "/" + "fixture-person" + "/code"
LINUX_HOME = "/" + "home" + "/" + "fixture-person" + "/code"
EMAIL = "someone" + "@" + "corp-private.com"
BRANCH = "plant-%TE" + "MP%-branch"  # a branch name that holds a built-in hit
POOL = "%TE" + "MP%"  # a folder name that holds a built-in hit
TERM = "Qxz" + "vbn"
BUILT_IN = {"home-path", "temp-path", "email"}
NAME = "Release Maintainer"
PROJECT_EMAIL = "maintainer" + "@" + "project-site.org"
DATE = "2026-03-01T12:00:00+00:00"


def read_report(done: "subprocess.CompletedProcess[str]") -> dict:
    return json.loads(done.stdout)


def places(report: dict, category: str = None) -> List[Tuple[str, str]]:
    """(where, path) of every hit, optionally of one category."""
    return sorted((h["where"], h["path"]) for h in report["hits"] if category in (None, h["category"]))


class Small(ScratchCase):
    def repo_with(self, files, allowlist=None, name: str = "repo") -> Repo:
        repo = self.new_repo(name)
        for name, text in files.items():
            repo.write(name, text)
        if allowlist is not None:
            repo.write(ALLOWLIST, allowlist)
        repo.commit("one")
        return repo

    def scan(self, repo: Repo, *args: str, patterns=None):
        argv = ["--repo", str(repo.dir), "--json", *args]
        if patterns is not None:
            argv += ["--patterns-file", str(patterns)]
        return self.run_tool(SCAN, *argv)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    # planted: two home paths and one address, all in one file; the list names the file for home-path only
    def test_a_listed_path_is_let_through_for_its_own_category_only_and_the_default_file_and_the_flags_work(self):
        repo = self.repo_with({"fixtures/a.txt": f"one {HOME}\ntwo {LINUX_HOME}\nmail {EMAIL}\n"},
                              "# reviewed fixtures\n\nhome-path fixtures/a.txt\n")
        off = self.scan(repo, "--no-history", "--no-allowlist")
        self.assertEqual((off.returncode, [h["category"] for h in read_report(off)["hits"]].count("home-path")), (1, 2))
        self.assertFalse(any("allowlist" in note for note in read_report(off)["notes"]))
        default = self.scan(repo, "--no-history")
        report = read_report(default)
        self.assertEqual((default.returncode, {h["category"] for h in report["hits"]}), (1, {"email"}))
        self.assertIn("suppressed 2 hits by the allowlist", report["notes"])
        both = self.outside("both.txt", "home-path fixtures/a.txt\nemail fixtures/a.txt\n")
        done = self.scan(repo, "--no-history", "--allowlist", str(both))
        self.assertEqual((done.returncode, read_report(done)["hits"]), (0, []))
        self.assertIn("suppressed 3 hits by the allowlist", read_report(done)["notes"])
        only_email = self.outside("only-email.txt", "email fixtures/a.txt\n")
        done = self.scan(repo, "--no-history", "--allowlist", str(only_email))
        self.assertEqual({h["category"] for h in read_report(done)["hits"]}, {"home-path"}, "an explicit file replaces the default")
        full = self.scan(repo, "--ref", "main")
        self.assertIn("suppressed 4 hits by the allowlist", read_report(full)["notes"], "the tree and the one commit's blob")

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    # a hit of an allowlisted category at a path nobody listed is still a hit
    def test_a_path_that_is_not_listed_is_still_found_even_when_it_looks_like_a_listed_one(self):
        repo = self.repo_with({"fixtures/a.txt": HOME + "\n", "fixtures/a.txt.bak": HOME + "\n",
                               "other/fixtures/a.txt": HOME + "\n", "elsewhere/b.txt": HOME + "\n"},
                              "home-path fixtures/a.txt\n")
        done = self.scan(repo, "--no-history")
        self.assertEqual(done.returncode, 1)
        self.assertEqual({path for _, path in places(read_report(done), "home-path")},
                         {"fixtures/a.txt.bak", "other/fixtures/a.txt", "elsewhere/b.txt"})

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_star_stays_inside_a_folder_and_double_star_goes_into_the_folders_below(self):
        repo = self.repo_with({"docs/a.md": HOME + "\n", "docs/sub/b.md": HOME + "\n", "deep/q.md": HOME + "\n",
                               "deep/x/y/z.md": HOME + "\n"}, "home-path docs/*.md\nhome-path deep/**\n")
        done = self.scan(repo, "--no-history")
        self.assertEqual({path for _, path in places(read_report(done))}, {"docs/sub/b.md"})

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_hit_in_a_path_name_is_let_through_the_same_way_and_only_for_a_listed_path(self):
        repo = self.repo_with({f"pool/{POOL}/x.txt": "x\n", f"other/{POOL}/x.txt": "x\n"}, "temp-path pool/**\n")
        for args in (("--no-history",), ("--ref", "main")):
            with self.subTest(args):
                done = self.scan(repo, *args)
                self.assertEqual({(h["where"], h["path_id"]) for h in read_report(done)["hits"]}, {("path", path_id(f"other/{POOL}/x.txt"))})
        off = self.scan(repo, "--no-history", "--no-allowlist")
        self.assertEqual({h["path_id"] for h in read_report(off)["hits"]}, {path_id(f"pool/{POOL}/x.txt"), path_id(f"other/{POOL}/x.txt")})

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    # a list that names every category at every path still reaches only the hits that sit in a file or a file name
    def test_the_allowlist_never_covers_a_message_an_identity_a_ref_a_tag_or_a_private_term(self):
        repo = self.new_repo()
        repo.write(ALLOWLIST, "home-path **\nemail **\ntemp-path **\n")
        repo.write("ok/a.txt", f"{HOME}\n{EMAIL}\n")
        repo.write("ok/b.txt", f"{TERM}\n")
        repo.commit(f"note {HOME}", author=("Author", EMAIL))
        repo.git("branch", BRANCH)
        repo.git("tag", "-a", "v1", "-m", f"tag {HOME}")
        patterns = self.outside("patterns.txt", f"[email] {TERM}\n")
        done = self.scan(repo, "--allowlist", str(repo.dir / ALLOWLIST), patterns=patterns)
        hits = read_report(done)["hits"]
        in_files = [(h["where"], h["category"], h["path"], h["id"]) for h in hits if h["where"] in ("blob", "worktree", "path")]
        self.assertEqual(sorted(in_files), [("blob", "email", "ok/b.txt", short_id(TERM)), ("worktree", "email", "ok/b.txt", short_id(TERM))])
        elsewhere = {(h["where"], h["category"]) for h in hits if h["where"] not in ("blob", "worktree", "path")}
        self.assertEqual(elsewhere, {("message", "home-path"), ("author", "email"), ("ref-name", "temp-path"), ("tag", "home-path")})

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_malformed_allowlist_is_a_usage_error_that_names_the_line_and_prints_none_of_it(self):
        cases = [("zzonly\n", 1, ["zzonly"]), ("# comment\n\nzzcat zzpath.txt\n", 3, ["zzcat", "zzpath"]),
                 ("# comment\nhome-path zzpath.txt zzextra\n", 2, ["zzpath", "zzextra"]),
                 ("home-path a.txt\nhome-path  # a trailing comment\n", 2, ["trailing"])]
        for number, (text, line, secrets) in enumerate(cases):
            repo = self.repo_with({"a.txt": "fine\n", ALLOWLIST: text}, name=f"repo{number}")
            outside = self.outside("bad.txt", text)
            for args in (("--allowlist", str(outside)), ()):
                with self.subTest(text, args=args):
                    done = self.scan(repo, *args)
                    self.assertEqual(done.returncode, 2, done.stdout)
                    self.assertIn(f"line {line}", done.stderr)
                    for secret in secrets:
                        self.assertNotIn(secret, done.stderr + done.stdout)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_missing_list_or_both_flags_together_is_a_usage_error_and_no_list_at_all_is_fine(self):
        repo = self.repo_with({"a.txt": "fine\n"})
        self.assertEqual(self.scan(repo, "--allowlist", str(self.tmp / "absent.txt")).returncode, 2)
        listed = self.outside("list.txt", "home-path a.txt\n")
        self.assertEqual(self.scan(repo, "--allowlist", str(listed), "--no-allowlist").returncode, 2)
        self.assertEqual(self.scan(repo).returncode, 0)


def entries_of(text: str) -> List[Tuple[str, str]]:
    """The committed allowlist as data: (category, path glob) per line, skipping comments, blank lines and the approved-line
    entries (tests/test_release_approved_line.py reads those)."""
    return [tuple(line.split()) for line in text.splitlines()
            if line.strip() and not line.lstrip().startswith("#") and not line.startswith("approved-line ")]


class SourceRef(ScratchCase):
    """`main` holds a fixture and no allowlist; `broad` adds an allowlist that covers it, and is the branch checked out."""

    def setUp(self):
        super().setUp()
        self.repo = self.new_repo()
        self.repo.write("fixtures/a.txt", f"see {HOME}\n")
        self.repo.commit("main")
        self.repo.git("checkout", "-q", "-b", "broad")
        self.repo.write(ALLOWLIST, "home-path fixtures/a.txt\n")
        self.repo.commit("a list")
        self.patterns = self.outside("patterns.txt", TERM + "\n")
        self.list_outside = self.outside("list.txt", "home-path fixtures/a.txt\n")

    def scan(self, *args: str):
        return self.run_tool(SCAN, "--repo", str(self.repo.dir), "--patterns-file", str(self.patterns), "--json", *args)

    def build(self, *extra: str, source: str = "main"):
        return self.run_tool(HISTORY, "--repo", str(self.repo.dir), "--source", source, "--target", "public-main", "--name",
                             NAME, "--email", PROJECT_EMAIL, "--message", "Initial public release", "--date", DATE,
                             "--patterns-file", str(self.patterns), *extra)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_the_default_list_comes_from_the_ref_that_is_scanned_and_not_from_the_checkout(self):
        for ref, status in (("main", 1), ("refs/heads/main", 1), ("broad", 0)):
            with self.subTest(ref):
                done = self.scan("--ref", ref)
                self.assertEqual(done.returncode, status, done.stdout)
        main = read_report(self.scan("--ref", "main"))
        self.assertEqual({(h["where"], h["category"], h["path"]) for h in main["hits"]},
                         {("worktree", "home-path", "fixtures/a.txt"), ("blob", "home-path", "fixtures/a.txt")})
        self.assertFalse(any("allowlist" in note for note in main["notes"]))
        self.repo.git("checkout", "-q", "main")
        self.assertEqual(self.scan("--ref", "broad").returncode, 0, "the ref's list is used though the checkout has none")
        self.assertEqual(self.scan().returncode, 1)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    # main holds the hit and no list; the checked-out branch lists the path. With no ref, the history of main is scanned
    # too, and the checkout's list must not hide what main's own tree would report
    def test_with_no_ref_the_working_trees_list_covers_the_working_tree_only_and_not_the_history(self):
        done = self.scan()
        report = read_report(done)
        self.assertEqual(done.returncode, 1)
        self.assertEqual({(h["where"], h["category"], h["path"]) for h in report["hits"]}, {("blob", "home-path", "fixtures/a.txt")})
        self.assertTrue(any("only the working tree" in note for note in report["notes"]), report["notes"])
        tree_only = self.scan("--no-history")
        self.assertEqual((tree_only.returncode, read_report(tree_only)["hits"]), (0, []))
        self.assertEqual(self.scan("--allowlist", str(self.list_outside)).returncode, 0, "an explicit list covers everything")

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_several_refs_have_no_default_list_and_an_explicit_list_or_no_list_still_work(self):
        done = self.scan("--ref", "main", "--ref", "broad")
        self.assertEqual(done.returncode, 1)
        self.assertTrue(any("several refs" in note for note in read_report(done)["notes"]), read_report(done)["notes"])
        self.assertEqual(self.scan("--ref", "main", "--ref", "broad", "--allowlist", str(self.list_outside)).returncode, 0)
        self.assertEqual(self.scan("--ref", "main", "--allowlist", str(self.list_outside)).returncode, 0)
        self.assertEqual(self.scan("--ref", "broad", "--no-allowlist").returncode, 1)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_the_builder_refuses_a_source_that_only_the_checked_out_list_would_have_let_through(self):
        before = self.repo.refs()
        done = self.build()
        self.assertEqual(done.returncode, 1, done.stdout + done.stderr)
        self.assertIn("category=home-path", done.stderr)
        self.assertEqual(self.repo.refs(), before)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_the_builder_gates_the_new_branch_with_the_list_inside_the_source_tree(self):
        self.repo.git("checkout", "-q", "main")
        done = self.build(source="broad")
        self.assertEqual((done.returncode, done.stderr), (0, ""), done.stdout)
        self.assertIn("by the allowlist", done.stdout)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_an_explicit_list_overrides_the_source_tree_in_the_builder(self):
        done = self.build("--allowlist", str(self.list_outside))
        self.assertEqual((done.returncode, done.stderr), (0, ""), done.stdout)


class PrintedCommand(ScratchCase):
    """The verification scan the builder prints must be runnable as printed and agree with the build."""

    def setUp(self):
        super().setUp()
        self.patterns = self.outside("patterns.txt", TERM + "\n")

    def build(self, repo: Repo, *extra: str):
        return self.run_tool(HISTORY, "--repo", str(repo.dir), "--source", "main", "--target", "public-main", "--name", NAME,
                             "--email", PROJECT_EMAIL, "--message", "Initial public release", "--date", DATE,
                             "--patterns-file", str(self.patterns), *extra)

    def printed_scan(self, done):
        lines = [line.strip() for line in done.stdout.splitlines() if "release_scan.py" in line]
        self.assertEqual(len(lines), 1, done.stdout)
        argv = shlex.split(lines[0])
        self.assertEqual(argv[0], "python3")
        return [sys.executable, "-B"] + argv[1:]

    def run_printed(self, done):
        return subprocess.run(self.printed_scan(done), capture_output=True, text=True, env=clean_env())

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_the_printed_scan_gets_the_same_flags_the_build_used_and_passes(self):
        repo = self.new_repo()
        repo.write("fixtures/a.txt", f"home {HOME}\nmail {EMAIL}\n")
        repo.commit("one")
        listed = self.outside("listed.txt", "home-path fixtures/a.txt\n")
        flags = ("--allowlist", str(listed), "--allow-email", EMAIL)
        done = self.build(repo, *flags)
        self.assertEqual((done.returncode, done.stderr), (0, ""), done.stdout)
        printed = self.run_printed(done)
        self.assertEqual((printed.returncode, printed.stdout.count("hit category")), (0, 0), printed.stdout + printed.stderr)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_the_printed_scan_of_a_build_without_the_default_list_says_so(self):
        repo = self.new_repo()
        repo.write("fixtures/a.txt", "nothing private\n")
        repo.write(ALLOWLIST, "home-path fixtures/a.txt\n")
        repo.commit("one")
        done = self.build(repo, "--no-allowlist")
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertIn("--no-allowlist", self.printed_scan(done))
        repo2 = self.new_repo("repo2")
        repo2.write("fixtures/a.txt", f"home {HOME}\n")
        repo2.write(ALLOWLIST, "home-path fixtures/a.txt\n")
        repo2.commit("one")
        done = self.build(repo2)
        self.assertEqual((done.returncode, done.stderr), (0, ""), done.stdout)
        printed = self.run_printed(done)
        self.assertEqual((printed.returncode, printed.stdout.count("hit category")), (0, 0), printed.stdout + printed.stderr)


class OnThisRepository(ScratchCase):
    """This repository's own files, committed once. The real repository's history carries its owner's identity in every
    commit, which is what the clean branch leaves behind; so the release scan is run here on the tree as one commit."""

    def setUp(self):
        super().setUp()
        self.repo = Repo(self.copy_of_project())
        self.repo.commit("the tree of this repository, as one commit")
        self.patterns = self.outside("patterns.txt", TERM + "\n")

    def scan(self, *args: str):
        # the public identity's address is let through on the command line and nowhere else
        return self.run_tool(SCAN, "--repo", str(self.repo.dir), "--patterns-file", str(self.patterns), "--json",
                             "--allow-email", PUBLIC_EMAIL, *args)

    def listed(self) -> List[Tuple[str, str]]:
        return entries_of((self.repo.dir / ALLOWLIST).read_text(encoding="utf-8"))

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_the_release_scan_is_clean_with_the_committed_allowlist_and_finds_the_fixtures_without_it(self):
        for args in (("--allowlist", str(self.repo.dir / ALLOWLIST)), ("--ref", "main")):
            with self.subTest(args):
                done = self.scan(*args)
                self.assertEqual((done.returncode, read_report(done)["hits"], done.stderr), (0, [], ""))
                self.assertTrue(any("by the allowlist" in note for note in read_report(done)["notes"]))
        off = self.scan("--no-allowlist")
        report = read_report(off)
        self.assertEqual(off.returncode, 1)
        self.assertTrue({h["category"] for h in report["hits"]} <= BUILT_IN)
        self.assertTrue({h["where"] for h in report["hits"]} <= {"blob", "worktree", "path"})
        self.assertIn("home-path", {h["category"] for h in report["hits"]})

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    # the oracle for what an entry matches is the standard library's glob, not the scanner's own pattern code
    def test_every_entry_names_a_built_in_category_and_matches_only_files_that_hold_such_a_fixture(self):
        hits = read_report(self.scan("--no-allowlist", "--no-history"))["hits"]
        fixtures = {}
        for hit in hits:
            if hit["path"] is not None:
                fixtures.setdefault(hit["category"], set()).add(hit["path"])
        entries = self.listed()
        self.assertTrue(entries)
        root = glob.escape(str(self.repo.dir))
        for category, pattern in entries:
            with self.subTest(category + " " + pattern):
                self.assertIn(category, BUILT_IN)
                self.assertNotEqual(pattern.strip("*"), "", "a bare wildcard would switch the category off everywhere")
                matched = {os.path.relpath(path, self.repo.dir) for path in glob.glob(os.path.join(root, pattern), recursive=True)
                           if os.path.isfile(path)}
                self.assertTrue(matched, "an entry that matches no file is stale")
                self.assertLessEqual(matched, fixtures.get(category, set()), "an entry may match only files that hold such a fixture")

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    # an `email` entry covers every address in its file, so what stops it from covering more than the one sample line of
    # a diff is this check: without the list, the scanner finds exactly that line in each file and no other address
    def test_the_path_wide_email_entries_for_the_readme_and_the_site_cover_only_the_one_sample_diff_line(self):
        report = read_report(self.scan("--no-allowlist", "--no-history"))
        for name in ("README.md", "site/index.html"):
            with self.subTest(name):
                lines = (self.repo.dir / name).read_text(encoding="utf-8").splitlines()
                sample = [number for number, line in enumerate(lines, 1) if line == "+" + "@" + "AGENTS.md"]
                self.assertEqual(len(sample), 1, "the sample diff line is the one place the file shows that line")
                found = [h["line"] for h in report["hits"] if h["path"] == name and h["category"] == "email"]
                self.assertEqual(found, sample, "an address on any other line must not hide behind the path-wide entry")

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_hit_planted_at_a_new_path_is_still_found_with_the_committed_allowlist(self):
        self.repo.write("elsewhere/planted.txt", f"see {HOME}\n")
        done = self.scan("--ref", "main")
        self.assertEqual(done.returncode, 1)
        self.assertEqual({(h["category"], h["path"]) for h in read_report(done)["hits"]}, {("home-path", "elsewhere/planted.txt")})


class Builder(OnThisRepository):
    def build(self, *extra: str, target: str = "public-main"):
        name, email = PUBLIC_NAME, PUBLIC_EMAIL
        return self.run_tool(HISTORY, "--repo", str(self.repo.dir), "--source", "main", "--target", target, "--name", name,
                             "--email", email, "--message", "Initial public release", "--date", DATE,
                             "--patterns-file", str(self.patterns), *extra)

    def refs(self) -> str:
        return self.repo.refs()

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_the_public_identity_is_the_one_on_the_single_commit_and_its_scan_is_clean(self):
        name, email = PUBLIC_NAME, PUBLIC_EMAIL
        self.assertRegex(email, r"^[0-9]+\+thewyattbrocato@users\.noreply\.github\.com$")
        done = self.build()
        self.assertEqual((done.returncode, done.stderr), (0, ""), done.stdout)
        self.assertEqual(self.repo.git("rev-list", "--count", "public-main").strip(), "1")
        self.assertEqual(self.repo.git("log", "-1", "--format=%an|%ae|%cn|%ce", "public-main").strip(), "|".join([name, email, name, email]))
        self.assertNotRegex(self.repo.git("log", "-1", "--format=%B", "public-main"), r"(?i)signed-off-by|co-authored-by")
        again = self.run_tool(SCAN, "--repo", str(self.repo.dir), "--ref", "public-main", "--patterns-file", str(self.patterns),
                              "--allow-email", email, "--json")
        self.assertEqual((again.returncode, read_report(again)["hits"]), (0, []), again.stderr)
        without = self.run_tool(SCAN, "--repo", str(self.repo.dir), "--ref", "public-main", "--patterns-file", str(self.patterns), "--json")
        self.assertEqual(without.returncode, 1, "the address is let through by the flag only, not by the allowlist")

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_the_builder_reads_the_default_allowlist_and_keeps_a_clean_branch_and_the_flags_work(self):
        before = self.refs()
        done = self.build()
        self.assertEqual((done.returncode, done.stderr), (0, ""), done.stdout)
        self.assertEqual(self.repo.git("rev-parse", "public-main^{tree}"), self.repo.git("rev-parse", "main^{tree}"))
        self.assertIn("by the allowlist", done.stdout)
        self.repo.git("branch", "-D", "public-main")
        done = self.build("--allowlist", str(self.repo.dir / ALLOWLIST))
        self.assertEqual(done.returncode, 0, done.stderr)
        self.repo.git("branch", "-D", "public-main")
        done = self.build("--no-allowlist")
        self.assertEqual(done.returncode, 1, "without the list the fixtures are hits")
        self.assertEqual(self.refs(), before)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_planted_hit_still_refuses_and_deletes_the_branch(self):
        self.repo.write("elsewhere/planted.txt", f"see {HOME}\n")
        self.repo.commit("plant a hit")
        before = self.refs()
        done = self.build()
        self.assertEqual(done.returncode, 1, done.stdout)
        self.assertIn("category=home-path", done.stderr)
        self.assertEqual(self.refs(), before)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    # a private term whose category is the listed one, planted in a file the list names, is still refused
    def test_a_private_term_at_a_listed_path_is_still_refused(self):
        category, path = [e for e in self.listed() if "*" not in e[1]][0]
        with open(self.repo.dir / path, "a", encoding="utf-8") as handle:
            handle.write(f"\n{TERM}\n")
        self.repo.commit("plant a private term")
        self.patterns = self.outside("category.txt", f"[{category}] {TERM}\n")
        before = self.refs()
        done = self.build()
        self.assertEqual(done.returncode, 1, done.stdout)
        self.assertIn(f"category={category} id={short_id(TERM)} where=blob", done.stderr)
        self.assertEqual(self.refs(), before)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_malformed_allowlist_stops_the_builder_before_it_builds_anything(self):
        before = self.refs()
        objects = self.repo.git("count-objects", "-v")
        bad = self.outside("bad.txt", "# comment\nzzcat zzpath.txt\n")
        for args in (("--allowlist", str(bad)), ("--allowlist", str(bad), "--no-allowlist")):
            with self.subTest(args):
                done = self.build(*args)
                self.assertEqual(done.returncode, 2, done.stdout)
                self.assertEqual(self.refs(), before)
                self.assertEqual(self.repo.git("count-objects", "-v"), objects, "no object was written")
        self.assertIn("line 2", self.build("--allowlist", str(bad)).stderr)
        self.assertNotIn("zzpath", self.build("--allowlist", str(bad)).stderr)



if __name__ == "__main__":
    unittest.main()
