"""inventory's `instruction_health` section: paths and commands that an instruction file names and the repository lacks.

Everything runs the real command line on a throwaway git repository. The oracles are in healthkit.py and share no code with
the project: `test -e` for a path, json for the scripts of a package.json, grep for the targets of a Makefile and a justfile.
"""
# Assisted-by: Claude Code (agent worker), approved by the project owner
import json
import subprocess
import sys
import unittest

from gitrepo import RepoCase
from helpers import SCRIPTS
from healthkit import MISSING_PATH, UNKNOWN_COMMAND, found, health, items, lines_of, mention_is_missing, run_inventory, sample_files

# (kind, the token the file names, the line that names it)
MENTIONS = [
    ("path", "src/app/", "Code lives in `src/app/`."),
    ("path", "legacy/", "The old layout in `legacy/` is gone."),
    ("path", "docs/guide.md", "Read [the guide](docs/guide.md) first."),
    ("path", "docs/old-guide.md", "The [old guide](docs/old-guide.md) was removed."),
    ("make", "test", "- Run `make test` before you push."),
    ("make", "deploy-prod", "- Deploy with `make deploy-prod`."),
    ("npm", "build", "- Build with `npm run build`."),
    ("npm", "release", "- Release with `npm run release`."),
]


def agents_text(mentions) -> str:
    return "# Agent notes\n\n" + "\n".join(line for _, _, line in mentions) + "\n"


class NamedButMissing(RepoCase):
    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_it_lists_exactly_what_the_operating_system_and_the_manifests_say_is_missing(self):
        text = agents_text(MENTIONS)
        root = self.repo(sample_files({"AGENTS.md": text}))
        expected = set()
        for kind, token, line in MENTIONS:
            if mention_is_missing(root, kind, token):
                check = MISSING_PATH if kind == "path" else UNKNOWN_COMMAND
                expected.add(("AGENTS.md", lines_of(text, line)[0], check))
        self.assertEqual(len(expected), 4, "the sample is built to hold four bad mentions")
        report = health(root)
        self.assertEqual(found(report), expected)
        self.assertEqual(report["status"], "findings")
        self.assertEqual(report["reasons"], [])
        self.assertEqual(report["findings"]["total"], 4)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_the_task_sample_lists_two_bad_commands_and_the_bad_path_and_nothing_that_exists(self):
        lines = [
            "Layout: `src/app/` and `legacy/`.",
            "Run `make test`, then `make deploy-prod`.",
            "Build with `npm run build`, ship with `npm run release`.",
        ]
        text = "\n".join(lines) + "\n"
        root = self.repo(sample_files({"AGENTS.md": text}))
        report = health(root)
        self.assertEqual(
            sorted((item["check"], item["line"]) for item in items(report)),
            [(MISSING_PATH, 1), (UNKNOWN_COMMAND, 2), (UNKNOWN_COMMAND, 3)],
        )
        reasons = " ".join(item["reason"] for item in items(report))
        for named in ("legacy/", "deploy-prod", "release"):
            self.assertIn(named, reasons)
        for fine in ("src/app/", "make test", "npm run build"):
            self.assertNotIn(fine, reasons)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_every_finding_has_file_line_check_and_a_plain_reason_and_the_exit_code_stays_zero(self):
        root = self.repo(sample_files({"AGENTS.md": agents_text(MENTIONS)}))
        code, out, err = run_inventory(root)
        self.assertEqual((code, err), (0, ""))
        for item in out["instruction_health"]["findings"]["items"]:
            self.assertEqual(sorted(item)[:4], ["check", "file", "line", "reason"])
            self.assertIsInstance(item["line"], int)
            self.assertTrue(item["reason"].strip())
        self.assertEqual(set(out["instruction_health"]), {"status", "reasons", "notes", "files_checked", "skipped_files", "findings"})

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_repository_whose_instruction_files_hold_nothing_wrong_is_clean(self):
        text = agents_text([m for m in MENTIONS if not mention_is_missing_for(self, m)])
        root = self.repo(sample_files({"AGENTS.md": text}))
        report = health(root)
        self.assertEqual((report["status"], report["findings"]["total"], report["reasons"]), ("clean", 0, []))
        self.assertEqual(report["files_checked"], 1)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_repository_with_no_instruction_file_is_clean_and_checks_none(self):
        report = health(self.repo({"src/a.py": "x = 1\n"}))
        self.assertEqual((report["status"], report["files_checked"], report["findings"]["total"]), ("clean", 0, 0))


