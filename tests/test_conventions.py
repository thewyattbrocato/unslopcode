"""conventions.py on real git repositories: counts, samples, author spread, trend and the proposal rule.

Every expected number is computed by the test from what it wrote into the fixture, not read from the script.

# Assisted-by: Claude Code (agent worker), approved by the project owner
"""
import datetime
import json
import re
import subprocess
import sys
import unittest

from convrepo import CONVENTIONS, EPOCH, QUIET_GIT, ConventionCase, GitShim, camel_defs, copy_without_git, module, run_conventions, snake_defs, tree_hashes

FN = "py-conv-function-case-001"
SNAKE_DEF = re.compile(r"^\s*def [a-z]+(_[a-z0-9]+)+\(")
CAMEL_DEF = re.compile(r"^\s*def [a-z]+[a-z0-9]*[A-Z]\w*\(")


class TreeCounts(ConventionCase):
    def build(self):
        repo = self.repo()
        repo.commit("alder", {"app/a.py": module(5, 1, "a"), "node_modules/pkg/v.py": module(50, 0, "v")})
        repo.commit("birch", {"app/b.py": module(7, 0, "b"), "tests/test_x.py": camel_defs(9, "t")})
        repo.commit("cedar", {"lib/c.py": module(4, 1, "c"), "gen/g.py": "# @generated\n" + module(20, 0, "g")})
        return repo

    def test_sites_files_and_share_match_what_the_fixture_holds(self):
        data = self.conv(self.build().dir)
        result = self.practice(data, FN)
        # 16 snake and 2 camel defs outside vendored, test and generated files
        self.assertEqual(result["verdict"], "consistent")
        self.assertEqual(result["practice"], "snake_case")
        self.assertEqual(result["sites"], {"total": 18, "follow": 16, "break": 2, "files_follow": 3, "files_break": 2})
        self.assertEqual(result["share_percent"], 89)
        self.assertEqual(data["scan"]["not_read"], {"generated_by_header": 1})

    def test_sample_sites_are_real_lines_one_per_file(self):
        repo = self.build()
        result = self.practice(self.conv(repo.dir), FN)
        for kind, pattern in (("follow", SNAKE_DEF), ("break", CAMEL_DEF)):
            samples = result["samples"][kind]
            self.assertTrue(samples)
            for site in samples:
                line = (repo.dir / site["file"]).read_text().split("\n")[site["line"] - 1]
                self.assertRegex(line, pattern, site)
        self.assertEqual(len({s["file"] for s in result["samples"]["follow"]}), 3)

    def test_a_scope_limits_what_is_counted(self):
        repo = self.build()
        result = self.practice(self.conv(repo.dir, "--scope", "app"), FN)
        self.assertEqual(result["sites"]["total"], 13)
        self.assertEqual(result["sites"]["files_follow"], 2)
        # only the two commits that touched app/ are history here
        data = self.conv(repo.dir, "--scope", "app")
        self.assertEqual(data["history"]["commits_scanned"], 2)
        self.assertEqual(self.practice(data, FN)["authors"], {"following": 2, "breaking": 1, "in_window": 2, "substantial": 2, "practice_commits": 2})

    def test_values_are_counted_by_the_name_a_line_binds(self):
        repo = self.repo()
        body = "try:\n    run()\nexcept ValueError as exc:\n    log(exc)\n"
        for index, author in enumerate(["alder", "birch"] * 6):
            repo.commit(author, {f"m{index}.py": body})
        repo.commit("alder", {"x.py": "try:\n    run()\nexcept (A, B) as e:\n    pass\nexcept Exception:\n    pass\n"})
        result = self.practice(self.conv(repo.dir), "py-conv-exception-name-001")
        self.assertEqual([(v["name"], v["sites"]) for v in result["variants"]], [("exc", 12), ("e", 1)])
        self.assertEqual(result["sites"]["break"], 1)

    def test_import_style_counts_only_the_project_own_modules(self):
        repo = self.repo()
        for index in range(6):
            repo.commit("alder" if index % 2 else "birch", {
                f"pkg/m{index}.py": "from .core import x\nfrom os import path\nfrom pkg.core import y\n" if index < 1
                else "from .core import x\nfrom os import path\nimport json\n",
            })
        repo.commit("alder", {"pkg/core.py": "from .m1 import a\nfrom .m2 import b\nfrom .m3 import c\nfrom .m4 import d\n"})
        result = self.practice(self.conv(repo.dir), "py-conv-import-style-001")
        by_name = {v["name"]: v["sites"] for v in result["variants"]}
        self.assertEqual(by_name, {"relative imports": 10, "absolute imports": 1})

    def test_test_file_names_and_placement(self):
        repo = self.repo()
        files = {f"tests/test_{i:02d}.py": "x = 1\n" for i in range(10)}
        files.update({"tests/api_test.py": "x = 1\n", "tests/conftest.py": "x = 1\n", "tests/__init__.py": "", "tests/helpers.py": "x = 1\n",
                      "pkg/tests/test_p.py": "x = 1\n"})
        repo.commit("alder", files)
        repo.commit("birch", {"pkg/tests/test_q.py": "x = 1\n"})
        data = self.conv(repo.dir)
        names = self.practice(data, "py-conv-test-names-001")
        self.assertEqual(names["sites"], {"total": 13, "follow": 12, "break": 1, "files_follow": 12, "files_break": 1})
        place = self.practice(data, "py-conv-test-placement-001")
        by_name = {v["name"]: v["sites"] for v in place["variants"]}
        self.assertEqual(by_name, {"top-level tests directory": 11, "tests directory inside a package": 2, "next to the code": 0})

    def test_typescript_practices(self):
        repo = self.repo()
        for index in range(12):
            quote = '"' if index == 0 else "'"
            catch = "e" if index < 2 else "err"
            repo.commit("alder" if index % 2 else "birch", {
                f"src/user-thing-{index}.ts": f"import a from {quote}x{quote};\ntry {{ go(); }} catch ({catch}) {{ log({catch}); }}\n",
                f"src/user-thing-{index}.test.ts" if index else "src/user-thing-0.spec.ts": "it('x', () => {});\n",
            })
        data = self.conv(repo.dir)
        quotes = {v["name"]: v["sites"] for v in self.practice(data, "ts-conv-import-quotes-001")["variants"]}
        self.assertEqual(quotes, {"single quotes": 11, "double quotes": 1})
        catches = {v["name"]: v["sites"] for v in self.practice(data, "ts-conv-catch-name-001")["variants"]}
        self.assertEqual(catches, {"err": 10, "e": 2})
        suffix = {v["name"]: v["sites"] for v in self.practice(data, "ts-conv-test-names-001")["variants"]}
        self.assertEqual(suffix, {".test suffix": 11, ".spec suffix": 1})
        files = self.practice(data, "ts-conv-file-names-001")
        self.assertEqual(files["practice"], "kebab-case")
        self.assertEqual(files["sites"]["follow"], 12)


