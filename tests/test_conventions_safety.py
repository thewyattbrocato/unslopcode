"""conventions.py must read a repository without running its programs, fetching, writing, or reading what it must not.

Each test builds a real repository (or clone), runs the real script and checks what happened on disk, in the
patch text git handed over, or in the output. Where a program or a fetch would be the failure, the test plants
a marker or hashes the object store.

# Assisted-by: Claude Code (agent worker), approved by the project owner
"""
import datetime
import os
import subprocess
import unittest
from pathlib import Path

from convrepo import EPOCH, QUIET_GIT, ConventionCase, GitShim, module, run_conventions, tree_hashes

FN = "py-conv-function-case-001"
PROGRAM_KEYS = (
    "gpg.program", "gpg.openpgp.program", "gpg.ssh.program", "gpg.x509.program", "core.fsmonitor", "diff.external",
    "core.pager", "core.sshCommand", "core.editor", "diff.spy.textconv", "diff.spy.command",
)


class RepositoryConfig(ConventionCase):
    def setUp(self):
        self.marks = self.tmp()

    def marker_program(self, name: str) -> Path:
        """An executable that records that it ran, in a directory outside the repository."""
        program = self.marks / f"{name}.sh"
        program.write_text(f"#!/bin/sh\necho ran >> '{self.marks / (name + '.ran')}'\nexit 1\n")
        program.chmod(0o755)
        return program

    def ran(self) -> list:
        return sorted(p.name for p in self.marks.glob("*.ran"))

    def sign_head(self, repo) -> None:
        """Rewrite the newest commit so that it carries a (fake) `gpgsig` header, as a signed commit does."""
        text = repo.git("cat-file", "commit", "HEAD")
        head, body = text.split("\n\n", 1)
        signature = "gpgsig -----BEGIN PGP SIGNATURE-----\n \n AAAAAAAA\n -----END PGP SIGNATURE-----"
        signed = subprocess.run(["git", *QUIET_GIT, "-C", str(repo.dir), "hash-object", "-t", "commit", "-w", "--stdin"],
                                input=f"{head}\n{signature}\n\n{body}", capture_output=True, text=True, check=True).stdout.strip()
        repo.git("update-ref", "HEAD", signed)
        self.assertIn("gpgsig", repo.git("cat-file", "commit", "HEAD"))

    def test_a_program_named_in_the_repository_config_never_runs(self):
        repo = self.repo()
        repo.commit("ann", {".gitattributes": "*.py diff=spy\n", "a/m1.py": module(6, 0, "a")})
        for index in range(3):
            repo.commit("bo" if index % 2 else "ann", {f"a/n{index}.py": module(6, 0, f"n{index}")})
        self.sign_head(repo)
        repo.git("config", "log.showSignature", "true")
        for key in PROGRAM_KEYS:
            repo.git("config", key, str(self.marker_program(key.replace(".", "_"))))
        data = self.conv(repo.dir)
        self.assertEqual(self.ran(), [])
        self.assertEqual(self.practice(data, FN)["sites"]["total"], 24)
        self.assertEqual(data["history"]["commits_scanned"], 4)

    def test_a_config_in_a_user_scope_include_is_not_run_either(self):
        repo = self.repo()
        for index in range(3):
            repo.commit("ann", {f"a/n{index}.py": module(6, 0, f"n{index}")})
        self.sign_head(repo)
        include = self.tmp() / "extra.config"
        include.write_text(f"[log]\n\tshowSignature = true\n[gpg]\n\tprogram = {self.marker_program('included')}\n")
        repo.git("config", "include.path", str(include))
        self.conv(repo.dir)
        self.assertEqual(self.ran(), [])

    def test_a_signature_checker_named_in_the_config_does_not_run_even_when_a_caller_asks_for_signatures(self):
        import _safegit
        repo = self.repo()
        repo.commit("ann", {"a/m1.py": module(3, 0, "a")})
        self.sign_head(repo)
        for key in ("gpg.program", "gpg.openpgp.program", "gpg.x509.program", "gpg.ssh.program"):
            repo.git("config", key, str(self.marker_program(key.replace(".", "_"))))
        done = _safegit.run(str(repo.dir), "log", "--show-signature", "-1")
        self.assertEqual(done.code, 0)
        self.assertEqual(self.ran(), [])

    def test_a_fetch_started_through_the_helper_is_refused_and_leaves_the_object_store_alone(self):
        import _safegit
        source = self.repo("source")
        source.commit("ann", {"a/m1.py": module(3, 0, "a")})
        mine = self.repo("mine")
        mine.commit("bo", {"a/m2.py": module(3, 0, "b")})
        stored = lambda: (tree_hashes(mine.dir / ".git" / "objects"), tree_hashes(mine.dir / ".git" / "refs"))  # noqa: E731
        before = stored()
        done = _safegit.run(str(mine.dir), "fetch", f"file://{source.dir}", "HEAD")
        self.assertNotEqual(done.code, 0)
        self.assertIn("not allowed", done.err)
        self.assertEqual(stored(), before)