def mention_is_missing_for(case, mention) -> bool:
    """Whether a mention of MENTIONS is bad in the sample repository, asked of the oracles on a scratch copy."""
    root = case.repo(sample_files())
    return mention_is_missing(root, mention[0], mention[1])


class Links(RepoCase):
    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_link_to_a_bare_file_name_an_anchor_or_a_reference_definition_is_judged_as_a_path(self):
        text = (
            "[a](README.md) [b](CONTRIBUTING.md) [c](docs/guide.md#usage) [d](docs/old.md#usage) [e](docs/guide.md?plain=1)\n"  # 1: b and d
            "![shot](docs/shot.png \"a title\") [`code`](docs/guide.md)\n"                                                       # 2: shot.png
            "[ref]: docs/gone.md\n"                                                                                                # 3
            "[ok]: docs/guide.md\n"                                                                                                # 4
            "`CONTRIBUTING.md` `README.md`\n"                                                                                      # 5: bare names in code are not judged
            "[`docs/twice.md`](docs/twice.md) is shown as code and as a link\n"                                                    # 6: one finding, not two
        )
        root = self.repo(sample_files({"AGENTS.md": text, "README.md": "r\n"}))
        report = health(root)
        self.assertEqual(sorted((i["line"], i["check"]) for i in items(report)),
                         [(1, MISSING_PATH)] * 2 + [(2, MISSING_PATH), (3, MISSING_PATH), (6, MISSING_PATH)])
        reasons = " ".join(i["reason"] for i in items(report))
        for gone in ("CONTRIBUTING.md", "docs/old.md", "docs/shot.png", "docs/gone.md"):
            self.assertIn(gone, reasons)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_link_in_a_nested_file_is_read_against_that_folder_and_a_link_up_out_of_it_still_counts(self):
        files = sample_files({"pkg/AGENTS.md": "[a](local.md) [b](../README.md) [c](gone.md) [d](../docs/guide.md)\n", "pkg/local.md": "x\n", "README.md": "r\n"})
        report = health(self.repo(files))
        self.assertEqual([(i["file"], i["line"]) for i in items(report)], [("pkg/AGENTS.md", 1)])
        self.assertIn("gone.md", items(report)[0]["reason"])


class WhichFilesAndWhere(RepoCase):
    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_nested_file_is_read_against_its_own_folder_and_the_repository_root(self):
        files = sample_files({
            "pkg/CLAUDE.md": "See `local/notes.md` and `src/app/` and `pkg/missing.md`.\n",
            "pkg/local/notes.md": "x\n",
        })
        report = health(self.repo(files))
        self.assertEqual(found(report), {("pkg/CLAUDE.md", 1, MISSING_PATH)})
        self.assertIn("pkg/missing.md", items(report)[0]["reason"])

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_other_instruction_files_are_checked_and_skill_folders_and_the_ledger_are_not(self):
        bad = "Run `make nothing`.\n"
        files = sample_files({
            "GEMINI.md": bad, ".cursor/rules/style.mdc": bad, ".github/copilot-instructions.md": bad,
            ".claude/skills/own/SKILL.md": bad, ".agents/skills/own/SKILL.md": bad, ".github/instructions/a.instructions.md": bad,
        })
        report = health(self.repo(files))
        self.assertEqual(
            {item["file"] for item in items(report)},
            {"GEMINI.md", ".cursor/rules/style.mdc", ".github/copilot-instructions.md", ".github/instructions/a.instructions.md"},
        )
        self.assertEqual(report["files_checked"], 4)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_path_in_a_second_folder_with_its_own_file_is_found_relative_to_the_root_too(self):
        report = health(self.repo(sample_files({"docs/AGENTS.md": "Open `src/app/main.py` and `src/app/gone.py`.\n"})))
        self.assertEqual(found(report), {("docs/AGENTS.md", 1, MISSING_PATH)})

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_line_and_column_suffix_is_dropped_before_the_path_is_looked_up(self):
        text = "At `src/app/main.py:12` and `src/app/main.py:3:4` and `src/app/nope.py:12`.\n"
        report = health(self.repo(sample_files({"AGENTS.md": text})))
        self.assertEqual([(i["check"], i["line"]) for i in items(report)], [(MISSING_PATH, 1)])
        self.assertIn("src/app/nope.py", items(report)[0]["reason"])