class AuthorSpread(ConventionCase):
    def test_authors_are_counted_once_each_and_never_named(self):
        repo = self.repo()
        for index in range(6):
            repo.commit("alder", {f"a/m{index}.py": module(2, 0, f"a{index}")})
        repo.commit("birch", {"b/m.py": module(2, 0, "b")})
        repo.commit("cedar", {"c/m.py": module(1, 1, "c")})
        result = subprocess.run([sys.executable, "-B", str(CONVENTIONS), str(repo.dir)], capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        for secret in ("alder", "birch", "cedar", "Alder", "example.test"):
            self.assertNotIn(secret, result.stdout)
        practice = [p for p in json.loads(result.stdout)["practices"] if p["id"] == FN][0]
        # alder added 12 sites, birch 2 and cedar 1: three authors follow it, one of them with three or more sites
        self.assertEqual(practice["authors"], {"following": 3, "breaking": 1, "in_window": 3, "substantial": 1, "practice_commits": 6})

    def test_one_person_with_two_names_but_one_email_is_one_author(self):
        repo = self.repo()
        repo.commit("alder", {"a/m1.py": module(6, 0, "a")}, name="Alder One")
        repo.commit("alder", {"a/m2.py": module(6, 0, "b")}, name="Alder Two")
        repo.commit("alder", {"a/m3.py": module(6, 0, "c")}, name="Alder Three")
        practice = self.practice(self.conv(repo.dir), FN)
        self.assertEqual(practice["authors"]["following"], 1)
        self.assertFalse(practice["proposed"])


    def test_a_commit_that_only_deletes_is_a_commit_but_adds_no_site(self):
        repo = self.repo()
        for index in range(4):
            repo.commit("alder" if index % 2 else "birch", {f"a/m{index}.py": module(4, 0, f"m{index}")})
        repo.commit("dune", {"a/m0.py": None})
        data = self.conv(repo.dir)
        self.assertEqual(data["history"]["commits_scanned"], 5)
        # birch's first file was deleted by dune, so only birch's second commit and alder's two carry the practice
        self.assertEqual(self.practice(data, FN)["authors"], {"following": 2, "breaking": 0, "in_window": 3, "substantial": 2, "practice_commits": 3})

    def test_a_merge_commit_is_not_a_commit_and_its_author_is_not_counted(self):
        repo = self.repo()
        repo.commit("alder", {"a/base.py": module(6, 0, "base")})
        main = repo.git("rev-parse", "--abbrev-ref", "HEAD").strip()
        repo.git("checkout", "-q", "-b", "feature")
        repo.commit("birch", {"a/feature.py": module(6, 0, "feature")})
        repo.git("checkout", "-q", main)
        repo.commit("alder", {"a/main.py": module(6, 0, "main")})
        repo.merge("cedar", "feature")
        data = self.conv(repo.dir)
        self.assertEqual(data["history"]["commits_scanned"], 3)
        self.assertEqual(data["history"]["authors_in_window"], 2)
        self.assertEqual(self.practice(data, FN)["authors"], {"following": 2, "breaking": 0, "in_window": 2, "substantial": 2, "practice_commits": 3})


class Trend(ConventionCase):
    def test_a_rising_share_is_rising_with_the_exact_shares(self):
        repo = self.two_author_repo(older=(3, 1), newer=(6, 0))
        practice = self.practice(self.conv(repo.dir), FN)
        self.assertEqual(practice["trend"]["direction"], "rising")
        self.assertEqual(practice["trend"]["older"], {"commits": 5, "sites": 20, "followers": 15, "percent": 75})
        self.assertEqual(practice["trend"]["newer"], {"commits": 5, "sites": 30, "followers": 30, "percent": 100})
        self.assertTrue(practice["proposed"])
        self.assertEqual(practice["corroboration"]["level"], "strong")

    def test_a_falling_share_is_falling_and_is_not_proposed(self):
        repo = self.two_author_repo(older=(6, 0), newer=(3, 1))
        data = self.conv(repo.dir)
        practice = self.practice(data, FN)
        self.assertEqual(practice["verdict"], "consistent")
        self.assertEqual(practice["trend"]["direction"], "falling")
        self.assertEqual((practice["trend"]["older"]["percent"], practice["trend"]["newer"]["percent"]), (100, 75))
        self.assertFalse(practice["proposed"])
        self.assertIn("fell from 100% to 75%", practice["reason"])
        self.assertEqual(data["proposals"], [])

    def test_an_unchanged_share_is_steady(self):
        repo = self.two_author_repo(older=(4, 0), newer=(4, 0))
        practice = self.practice(self.conv(repo.dir), FN)
        self.assertEqual(practice["trend"]["direction"], "steady")
        self.assertTrue(practice["proposed"])

    def test_a_share_that_moves_less_than_ten_points_is_steady(self):
        repo = self.two_author_repo(older=(9, 1), newer=(19, 1))  # 90% then 95%
        practice = self.practice(self.conv(repo.dir), FN)
        self.assertEqual(practice["trend"]["direction"], "steady")

    def test_too_few_added_sites_in_a_half_leave_the_trend_unknown_but_not_the_proposal(self):
        repo = self.repo()
        for index in range(6):  # six commits add 3 defs each, alternating authors; the six newest add no def
            repo.commit("ann" if index % 2 else "bo", {f"a/x{index}.py": module(3, 0, f"x{index}")})
        for index in range(6):
            repo.commit("ann" if index % 2 else "bo", {"a/note.py": f"n = {index}\n"})
        practice = self.practice(self.conv(repo.dir), FN)
        self.assertEqual(practice["sites"]["total"], 18)
        # twelve commits touch Python files: the six newest add no def, the six earliest add all eighteen sites
        self.assertEqual(practice["trend"]["direction"], "unknown")
        self.assertEqual((practice["trend"]["newer"]["sites"], practice["trend"]["older"]["sites"]), (0, 18))
        self.assertTrue(practice["proposed"])
        self.assertEqual(practice["corroboration"]["level"], "thin")

    def test_a_changed_line_counts_as_added_in_its_new_form(self):
        repo = self.two_author_repo(older=(5, 0), newer=(5, 0))
        before = (repo.dir / "app/mod0.py").read_text()
        repo.commit("bo", {"app/mod0.py": before.replace("def m0_item_0", "def m0Item0")})
        practice = self.practice(self.conv(repo.dir), FN)
        self.assertEqual(practice["sites"]["break"], 1)
        self.assertEqual(practice["authors"]["breaking"], 1)


class Proposal(ConventionCase):
    def test_a_consistent_practice_with_two_authors_is_proposed(self):
        data = self.conv(self.two_author_repo(older=(3, 0), newer=(3, 0)).dir)
        self.assertIn(FN, data["proposals"])
        self.assertTrue(self.practice(data, FN)["proposed"])

    def test_one_author_is_not_enough_and_says_so(self):
        repo = self.repo()
        for index in range(11):
            repo.commit("alder", {f"a/m{index}.py": module(4, 0, f"a{index}")})
        practice = self.practice(self.conv(repo.dir), FN)
        self.assertEqual(practice["verdict"], "consistent")
        self.assertFalse(practice["proposed"])
        self.assertIn("1 author", practice["reason"])
        self.assertEqual(practice["corroboration"]["level"], "none")

    def test_too_few_sites_is_said_and_not_proposed(self):
        repo = self.repo()
        for index, author in enumerate(["alder", "birch", "alder"]):
            repo.commit(author, {f"a/m{index}.py": module(3, 0, f"a{index}")})
        practice = self.practice(self.conv(repo.dir), FN)
        self.assertEqual((practice["verdict"], practice["proposed"]), ("too-few-sites", False))
        self.assertIn("only 9 sites", practice["reason"])

    def test_sites_in_too_few_files_is_said(self):
        repo = self.repo()
        repo.commit("alder", {"a/m.py": module(14, 0)})
        repo.commit("birch", {"a/n.py": module(1, 0, "n")})
        practice = self.practice(self.conv(repo.dir), FN)
        self.assertEqual((practice["verdict"], practice["proposed"]), ("too-few-files", False))

    def test_a_split_practice_is_not_proposed(self):
        repo = self.repo()
        for index in range(4):
            repo.commit("alder" if index % 2 else "birch", {f"a/m{index}.py": module(3, 3, f"a{index}")})
        practice = self.practice(self.conv(repo.dir), FN)
        self.assertEqual((practice["verdict"], practice["proposed"]), ("split", False))
        self.assertEqual(practice["share_percent"], 50)

    def test_a_tie_names_the_same_way_whatever_order_the_files_come_in(self):
        # every file holds 3 snake_case and 3 camelCase defs: an exact tie. What differs between the runs is the order of
        # the defs inside each file, and the order in which the files (and so the sites) are committed and listed.
        names = set()
        for snake_first, reverse_files in ((True, False), (False, False), (True, True), (False, True)):
            repo = self.repo()
            for index in (reversed(range(4)) if reverse_files else range(4)):
                snake, camel = snake_defs(3, f"a{index}"), camel_defs(3, f"a{index}")
                repo.commit("alder" if index % 2 else "birch", {f"a/m{index}.py": snake + camel if snake_first else camel + snake})
            practice = self.practice(self.conv(repo.dir), FN)
            self.assertEqual((practice["sites"]["follow"], practice["sites"]["break"]), (12, 12))
            names.add(practice["practice"])
        self.assertEqual(names, {"camelCase"})  # the tie goes to the name that sorts first, in every order

    def test_the_output_never_calls_a_practice_good(self):
        data = self.conv(self.two_author_repo(older=(3, 0), newer=(3, 0)).dir)
        self.assertIn("says nothing about whether that way is good", data["meaning"])
        denial = "says nothing about whether that way is good"
        self.assertIsNone(re.search(r"\b(best|better|recommended|right way|should)\b", data["meaning"].replace(denial, "")))
        allowed = {"consistent", "split", "too-few-sites", "too-few-files", "no-sites"}
        self.assertLessEqual({p["verdict"] for p in data["practices"]}, allowed)
        levels = {p["corroboration"]["level"] for p in data["practices"] if "corroboration" in p}
        self.assertLessEqual(levels, {"strong", "thin", "none"})
        self.assertIn("strong", levels)  # the planted function-case practice is steady over ten commits
        self.assertTrue(any("corroboration" in p for p in data["practices"]))
        self.assertFalse(any("deliberate" in p for p in data["practices"]))
        praise = re.compile(r"\b(good|best|better|recommended|right way|should)\b", re.I)
        stack = [(key, value) for key, value in data.items() if key != "meaning"]
        while stack:
            key, item = stack.pop()
            if isinstance(item, dict):
                stack.extend(item.items())
            elif isinstance(item, list):
                stack.extend((key, value) for value in item)
            elif isinstance(item, str):
                self.assertIsNone(praise.search(item), f"{key}: {item}")

    def test_proposals_come_first_and_the_largest_first(self):
        repo = self.repo()
        for index in range(6):
            repo.commit("alder" if index % 2 else "birch", {
                f"a/m{index}.py": module(4, 0, f"a{index}"),
                f"tests/test_{index}.py": "x = 1\n" * 2,
            })
        data = self.conv(repo.dir)
        flags = [p["proposed"] for p in data["practices"]]
        self.assertEqual(flags, sorted(flags, reverse=True))
        self.assertEqual(data["proposals"], [p["id"] for p in data["practices"] if p["proposed"]])


class NoHistory(ConventionCase):
    def test_without_git_the_files_are_counted_and_history_is_said_to_be_unknown(self):
        repo = self.two_author_repo(older=(3, 1), newer=(6, 0))
        plain = copy_without_git(repo.dir, self.tmp() / "plain")
        expected = self.practice(self.conv(repo.dir), FN)
        data = self.conv(plain)
        practice = self.practice(data, FN)
        self.assertEqual(data["mode"], "walk")
        self.assertFalse(data["history"]["available"])
        self.assertEqual(practice["sites"], expected["sites"])
        self.assertIsNone(practice["authors"])
        self.assertIsNone(practice["trend"])
        self.assertFalse(practice["proposed"])
        self.assertIn("no git repository", practice["reason"])

    def test_a_repository_with_no_commits(self):
        repo = self.repo()
        repo.write({"a/m.py": module(12, 0)})
        data = self.conv(repo.dir)
        self.assertFalse(data["history"]["available"])
        self.assertIn("no commits", data["history"]["note"])
        self.assertFalse(self.practice(data, FN)["proposed"])

    def test_a_shallow_clone_ignores_its_boundary_commit(self):
        origin = self.repo("origin")
        for author in ("alder", "birch", "cedar", "dune"):
            origin.commit(author, {f"a/{author}.py": module(4, 0, author)})
        parent = self.tmp()
        clones = {}
        for depth in (1, 2):
            target = parent / f"clone{depth}"
            subprocess.run(["git", *QUIET_GIT, "clone", "-q", "--no-local", f"--depth={depth}", f"file://{origin.dir}", str(target)], check=True)
            clones[depth] = self.practice(self.conv(target), FN)
            clones[f"h{depth}"] = self.conv(target)["history"]
        self.assertTrue(clones["h2"]["shallow"])
        self.assertIn("shallow", clones["h2"]["note"])
        self.assertEqual(clones["h2"]["commits_scanned"], 1)
        # the clone holds every file, so the tree facts are complete
        self.assertEqual(clones[2]["sites"]["total"], 16)
        # dune's commit is the only one of the window; cedar's is the boundary and is not a commit of it
        self.assertEqual(clones[2]["authors"], {"following": 1, "breaking": 0, "in_window": 1, "substantial": 1, "practice_commits": 1})
        self.assertFalse(clones[2]["proposed"])
        self.assertEqual(clones[1]["authors"], {"following": 0, "breaking": 0, "in_window": 0, "substantial": 0, "practice_commits": 0})
        self.assertEqual(clones["h1"]["commits_scanned"], 0)

    def test_a_directory_inside_a_repository_reports_only_its_own_history(self):
        repo = self.repo()
        for index in range(4):
            repo.commit("alder" if index % 2 else "birch", {f"app/m{index}.py": module(4, 0, f"a{index}"), f"other/o{index}.py": module(2, 0, f"o{index}")})
        practice = self.practice(self.conv(repo.dir / "app"), FN)
        self.assertEqual(practice["sites"]["total"], 16)
        self.assertEqual(practice["trend"]["newer"]["sites"], 8)


class ReadOnly(ConventionCase):
    def test_a_run_changes_nothing_in_the_repository(self):
        repo = self.two_author_repo(older=(3, 1), newer=(6, 0))
        before = tree_hashes(repo.dir)
        status = repo.git("status", "--porcelain")
        self.conv(repo.dir)
        self.assertEqual(tree_hashes(repo.dir), before)
        self.assertEqual(repo.git("status", "--porcelain"), status)
        self.assertEqual(status, "")


class Caps(ConventionCase):
    def history_repo(self, commits=10):
        repo = self.repo()
        for index in range(commits):
            repo.commit("alder" if index % 2 else "birch", {f"a/m{index}.py": module(index + 1, 0, f"a{index}")})
        return repo

    def test_the_commit_cap_bounds_the_scan_and_is_reported(self):
        repo = self.history_repo()
        full = self.practice(self.conv(repo.dir), FN)
        self.assertEqual(self.conv(repo.dir)["history"]["commits_scanned"], 10)
        self.assertFalse(self.conv(repo.dir)["history"]["more_commits_exist"])
        data = self.conv(repo.dir, "--max-commits", "4")
        history = data["history"]
        self.assertEqual((history["commits_scanned"], history["commit_cap"], history["more_commits_exist"]), (4, 4, True))
        trend = self.practice(data, FN)["trend"]
        # the newest four commits added 10, 9, 8 and 7 defs: the newer half is 10 + 9, the older 8 + 7
        self.assertEqual((trend["newer"]["sites"], trend["older"]["sites"]), (19, 15))
        self.assertEqual(full["sites"]["total"], 55)

    def test_the_byte_cap_stops_the_scan_and_drops_the_commit_it_cut(self):
        repo = self.repo()
        for index in range(10):
            repo.commit("alder" if index % 2 else "birch", {f"a/m{index:02d}.py": module(3, 0, f"m{index:02d}")})
        # the oracle: how many bytes git hands over for each commit, newest first, seen from outside the script
        shim = GitShim(self.tmp() / "shim")
        self.conv(repo.dir, env=shim.env)
        sizes = [len(chunk) for chunk in shim.patch_text().split(b"\x1e")[1:]]
        self.assertEqual(len(sizes), 10)
        ends = [sum(sizes[: n + 1]) for n in range(10)]
        cap = ends[3] + sizes[4] // 2  # inside the fifth commit
        data = self.conv(repo.dir, "--max-bytes", str(cap))
        history = data["history"]
        self.assertEqual((history["stopped_by"], history["commits_scanned"], history["byte_cap"]), ("bytes", 4, cap))
        stamps = [EPOCH + 3600 * (index + 1) for index in range(10)]
        day = lambda stamp: datetime.datetime.fromtimestamp(stamp, datetime.timezone.utc).strftime("%Y-%m-%d")  # noqa: E731
        self.assertEqual((history["newest"], history["earliest"]), (day(stamps[9]), day(stamps[6])))
        # the four newest commits added 3 defs each: the whole window is two commits a half
        trend = self.practice(data, FN)["trend"]
        self.assertEqual((trend["newer"]["sites"], trend["older"]["sites"]), (6, 6))

    def test_the_file_cap_reads_an_even_sample_and_says_so(self):
        repo = self.repo()
        for index in range(12):
            repo.commit("alder" if index % 2 else "birch", {f"a/m{index:02d}.py": module(3, 0, f"a{index}")})
        data = self.conv(repo.dir, "--max-files", "5")
        scan = data["scan"]
        self.assertEqual((scan["files_to_read"], scan["files_read"], scan["file_cap"], scan["sampled"]), (12, 5, 5, True))
        self.assertEqual(self.practice(data, FN)["sites"]["total"], 15)
        full = self.conv(repo.dir)
        self.assertFalse(full["scan"]["sampled"])
        self.assertEqual(self.practice(full, FN)["sites"]["total"], 36)


class Usage(ConventionCase):
    def test_a_bad_number_or_scope_or_id_is_refused_without_a_traceback(self):
        repo = self.two_author_repo(older=(3, 0), newer=(3, 0))
        for args in (["--max-commits", "0"], ["--scope", "nope"], ["--only", "zz-conv-nothing-001"], ["--detect", str(repo.dir / "missing.json")]):
            code, _, error = run_conventions(repo.dir, *args)
            self.assertNotEqual(code, 0, args)
            self.assertNotIn("Traceback", error)
            self.assertTrue(error.strip(), args)

    def test_a_missing_directory_is_refused(self):
        code, _, error = run_conventions(self.tmp() / "nowhere")
        self.assertEqual(code, 2)
        self.assertIn("not a directory", error)


if __name__ == "__main__":
    unittest.main()
