"""Which patches conventions.py asks git for: fixture and generated-by-name files are left out, so their text never passes
through the process and never uses up the byte cap.

The oracle is the patch text git actually handed over, kept by a `git` shim on PATH, and the commit counts planted below.

# Assisted-by: Claude Code (agent worker), approved by the project owner
"""
import unittest

from convrepo import ConventionCase, GitShim, module

FN = "py-conv-function-case-001"


class PatchesAskedOfGit(ConventionCase):
    def test_fixture_and_generated_by_name_files_are_not_read_from_git(self):
        repo = self.repo()
        for index in range(4):
            repo.commit("ann" if index % 2 else "bo", {
                f"app/m{index}.py": module(3, 0, f"m{index}"),
                "fixtures/f.py": f"def FIXTURE_MARKER_{index}():\n    pass\n",
                "testdata/t.py": f"def TESTDATA_MARKER_{index}():\n    pass\n",
                "app/__snapshots__/s.py": f"def SNAPSHOT_MARKER_{index}():\n    pass\n",
                "static/app.min.js": f"var MINIFIED_MARKER_{index} = 1;\n",
                "api/svc_pb2.py": f"def PB2_MARKER_{index}():\n    pass\n",
                "api/svc_pb2_grpc.py": f"def PB2GRPC_MARKER_{index}():\n    pass\n",
                "gen/model.generated.py": f"def GENERATED_PY_MARKER_{index}():\n    pass\n",
                "gen/model.generated.ts": f"export const GENERATED_TS_MARKER_{index} = 1;\n",
            })
        shim = GitShim(self.tmp() / "shim")
        data = self.conv(repo.dir, env=shim.env)
        patches = shim.patch_text()
        self.assertIn(b"def m3_item_0", patches)
        for marker in (b"FIXTURE_MARKER_", b"TESTDATA_MARKER_", b"SNAPSHOT_MARKER_", b"MINIFIED_MARKER_", b"PB2_MARKER_",
                       b"PB2GRPC_MARKER_", b"GENERATED_PY_MARKER_", b"GENERATED_TS_MARKER_"):
            self.assertNotIn(marker, patches)
        self.assertEqual(data["history"]["commits_scanned"], 4)
        self.assertEqual(self.practice(data, FN)["sites"]["total"], 12)

    def test_a_file_that_only_looks_generated_in_part_of_its_name_is_still_read(self):
        repo = self.repo()
        for index in range(3):
            repo.commit("ann", {
                f"app/m{index}.py": module(3, 0, f"m{index}"),
                "app/min_value.py": f"def KEPT_MIN_MARKER_{index}():\n    pass\n",
                "app/generated_notes.py": f"def KEPT_GENERATED_MARKER_{index}():\n    pass\n",
                "app/fixtures_helper.py": f"def KEPT_FIXTURES_MARKER_{index}():\n    pass\n",
            })
        shim = GitShim(self.tmp() / "shim")
        self.conv(repo.dir, env=shim.env)
        patches = shim.patch_text()
        for marker in (b"KEPT_MIN_MARKER_", b"KEPT_GENERATED_MARKER_", b"KEPT_FIXTURES_MARKER_"):
            self.assertIn(marker, patches)

    def test_minified_and_generated_files_in_every_commit_do_not_use_up_the_byte_cap(self):
        repo = self.repo()
        for index in range(30):
            wide = f"var m{index} = '" + chr(97 + index % 26) * 150_000 + "';\n"
            repo.commit("ann" if index % 2 else "bo", {
                f"app/m{index}.py": module(3, 0, f"m{index}"),
                "static/app.min.js": wide,
                "api/svc_pb2.py": f"DESCRIPTOR = '{'x' * 150_000}{index}'\n",
            })
        data = self.conv(repo.dir, "--max-bytes", "2000000")
        self.assertEqual(data["history"]["commits_scanned"], 30)
        self.assertIsNone(data["history"]["stopped_by"])
        self.assertLess(data["history"]["bytes_scanned"], 2_000_000)


class AttributesOutsideTheScope(ConventionCase):
    def test_a_gitattributes_above_the_scope_still_keeps_generated_files_out(self):
        """The oracle is the planted count: ten commits add 3 snake defs each under src (30 sites, 2 authors);
        four src/gen files marked linguist-generated in the root .gitattributes hold 20 more defs that must never count."""
        repo = self.repo()
        gen = {f"src/gen/g{i}.py": module(5, 0, f"g{i}") for i in range(4)}
        repo.commit("ann", {".gitattributes": "src/gen/** linguist-generated\n", **gen})
        for index in range(10):
            repo.commit("ann" if index % 2 else "bo", {f"src/m{index}.py": module(3, 0, f"m{index}")})
        plain = self.practice(self.conv(repo.dir), FN)
        scoped = self.practice(self.conv(repo.dir, "--scope", "src"), FN)
        for found in (plain, scoped):
            self.assertEqual(found["sites"]["total"], 30)
            self.assertEqual(found["authors"]["following"], 2)
            self.assertEqual(found["authors"]["practice_commits"], 10)


if __name__ == "__main__":
    unittest.main()