class Commands(RepoCase):
    def run_lines(self, text, extra=None):
        return health(self.repo(sample_files({"AGENTS.md": text, **(extra or {})})))

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_fenced_shell_blocks_and_chained_commands_are_read_line_by_line(self):
        text = (
            "# Commands\n"                         # 1
            "\n"                                   # 2
            "```sh\n"                              # 3
            "$ make test && npm run nothing\n"     # 4
            "make lint; make deploy-prod\n"        # 5
            "CI=1 npm run bad-script | tee out.log\n"   # 6
            "# make ignored-comment\n"             # 7
            "echo done | make piped-gone\n"        # 8
            "make test || make fallback-gone\n"    # 9
            "make commented-gone # for a reason\n" # 10
            "echo \"make quoted-gone\"\n"          # 11
            "$ make prompted-gone\n"                # 12
            "```\n"                                # 13
        )
        report = self.run_lines(text)
        self.assertEqual(sorted((i["line"], i["check"]) for i in items(report)), [(n, UNKNOWN_COMMAND) for n in (4, 5, 6, 8, 9, 10, 12)])
        reasons = {i["line"]: i["reason"] for i in items(report)}
        for line, word in ((4, "nothing"), (5, "deploy-prod"), (6, "bad-script"), (8, "piped-gone"), (9, "fallback-gone"), (10, "commented-gone"), (12, "prompted-gone")):
            self.assertIn(word, reasons[line])

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_pnpm_run_npm_run_and_just_are_checked_against_package_json_and_the_justfile(self):
        text = (
            "`pnpm run build` `pnpm run dev` `pnpm run release`\n"    # 1: release is missing
            "`npm run build` `npm run nothing`\n"                     # 2: nothing is missing
            "`just fmt` `just ship 2` `just deploy`\n"                # 3: deploy is missing
            "`npm run-script build` `npm run-script gone`\n"          # 4: gone is missing
        )
        root = self.repo(sample_files({"AGENTS.md": text}))
        expected = set()
        for line, kind, token in ((1, "npm", "release"), (2, "npm", "nothing"), (3, "just", "deploy"), (4, "npm", "gone")):
            self.assertTrue(mention_is_missing(root, kind, token))
            expected.add(("AGENTS.md", line, UNKNOWN_COMMAND))
        for kind, token in (("npm", "build"), ("npm", "dev"), ("just", "fmt"), ("just", "ship")):
            self.assertFalse(mention_is_missing(root, kind, token))
        report = health(root)
        self.assertEqual(found(report), expected)
        self.assertEqual([(i["line"], i["reason"].count("`release`") + i["reason"].count("`nothing`") + i["reason"].count("`deploy`") + i["reason"].count("`gone`")) for i in items(report)],
                         [(1, 1), (2, 1), (3, 1), (4, 1)], "one finding per missing target, naming it")

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_bare_pnpm_command_and_any_yarn_command_may_run_a_program_from_node_modules_and_are_not_judged(self):
        # yarn (run or not) and a bare pnpm fall back to node_modules/.bin when no package.json script has the name
        text = ("`yarn jest` `pnpm tsc --noEmit` `yarn eslint .` `yarn run eslint .` `yarn run tsc --noEmit` `yarn run nothing` `pnpm vitest run` `pnpm install` `yarn add left-pad` "
                "`pnpm dlx tsc` `yarn workspace web build` `pnpm start` `pnpm build` `yarn nothing` `npm install` `npm test` `npm ci`\n")
        root = self.repo(sample_files({"AGENTS.md": text + "Control: `npm run gone`.\n"}))
        self.assertTrue(mention_is_missing(root, "npm", "jest"))
        self.assertEqual(found(health(root)), {("AGENTS.md", 2, UNKNOWN_COMMAND)})

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_python_dash_m_is_never_looked_up_even_for_a_module_that_does_not_exist(self):
        files = {"app/__init__.py": "", "app/tools/__init__.py": "", "app/tools/seed.py": "x = 1\n", "src/lib/__init__.py": "", "src/lib/run.py": "x = 1\n"}
        text = (
            "Control: `make deploy-prod`.\n"                                                                                # 1
            "`python -m app.tools.seed` `python -m app.tools.gone` `python3.12 -m app.tools.gone4` `python -m lib.gone5`\n"  # 2: inside packages of the repository
            "`python -m pytest -q` `python -m other.mod` `python -u -m app.tools.gone2` `.venv/bin/python -m app.tools.gone3`\n"  # 3
            "```sh\npython -m app.tools.gone6\n```\n"                                                                      # 4-6
        )
        report = self.run_lines(text, files)
        self.assertEqual([(i["line"], i["check"]) for i in items(report)], [(1, UNKNOWN_COMMAND)])

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_runner_given_with_the_folder_of_its_program_is_still_read(self):
        report = self.run_lines("`/usr/bin/make nothing` `tools/just nothing` `/usr/bin/make test`\n")
        self.assertEqual([(i["line"], i["check"]) for i in items(report)], [(1, UNKNOWN_COMMAND)] * 2)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_runner_that_is_not_on_the_list_is_never_flagged(self):
        text = (
            "`cargo xtask frobnicate` `bazel run //x:y` `task deploy` `rake db:migrate` `gradle bogus`\n"
            "`tox -e bogus` `poetry run bogus` `uv run bogus` `bash bogus.sh` `bun run bogus` `nx build web`\n"
            "```sh\ncargo make nothing\nbundle exec rake nothing\n```\n"
            "Use `make deploy-prod`.\n"        # line 7: the control, so the run is not vacuous
        )
        report = self.run_lines(text)
        self.assertEqual([(i["line"], i["check"]) for i in items(report)], [(7, UNKNOWN_COMMAND)])

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_make_options_that_take_a_value_make_the_command_unreadable_so_it_is_not_flagged(self):
        text = "`make -C sub nothing` `make -j 4 nothing` `make -f other.mk nothing` `npm --prefix web run nothing` `pnpm --filter web nothing` `make --directory sub nothing` `make -sC sub nothing`\n"
        self.assertEqual(self.run_lines(text)["findings"]["total"], 0)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_make_with_no_target_variables_and_options_without_values(self):
        text = "`make` `make -s test` `make -j4 lint` `make CC=gcc gone` `make -k nothing`\n"
        report = self.run_lines(text)
        self.assertEqual([(i["line"], i["check"]) for i in items(report)], [(1, UNKNOWN_COMMAND)] * 2)
        self.assertTrue(any("gone" in i["reason"] for i in items(report)) and any("nothing" in i["reason"] for i in items(report)))

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_makefile_that_includes_another_or_names_a_target_with_a_variable_cannot_be_judged(self):
        for makefile in ("include rules.mk\ntest:\n\ttrue\n", "$(NAME):\n\ttrue\ntest:\n\ttrue\n"):
            with self.subTest(makefile=makefile):
                report = self.run_lines("`make nothing`\n", {"Makefile": makefile})
                self.assertEqual(report["findings"]["total"], 0)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_pattern_rule_and_a_phony_name_count_as_targets(self):
        makefile = ".PHONY: docs\n%.pdf: %.md\n\tpandoc $< -o $@\ntest:\n\ttrue\n"
        report = self.run_lines("`make report.pdf` `make docs` `make test` `make nothing`\n", {"Makefile": makefile})
        self.assertEqual([i["line"] for i in items(report)], [1])
        self.assertIn("nothing", items(report)[0]["reason"])

    def bounded(self, text, extra):
        """The report from the real command line, which must finish within 30 s whatever the manifests hold."""
        root = self.repo(sample_files({"AGENTS.md": text, **extra}))
        done = subprocess.run([sys.executable, "-B", str(SCRIPTS / "inventory.py"), root], capture_output=True, text=True, timeout=30)
        self.assertEqual(done.returncode, 0, done.stderr)
        return json.loads(done.stdout)["instruction_health"]

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_makefile_line_of_a_hundred_thousand_spaces_finishes_quickly_and_leaves_make_unjudged(self):
        makefile = "a" + " " * 100000 + "b\ntest:\n\ttrue\n"
        self.assertEqual(self.bounded("`make nothing`\n", {"Makefile": makefile})["findings"]["total"], 0)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_makefile_with_a_very_large_number_of_pattern_rules_is_not_judged_but_a_modest_one_is(self):
        rules = "".join("%.o{0}: %.c{0}\n".format(n) for n in range(1500))
        self.assertEqual(self.bounded("`make nothing`\n", {"Makefile": rules + "test:\n\ttrue\n"})["findings"]["total"], 0)
        report = self.bounded("`make nothing` `make test`\n", {"Makefile": "%.o: %.c\ntest:\n\ttrue\n"})
        self.assertEqual([i["line"] for i in items(report)], [1])
        self.assertIn("nothing", items(report)[0]["reason"])

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_manifest_with_more_than_twenty_thousand_targets_is_not_judged(self):
        many = "".join("t{}:\n".format(n) for n in range(20500))
        self.assertEqual(self.bounded("`make nothing`\n", {"Makefile": many})["findings"]["total"], 0)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_justfile_line_of_a_hundred_thousand_characters_finishes_quickly_and_leaves_just_unjudged(self):
        justfile = "fmt " + "x" * 100000 + ":\n    true\n"
        self.assertEqual(self.bounded("`just nothing`\n", {"justfile": justfile})["findings"]["total"], 0)
        report = self.bounded("`just nothing` `just fmt`\n", {"justfile": "fmt:\n    true\n"})
        self.assertEqual([i["line"] for i in items(report)], [1])

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_no_manifest_of_a_kind_means_that_kind_of_command_is_not_judged(self):
        files = {"AGENTS.md": "`make test` `npm run build` `just fmt`\n", "src/a.py": "x = 1\n"}
        self.assertEqual(health(self.repo(files))["findings"]["total"], 0)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_manifest_in_a_vendored_or_test_folder_is_not_the_repositorys_own(self):
        files = {"node_modules/dep/package.json": '{"scripts": {"nothing": "x"}}\n', "tests/fixtures/app/Makefile": "nothing:\n\ttrue\n"}
        report = self.run_lines("`npm run nothing` `make nothing`\n", files)
        self.assertEqual([i["line"] for i in items(report)], [1, 1])

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_script_in_any_package_json_of_the_repository_counts(self):
        files = {"web/package.json": '{"scripts": {"storybook": "x"}}\n'}
        report = self.run_lines("`npm run storybook` `npm run nothing`\n", files)
        self.assertEqual([i["line"] for i in items(report)], [1])
        self.assertIn("nothing", items(report)[0]["reason"])

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_just_alias_is_a_recipe_name_and_an_import_leaves_just_unjudged(self):
        aliased = "alias f := fmt\nfmt:\n    true\n"
        report = self.run_lines("`just f` `just nothing`\n", {"justfile": aliased})
        self.assertEqual([i["line"] for i in items(report)], [1])
        self.assertIn("nothing", items(report)[0]["reason"])
        imported = "import 'more.just'\nfmt:\n    true\n"
        self.assertEqual(self.run_lines("`just nothing`\n", {"justfile": imported})["findings"]["total"], 0)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_package_json_that_cannot_be_parsed_leaves_the_section_inconclusive(self):
        report = self.run_lines("`npm run nothing`\n", {"package.json": "{not json"})
        self.assertEqual(report["status"], "inconclusive")
        self.assertEqual(report["findings"]["total"], 0)
        self.assertEqual([r["file"] for r in report["reasons"]], ["package.json"])


class OutputShape(RepoCase):
    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_the_report_is_capped_like_the_other_lists_and_still_counts_every_finding(self):
        text = "\n".join(f"`make gone-{n}`" for n in range(60)) + "\n"
        report = health(self.repo(sample_files({"AGENTS.md": text})))
        self.assertEqual(report["findings"]["total"], 60)
        self.assertEqual(len(items(report)), 50)
        self.assertEqual([i["line"] for i in items(report)], list(range(1, 51)))

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_the_report_stays_ascii_so_a_name_from_the_file_never_reaches_the_terminal_raw(self):
        root = self.repo(sample_files({"AGENTS.md": "Open `caf\u00e9/notes.md`.\nNever `ok`.\n"}))
        done = subprocess.run([sys.executable, "-B", str(SCRIPTS / "inventory.py"), root], capture_output=True, text=True)
        self.assertTrue(done.stdout.isascii())
        report = json.loads(done.stdout)["instruction_health"]
        self.assertEqual([(i["line"], i["check"]) for i in items(report)], [(1, MISSING_PATH)])
        self.assertIn("caf\u00e9/notes.md", items(report)[0]["reason"])


if __name__ == "__main__":
    unittest.main()
