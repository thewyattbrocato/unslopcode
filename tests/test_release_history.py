"""scripts/release_history.py builds a clean branch from a source ref, and refuses rather than leave a hit in it.

Every test builds a real git repository, runs the script as a command and checks the result with plain git: tree objects
compared by `git rev-parse`, ref lists compared by `git for-each-ref`, identity and date read back with `git log`.
The planted terms are made-up words; the patterns file lives outside the repository, as the real one must.
"""
import datetime
import itertools
import json
import os
import subprocess
import sys
import unittest
from typing import Dict

from releasekit import HISTORY, SCAN, Repo, ScratchCase, clean_env

# Assisted-by: Claude Code (agent worker), approved by the project owner

EMPLOYER = "Plarbnox"
PERSON = "Veronika Quillfeather"
NAME = "Release Maintainer"
EMAIL = "maintainer" + "@" + "project-site.org"
DATE = "2026-03-01T12:00:00+00:00"
RAW_DATE = f"{int(datetime.datetime(2026, 3, 1, 12, 0, tzinfo=datetime.timezone.utc).timestamp())} +0000"
MESSAGE = "Initial public release"
PATTERNS = f"[employer] {EMPLOYER}\n[person] {PERSON}\n"


class Builder(ScratchCase):
    def setUp(self):
        super().setUp()
        self.patterns = self.outside("patterns.txt", PATTERNS)

    counter = itertools.count()

    def source(self, **files: str) -> Repo:
        """A repository with a few commits; the first has an author name that is a private term, nothing else does."""
        repo = self.new_repo(f"repo{next(self.counter)}")
        repo.write("README.md", "A clean readme.\n")
        repo.write("src/app.py", "print('hello')\n")
        repo.write("docs/guide.md", "A guide.\n")
        repo.write("tools/run.sh", "#!/bin/sh\necho run\n")
        os.chmod(repo.dir / "tools" / "run.sh", 0o755)
        os.symlink("README.md", repo.dir / "link-to-readme")
        repo.commit("old work", author=(PERSON, "old@example.test"))
        repo.write("src/app.py", "print('hello, again')\n")
        repo.commit("second", committer=(PERSON, "old@example.test"))
        repo.write("latest.txt", "the last change\n")
        for name, text in files.items():
            repo.write(name, text)
        repo.commit("latest")
        return repo

    def build(self, repo: Repo, *extra: str, target: str = "public-main", message: str = MESSAGE, name: str = NAME,
              email: str = EMAIL, source: str = "main", patterns=None, env=None):
        args = ["--repo", str(repo.dir), "--source", source, "--target", target, "--name", name, "--email", email,
                "--patterns-file", str(patterns or self.patterns), "--date", DATE]
        if message is not None:
            args += ["--message", message]
        return self.run_tool(HISTORY, *args, *extra, env=env)

    def refs(self, repo: Repo) -> Dict[str, str]:
        return dict(line.split(" ", 1) for line in repo.refs().splitlines())

    def tree(self, repo: Repo, ref: str) -> str:
        return repo.git("rev-parse", f"{ref}^{{tree}}").strip()

    def assertRefused(self, repo: Repo, done, status: int, before: Dict[str, str], word: str):
        self.assertEqual(done.returncode, status, done.stdout + done.stderr)
        self.assertIn(word, done.stderr)
        self.assertEqual(self.refs(repo), before, "a refused build must leave every ref as it was")

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    # a clean build: one commit, the source tree byte for byte, the identity as given
    def test_the_new_branch_is_one_commit_holding_the_source_tree_with_the_given_identity(self):
        repo = self.source()
        before = self.refs(repo)
        done = self.build(repo)
        self.assertEqual((done.returncode, done.stderr), (0, ""), done.stdout)
        self.assertEqual(self.tree(repo, "public-main"), self.tree(repo, "main"))
        self.assertEqual(repo.git("rev-list", "--count", "public-main").strip(), "1")
        self.assertEqual(repo.git("rev-list", "--parents", "-n1", "public-main").split(), [repo.git("rev-parse", "public-main").strip()])
        shown = repo.git("log", "-1", "--date=raw", "--format=%an|%ae|%cn|%ce|%ad|%cd|%B", "public-main")
        self.assertEqual(shown.rstrip("\n"), f"{NAME}|{EMAIL}|{NAME}|{EMAIL}|{RAW_DATE}|{RAW_DATE}|{MESSAGE}")
        after = self.refs(repo)
        self.assertEqual({k: v for k, v in after.items() if k != "refs/heads/public-main"}, before)
        self.assertEqual(set(after) - set(before), {"refs/heads/public-main"})

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_source_that_is_not_the_checked_out_commit_is_built_from_that_ref(self):
        repo = self.source()
        done = self.build(repo, source="main~1")
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(self.tree(repo, "public-main"), self.tree(repo, "main~1"))
        self.assertNotEqual(self.tree(repo, "public-main"), self.tree(repo, "main"))

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_the_file_modes_and_the_symlink_come_through_unchanged(self):
        repo = self.source()
        self.build(repo)
        modes = repo.git("ls-tree", "-r", "public-main").splitlines()
        self.assertIn("100755", " ".join(line.split()[0] for line in modes if line.endswith("tools/run.sh")))
        self.assertIn("120000", " ".join(line.split()[0] for line in modes if line.endswith("link-to-readme")))

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_the_history_of_the_source_is_not_carried_over(self):
        repo = self.source()
        self.build(repo)
        found = subprocess.run([sys.executable, "-B", str(SCAN), "--repo", str(repo.dir), "--patterns-file", str(self.patterns),
                                "--json", "--ref", "main", "--no-tree"], capture_output=True, text=True, env=clean_env())
        self.assertEqual(found.returncode, 1, "the source's own history holds the planted author name")
        clean = subprocess.run([sys.executable, "-B", str(SCAN), "--repo", str(repo.dir), "--patterns-file", str(self.patterns),
                                "--json", "--ref", "public-main", "--allow-email", EMAIL], capture_output=True, text=True,
                               env=clean_env())
        self.assertEqual((clean.returncode, json.loads(clean.stdout)["hits"]), (0, []))

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_the_working_tree_the_head_and_the_index_are_untouched(self):
        repo = self.source()
        before = {k: v for k, v in repo.snapshot().items() if k == ".git/index" or k == ".git/HEAD" or k == ".git/config"}
        listing = repo.git("ls-files", "-s")
        self.build(repo)
        after = {k: v for k, v in repo.snapshot().items() if k in before}
        self.assertEqual(after, before)
        self.assertEqual(repo.git("ls-files", "-s"), listing)
        self.assertEqual(repo.git("status", "--porcelain"), "")
        self.assertEqual(repo.git("symbolic-ref", "HEAD").strip(), "refs/heads/main")

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_the_identity_comes_from_the_arguments_and_not_from_any_git_configuration(self):
        repo = self.source()
        home = self.tmp / "home"
        home.mkdir()
        (home / ".gitconfig").write_text("[user]\n\tname = Machine Person\n\temail = machine@example.test\n", encoding="utf-8")
        repo.git("config", "user.name", "Local Person")
        repo.git("config", "user.email", "local@example.test")
        env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
        env.update(HOME=str(home), XDG_CONFIG_HOME=str(home / "xdg"))
        done = self.build(repo, env=env)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(repo.git("log", "-1", "--format=%an|%ae|%cn|%ce", "public-main").strip(), f"{NAME}|{EMAIL}|{NAME}|{EMAIL}")

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_without_a_date_the_commit_is_stamped_in_utc(self):
        repo = self.source()
        args = ["--repo", str(repo.dir), "--source", "main", "--target", "t", "--name", NAME, "--email", EMAIL,
                "--patterns-file", str(self.patterns), "--message", MESSAGE]
        done = self.run_tool(HISTORY, *args)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertRegex(repo.git("log", "-1", "--date=raw", "--format=%ad|%cd", "t").strip(), r"^\d+ \+0000\|\d+ \+0000$")

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_date_with_another_offset_keeps_the_offset_and_the_instant(self):
        repo = self.source()
        args = ["--repo", str(repo.dir), "--source", "main", "--target", "t", "--name", NAME, "--email", EMAIL,
                "--patterns-file", str(self.patterns), "--message", MESSAGE, "--date", "2026-03-01T07:00:00-05:00"]
        done = self.run_tool(HISTORY, *args)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(repo.git("log", "-1", "--date=raw", "--format=%ad", "t").strip(), RAW_DATE.split()[0] + " -0500")

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_the_message_is_used_as_it_is_and_a_message_file_works(self):
        repo = self.source()
        text = "Subject line\n\nBody paragraph with a dash - and a % sign.\n"
        message_file = self.outside("message.txt", text)
        args = ["--repo", str(repo.dir), "--source", "main", "--target", "t", "--name", NAME, "--email", EMAIL,
                "--patterns-file", str(self.patterns), "--message-file", str(message_file)]
        done = self.run_tool(HISTORY, *args)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(repo.git("log", "-1", "--format=%B", "t"), text + "\n")

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_it_prints_the_commands_to_publish_later_and_runs_none_of_them(self):
        repo = self.source()
        remote = self.tmp / "remote.git"
        subprocess.run(["git", "init", "-q", "--bare", str(remote)], check=True, env=clean_env())
        repo.git("remote", "add", "origin", str(remote))
        done = self.build(repo)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertIn(" push public public-main:refs/heads/main", done.stdout)
        self.assertIn("ran none of them", done.stdout)
        self.assertIn("release_scan.py", done.stdout)
        self.assertEqual(subprocess.run(["git", "-C", str(remote), "for-each-ref"], capture_output=True, text=True,
                                        env=clean_env()).stdout, "")
        self.assertEqual(repo.git("remote").split(), ["origin"])

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    # a series: one commit per milestone, cumulative, the last holding the whole source tree
    def test_a_plan_builds_one_commit_per_milestone_and_the_last_tree_is_the_source_tree(self):
        repo = self.source()
        plan = self.outside("plan.txt", "# milestones\nSkeleton :: README.md docs\nThe app :: src\nEverything else ::\n")
        before = self.refs(repo)
        done = self.build(repo, "--commits", "3", "--plan", str(plan), message=None)
        self.assertEqual((done.returncode, done.stderr), (0, ""), done.stdout)
        commits = repo.git("rev-list", "--reverse", "public-main").split()
        self.assertEqual(len(commits), 3)
        subjects = [repo.git("log", "-1", "--format=%s", c).strip() for c in commits]
        self.assertEqual(subjects, ["Skeleton", "The app", "Everything else"])
        listed = [set(repo.git("ls-tree", "-r", "--name-only", c).split()) for c in commits]
        self.assertEqual(listed[0], {"README.md", "docs/guide.md"})
        self.assertEqual(listed[1], {"README.md", "docs/guide.md", "src/app.py"})
        self.assertEqual(self.tree(repo, commits[2]), self.tree(repo, "main"))
        for c in commits:
            self.assertEqual(repo.git("log", "-1", "--date=raw", "--format=%an|%ae|%cn|%ce|%ad", c).strip(),
                             f"{NAME}|{EMAIL}|{NAME}|{EMAIL}|{RAW_DATE}")
        parents = [repo.git("rev-list", "--parents", "-n1", c).split()[1:] for c in commits]
        self.assertEqual(parents, [[], [commits[0]], [commits[1]]])
        self.assertEqual({k: v for k, v in self.refs(repo).items() if k != "refs/heads/public-main"}, before)
        self.assertEqual(repo.git("status", "--porcelain"), "")

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_plan_that_does_not_fit_is_refused(self):
        repo = self.source()
        before = self.refs(repo)
        two = self.outside("two.txt", "One :: README.md\nTwo ::\n")
        done = self.build(repo, "--commits", "3", "--plan", str(two), message=None)
        self.assertRefused(repo, done, 2, before, "plan")
        missing = self.outside("missing.txt", "One :: no-such-folder\nTwo ::\n")
        done = self.build(repo, "--commits", "2", "--plan", str(missing), message=None)
        self.assertRefused(repo, done, 2, before, "matches no file")
        done = self.build(repo, "--commits", "2", message=None)
        self.assertRefused(repo, done, 2, before, "--plan")
        done = self.build(repo, "--commits", "2", "--plan", str(two), message="not both")
        self.assertRefused(repo, done, 2, before, "--message")
        done = self.build(repo, "--commits", "1", "--plan", str(self.outside("one.txt", "Only ::\n")), message=None)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(repo.git("rev-list", "--count", "public-main").strip(), "1")

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    # refusals
    def test_an_existing_target_branch_is_refused_and_left_alone(self):
        repo = self.source()
        repo.git("branch", "public-main", "main~1")
        before = self.refs(repo)
        done = self.build(repo)
        self.assertRefused(repo, done, 2, before, "already exists")

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_dirty_tree_is_refused(self):
        for change in ("modified", "untracked", "staged"):
            with self.subTest(change):
                repo = self.source()
                if change == "modified":
                    repo.write("README.md", "changed\n")
                elif change == "untracked":
                    repo.write("new.txt", "new\n")
                else:
                    repo.write("staged.txt", "s\n")
                    repo.git("add", "staged.txt")
                before = self.refs(repo)
                done = self.build(repo)
                self.assertRefused(repo, done, 2, before, "not clean")

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_hit_in_the_source_tree_refuses_and_deletes_only_the_branch_it_made(self):
        repo = self.source(**{"docs/notes.md": f"worked with {EMPLOYER} once\n"})
        repo.git("branch", "keep-me", "main~1")
        repo.git("tag", "keep-tag", "main~1")
        before = self.refs(repo)
        done = self.build(repo)
        self.assertRefused(repo, done, 1, before, "refused")
        self.assertIn("employer", done.stderr)
        self.assertNotIn("refs/heads/public-main", self.refs(repo))
        self.assertIn("refs/heads/keep-me", self.refs(repo))
        for text in (done.stdout, done.stderr):
            self.assertNotIn(EMPLOYER.lower(), text.lower())
        self.assertNotIn(" push ", done.stdout, "a refused build prints no publish commands")

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_hit_in_the_message_or_in_the_name_refuses_too(self):
        repo = self.source()
        before = self.refs(repo)
        done = self.build(repo, message=f"released by {PERSON}")
        self.assertRefused(repo, done, 1, before, "person")
        done = self.build(repo, name=PERSON)
        self.assertRefused(repo, done, 1, before, "person")

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    # git itself is the oracle that the planted hooks fire: a plain ref update in the same repository touches the marker
    def test_no_hook_of_the_repository_runs_for_a_clean_build_or_for_a_refused_one(self):
        marker = self.tmp / "hook-ran"
        for where in ("the default hooks folder", "a folder named by core.hooksPath"):
            clean = self.source()
            planted = self.source(**{"docs/notes.md": f"worked with {EMPLOYER} once\n"})
            for repo in (clean, planted):
                folder = repo.dir / ".git" / "hooks"
                if where != "the default hooks folder":
                    folder = self.tmp / f"hooks-{repo.dir.name}"
                    repo.git("config", "core.hooksPath", str(folder))
                folder.mkdir(parents=True, exist_ok=True)
                for hook in ("reference-transaction", "pre-commit", "prepare-commit-msg", "commit-msg", "post-commit"):
                    script = folder / hook
                    script.write_text(f"#!/bin/sh\ntouch '{marker}'\n", encoding="utf-8")
                    script.chmod(0o755)
                repo.git("update-ref", "refs/heads/probe", "main")
                self.assertTrue(marker.exists(), f"{where}: the planted hook does not fire, so this test proves nothing")
                marker.unlink()
                repo.git("update-ref", "-d", "refs/heads/probe")
                marker.unlink()
            with self.subTest(where):
                self.assertEqual(self.build(clean).returncode, 0)
                self.assertEqual(self.build(planted).returncode, 1)
                self.assertFalse(marker.exists(), "a hook of the repository ran")

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_hit_only_in_the_source_history_does_not_stop_a_clean_build(self):
        repo = self.source()
        found = subprocess.run([sys.executable, "-B", str(SCAN), "--repo", str(repo.dir), "--patterns-file", str(self.patterns),
                                "--no-tree"], capture_output=True, text=True, env=clean_env())
        self.assertEqual(found.returncode, 1)
        done = self.build(repo)
        self.assertEqual(done.returncode, 0, done.stderr)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_generic_hit_in_the_tree_refuses_and_a_listed_fixture_path_is_cleared(self):
        fake = "/" + "home" + "/" + "fixture-person" + "/data"
        repo = self.source(**{"tests/data.py": f"PATH = '{fake}'\n"})
        before = self.refs(repo)
        done = self.build(repo)
        self.assertRefused(repo, done, 1, before, "home-path")
        listed = self.outside("listed.txt", "home-path tests/data.py\n")
        done = self.build(repo, "--allowlist", str(listed))
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertIn("suppressed", done.stdout)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_allow_match_is_an_option_of_neither_script(self):
        repo = self.source()
        before = self.refs(repo)
        done = self.build(repo, "--allow-match=.*")
        self.assertRefused(repo, done, 2, before, "allow-match")
        done = self.run_tool(SCAN, "--repo", str(repo.dir), "--allow-match=.*")
        self.assertEqual(done.returncode, 2)
        self.assertIn("allow-match", done.stderr)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_bad_input_is_refused_before_anything_is_built(self):
        repo = self.source()
        before = self.refs(repo)
        cases = [
            (dict(source="no-such-ref"), "source"),
            (dict(target="bad..name"), "branch name"),
            (dict(target="-x"), "target"),
            (dict(name=""), "name"),
            (dict(name="Has <angle>"), "name"),
            (dict(name="Two\nLines"), "name"),
            (dict(email="not-an-email"), "email"),
            (dict(email="a b" + "@" + "c.org"), "email"),
            (dict(message=""), "message"),
            (dict(patterns=self.tmp / "absent.txt"), "patterns"),
            (dict(patterns=self.outside("empty.txt", "# nothing\n")), "no terms"),
        ]
        for kwargs, word in cases:
            with self.subTest(kwargs):
                done = self.build(repo, **kwargs)
                self.assertRefused(repo, done, 2, before, word)
        done = self.build(repo, "--date", "yesterday")
        self.assertEqual(done.returncode, 2)
        inside = repo.dir / "patterns.txt"
        inside.write_text(PATTERNS, encoding="utf-8")
        repo.commit("add patterns by mistake")
        before = self.refs(repo)
        done = self.build(repo, patterns=inside)
        self.assertRefused(repo, done, 2, before, "inside the repository")

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_repository_that_is_not_one_is_a_usage_error(self):
        done = self.run_tool(HISTORY, "--repo", str(self.tmp), "--source", "main", "--target", "x", "--name", NAME,
                             "--email", EMAIL, "--patterns-file", str(self.patterns), "--message", MESSAGE)
        self.assertEqual(done.returncode, 2)
        done = self.run_tool(HISTORY, "--nonsense")
        self.assertEqual(done.returncode, 2)


if __name__ == "__main__":
    unittest.main()