class PartialClone(ConventionCase):
    def origin(self):
        origin = self.repo("origin")
        origin.git("config", "uploadpack.allowFilter", "true")
        origin.git("config", "uploadpack.allowAnySHA1InWant", "true")
        for index in range(12):
            # a file rewritten in every commit: its 11 older versions are blobs that a blobless clone does not hold
            origin.commit("ann" if index % 2 else "bo", {f"a/m{index}.py": module(3, 0, f"m{index}"), "a/log.py": f"n = {index}\n"})
        return origin

    def missing_blob(self, origin, target: Path) -> bool:
        """Whether an older version of the rewritten file is absent from the clone, asked with fetching switched off."""
        older = origin.git("rev-parse", "HEAD~6:a/log.py").strip()
        asked = subprocess.run(["git", "-C", str(target), "cat-file", "-e", older], capture_output=True,
                               env=dict(os.environ, GIT_NO_LAZY_FETCH="1"))
        return asked.returncode != 0

    def clone(self, origin, kind: str) -> Path:
        target = self.tmp() / f"clone-{kind.replace(':', '-')}"
        subprocess.run(["git", *QUIET_GIT, "clone", "-q", "--no-local", f"--filter={kind}", f"file://{origin.dir}", str(target)],
                       check=True, capture_output=True)
        return target

    def test_a_partial_clone_is_neither_fetched_into_nor_written(self):
        origin = self.origin()
        for kind in ("blob:none", "tree:0"):
            target = self.clone(origin, kind)
            self.assertTrue(self.missing_blob(origin, target), f"{kind}: the fixture must lack older blobs")
            before = tree_hashes(target / ".git")
            data = self.conv(target)
            self.assertEqual(tree_hashes(target / ".git"), before, kind)
            self.assertFalse(data["history"]["available"], kind)
            self.assertIn("partial clone", data["history"]["note"], kind)
            result = self.practice(data, FN)
            self.assertEqual(result["sites"]["total"], 36, kind)
            self.assertFalse(result["proposed"], kind)
            self.assertIn("partial clone", result["reason"], kind)

    def test_every_git_call_is_told_not_to_fetch_missing_objects(self):
        repo = self.repo()
        for index in range(3):
            repo.commit("ann", {f"a/m{index}.py": module(3, 0, f"m{index}")})
        shim = GitShim(self.tmp() / "shim")
        self.conv(repo.dir, env=shim.env)
        calls = shim.calls()
        self.assertTrue(any("log" in call["args"] for call in calls))
        self.assertEqual({call["no_lazy_fetch"] for call in calls}, {"1"})


class NotARepository(ConventionCase):
    def test_a_repository_git_refuses_to_read_is_not_called_absent(self):
        repo = self.repo()
        for index in range(3):
            repo.commit("ann", {f"a/m{index}.py": module(6, 0, f"m{index}")})
        code, data, error = run_conventions(repo.dir, env={"GIT_TEST_ASSUME_DIFFERENT_OWNER": "1"})
        if code != 0 or not data:
            self.skipTest("this git does not honour GIT_TEST_ASSUME_DIFFERENT_OWNER, so it cannot be made to refuse the repository")
        if data["history"]["available"]:
            self.skipTest("this git read the repository anyway (a safe.directory setting can allow it), so it cannot be made to refuse it")
        self.assertIn("could not read", data["history"]["note"])
        self.assertNotIn("no git repository", data["history"]["note"])


class ByteCaps(ConventionCase):
    def test_the_byte_cap_holds_for_one_enormous_line(self):
        repo = self.repo()
        repo.commit("ann", {"app/a.py": module(2, 0, "a")})
        repo.commit("bo", {"app/big.py": "x = '" + "a" * 3_000_000 + "'\n"})
        data = self.conv(repo.dir, "--max-bytes", "100000")
        history = data["history"]
        self.assertEqual(history["stopped_by"], "bytes")
        self.assertLessEqual(history["bytes_scanned"], 100000 + 65536)

    def test_sensitive_vendored_and_data_files_are_never_handed_to_the_script(self):
        repo = self.repo()
        for index in range(12):
            repo.commit("ann" if index % 2 else "bo", {
                f"app/m{index}.py": module(3, 0, f"m{index}"),
                ".env": f"API_KEY=hunter2-not-a-real-key-{index}\n",
                "deploy/server.pem": f"PRIVATE-KEY-MARKER {index}\n",
                "config/secrets.json": f'{{"token": "SECRET-JSON-MARKER {index}"}}\n',
                "package-lock.json": f'{{"lockfile": "LOCK-MARKER {index}"}}\n',
                "node_modules/pkg/v.py": f"def vendored_marker_{index}():\n    pass\n",
                "dist/out.js": f"var BUILT_MARKER_{index} = 1;\n",
            })
        shim = GitShim(self.tmp() / "shim")
        data = self.conv(repo.dir, env=shim.env)
        patches = shim.patch_text()
        self.assertIn(b"def m3_item_0", patches)
        for marker in (b"hunter2", b"PRIVATE-KEY-MARKER", b"SECRET-JSON-MARKER", b"LOCK-MARKER", b"vendored_marker_", b"BUILT_MARKER_"):
            self.assertNotIn(marker, patches)
        self.assertEqual(data["history"]["commits_scanned"], 12)
        self.assertEqual(self.practice(data, FN)["sites"]["total"], 36)

    def test_lock_files_in_every_commit_do_not_use_up_the_byte_cap(self):
        repo = self.repo()
        for index in range(30):
            repo.commit("ann" if index % 2 else "bo", {
                f"app/m{index}.py": module(3, 0, f"m{index}"),
                "package-lock.json": "".join(f'  "dep-{n}-{index}": "1.0.{index}",\n' for n in range(4000)),
            })
        data = self.conv(repo.dir, "--max-bytes", "600000")
        self.assertEqual(data["history"]["commits_scanned"], 30)
        self.assertIsNone(data["history"]["stopped_by"])

    def test_the_time_cap_stops_a_stalled_git_and_says_so(self):
        repo = self.repo()
        for index in range(4):
            repo.commit("ann" if index % 2 else "bo", {f"a/m{index}.py": module(3, 0, f"m{index}")})
        shim = GitShim(self.tmp() / "shim", sleep=5)
        code, data, error = run_conventions(repo.dir, "--timeout", "0.5", env=shim.env)
        self.assertEqual(code, 0, error)
        self.assertEqual(data["history"]["stopped_by"], "time")
        self.assertEqual(data["history"]["commits_scanned"], 0)
        self.assertEqual(self.practice(data, FN)["sites"]["total"], 12)


class Scope(ConventionCase):
    def build(self):
        repo = self.repo()
        for index in range(4):
            repo.commit("ann" if index % 2 else "bo", {f"app/m{index}.py": module(4, 0, f"a{index}"), f"other/o{index}.py": module(2, 1, f"o{index}")})
        return repo

    def test_every_spelling_of_a_directory_measures_the_same_thing(self):
        repo = self.build()
        expected = self.conv(repo.dir, "--scope", "app")
        self.assertEqual(self.practice(expected, FN)["sites"]["total"], 16)
        self.assertEqual(expected["history"]["commits_scanned"], 4)
        for spelling in ("app/", "./app", "app/.", "app/../app", "./app/"):
            data = self.conv(repo.dir, "--scope", spelling)
            result = self.practice(data, FN)
            self.assertEqual(result["sites"], self.practice(expected, FN)["sites"], spelling)
            self.assertEqual(data["history"]["commits_scanned"], 4, spelling)
            self.assertEqual(result["authors"], self.practice(expected, FN)["authors"], spelling)

    def test_a_single_file_is_a_scope(self):
        repo = self.build()
        data = self.conv(repo.dir, "--scope", "app/m1.py")
        self.assertEqual(self.practice(data, FN)["sites"]["total"], 4)
        self.assertEqual(data["history"]["commits_scanned"], 1)

    def test_a_directory_whose_name_holds_glob_characters_is_read_literally(self):
        repo = self.repo()
        for index in range(3):
            repo.commit("ann", {f"we[ird]*dir/m{index}.py": module(4, 0, f"a{index}"), f"weirddir/x{index}.py": module(1, 0, f"x{index}")})
        data = self.conv(repo.dir, "--scope", "we[ird]*dir")
        self.assertEqual(self.practice(data, FN)["sites"]["total"], 12)
        self.assertEqual(data["history"]["commits_scanned"], 3)
        self.assertEqual(self.practice(data, FN)["trend"]["newer"]["sites"] + self.practice(data, FN)["trend"]["older"]["sites"], 8)


class Untracked(ConventionCase):
    def test_a_new_repository_with_unstaged_files_is_measured_from_the_files(self):
        repo = self.repo()
        repo.write({f"a/m{i}.py": module(4, 0, f"m{i}") for i in range(3)})
        data = self.conv(repo.dir)
        result = self.practice(data, FN)
        self.assertEqual(result["sites"]["total"], 12)
        self.assertFalse(data["history"]["available"])
        self.assertIn("no commits", data["history"]["note"])
        self.assertFalse(result["proposed"])

    def test_untracked_files_are_counted_aside_so_that_no_sites_is_not_misread(self):
        repo = self.repo()
        repo.commit("ann", {"README.md": "hello\n"})
        repo.write({f"a/m{i}.py": module(4, 0, f"m{i}") for i in range(3)})
        data = self.conv(repo.dir)
        self.assertEqual(data["scan"]["untracked_not_counted"], 3)
        result = self.practice(data, FN)
        self.assertEqual(result["verdict"], "no-sites")
        self.assertIn("3 untracked", result["reason"])
        clean = self.repo("clean")
        clean.commit("ann", {"README.md": "hello\n"})
        self.assertEqual(self.conv(clean.dir)["scan"]["untracked_not_counted"], 0)

    def test_an_ignored_file_is_not_an_untracked_file(self):
        repo = self.repo()
        repo.commit("ann", {".gitignore": "build/\n", "README.md": "hello\n"})
        repo.write({"build/out.py": module(4, 0, "o")})
        self.assertEqual(self.conv(repo.dir)["scan"]["untracked_not_counted"], 0)


class Dates(ConventionCase):
    def commit_dated(self, repo, stamp: int, files) -> None:
        repo.write(files)
        repo.git("add", "-A")
        tree = repo.git("write-tree").strip()
        parent = repo.git("rev-parse", "HEAD").strip()
        text = (f"tree {tree}\nparent {parent}\nauthor Far <far@example.test> {stamp} +0000\n"
                f"committer Far <far@example.test> {stamp} +0000\n\nlater\n")
        sha = subprocess.run(["git", *QUIET_GIT, "-C", str(repo.dir), "hash-object", "-t", "commit", "--literally", "-w", "--stdin"],
                             input=text, capture_output=True, text=True, check=True).stdout.strip()
        repo.git("update-ref", "HEAD", sha)

    def test_a_commit_dated_beyond_year_9999_does_not_end_the_run(self):
        repo = self.repo()
        for index in range(3):
            repo.commit("ann" if index % 2 else "bo", {f"a/m{index}.py": module(4, 0, f"m{index}")})
        newest_real = datetime.datetime.fromtimestamp(EPOCH + 3 * 3600, datetime.timezone.utc).strftime("%Y-%m-%d")
        self.commit_dated(repo, 253402300800, {"a/far.py": module(4, 0, "far")})
        self.commit_dated(repo, 9999999999999, {"a/farther.py": module(4, 0, "farther")})
        data = self.conv(repo.dir)
        self.assertEqual(data["history"]["commits_scanned"], 5)
        self.assertEqual(data["history"]["newest"], newest_real)
        self.assertEqual(self.practice(data, FN)["sites"]["total"], 20)


class Options(ConventionCase):
    def test_a_timeout_that_is_not_a_positive_number_is_refused(self):
        repo = self.repo()
        repo.commit("ann", {"a/m.py": module(2, 0)})
        for value in ("-5", "0", "nan", "inf", "-inf"):
            code, _, error = run_conventions(repo.dir, "--timeout", value)
            self.assertEqual(code, 2, value)
            self.assertNotIn("Traceback", error, value)
            self.assertIn("--timeout", error, value)


if __name__ == "__main__":
    unittest.main()
