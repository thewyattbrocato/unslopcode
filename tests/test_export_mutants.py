"""Weaken the two new export surfaces on purpose and show the named test notices.

Each mutant is a one-place edit of a script in a throwaway copy of the whole project. Its named test is run on the
copy, alone, and must fail there, and the failing test must be that one: a mutant killed by some other test, or by
the harness breaking, does not count. A control run with no edit must pass first.
"""
# Assisted-by: Claude Code (agent worker), approved by the project owner
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import mutantgate
from helpers import ROOT, SKILL

COUNTS = "scripts/export_counts.py"
EXPORT = "scripts/export.py"
LEDGER = "scripts/ledger.py"
MINIYAML = "scripts/miniyaml.py"
SCHEMA = "assets/rules.schema.json"
PRIVACY = "test_export_counts_privacy.HostileRepository."
COUNT_TESTS = "test_export_counts."
OUT = "test_export_counts_out."
JUDGED = "test_export_modeljudged."
ONE_LINE = "test_export_oneline.OneLine."
LIMITS = "test_ledger_limits.HostileNumbersAndNesting."
NETWORK = COUNT_TESTS + "Local.test_the_counts_export_makes_no_network_call_and_starts_no_program"
NETWORK_AGENTS = COUNT_TESTS + "Local.test_the_agents_md_export_makes_no_network_call_and_starts_no_program"
PICK_OVER = JUDGED + "PicksThatAreRefused."
# (script, what the weakening is, text in it, its replacement, the test that must fail)
MUTANTS = [
    (COUNTS, "a path is added to the file", '        "exported": day,\n', '        "exported": day,\n        "repo": os.getcwd(),\n',
     PRIVACY + "test_no_planted_string_is_in_the_written_file_in_any_encoding"),
    (COUNTS, "a decision note is added to each row", 'rows.append({"id": rule["id"], **counts})',
     'rows.append({"id": rule["id"], **counts, "note": rule.get("decision", {}).get("note", "")})',
     PRIVACY + "test_no_planted_string_is_in_the_dry_run_output"),
    (COUNTS, "a rule id that is not in the catalog is named", 'if rule["id"] in versions:', "if True:",
     PRIVACY + "test_the_file_has_only_the_allowed_keys_and_catalog_rule_ids"),
    (COUNTS, "a custom rule id is named in the file", 'if rule["id"] in versions:', "if True:",
     COUNT_TESTS + "WhatTheFileHolds.test_rules_that_are_not_in_the_catalog_are_one_aggregate_and_are_not_named"),
    (COUNTS, "the deviation count is dropped from each row", '        "rules": rows,\n',
     '        "rules": [{k: v for k, v in row.items() if k != "deviations"} for row in rows],\n',
     COUNT_TESTS + "WhatTheFileHolds.test_one_row_per_catalog_rule_with_the_counts_of_the_recorded_decisions"),
    (COUNTS, "the date carries a time", "datetime.date.today().isoformat()", "datetime.datetime.now().isoformat()",
     COUNT_TESTS + "WhatTheFileHolds.test_the_date_is_today_and_has_no_time"),
    (COUNTS, "the file is written without --write", "if not args.write:", "if False:",
     COUNT_TESTS + "OnlyShownUntilApproved.test_the_dry_run_prints_the_exact_file_and_writes_nothing"),
    (COUNTS, "the user is not told to read it and share it by hand", 'SHARE_NOTE = "Read it, then share it by hand if you choose to; this script never sends it anywhere."',
     'SHARE_NOTE = "done"', COUNT_TESTS + "OnlyShownUntilApproved.test_writing_says_where_and_tells_the_user_to_read_it_and_share_it_by_hand"),
    (COUNTS, "the script opens a network connection", "import hashlib\n", "import hashlib\nimport socket\nsocket.create_connection(('127.0.0.1', 9))\n", NETWORK),
    (COUNTS, "a network call sits in a try/except around urllib", "import hashlib\n",
     "import hashlib\nimport urllib.request\ntry:\n    urllib.request.urlopen('http://example.invalid/')\nexcept Exception:\n    pass\n", NETWORK),
    (COUNTS, "the script starts a program that talks to the network", "import hashlib\n",
     "import hashlib\nimport subprocess\ntry:\n    subprocess.run(['curl', '--max-time', '1', 'http://example.invalid/'])\nexcept Exception:\n    pass\n", NETWORK),
    (COUNTS, "the script looks a host name up through gethostbyname", "import hashlib\n",
     "import hashlib\nimport socket\ntry:\n    socket.gethostbyname('example.invalid')\nexcept Exception:\n    pass\n", NETWORK),
    (EXPORT, "the agents file export looks a host name up in a try/except", "import difflib\n",
     "import difflib\nimport socket\ntry:\n    socket.getaddrinfo('example.invalid', 80)\nexcept Exception:\n    pass\n", NETWORK_AGENTS),
    (COUNTS, "the catalog digest ignores rule versions", 'f"{rule_id}@{versions[rule_id]}"', "rule_id",
     COUNT_TESTS + "WhatTheFileHolds.test_the_catalog_version_changes_when_a_catalog_rule_changes"),
    (COUNTS, "a catalog file that cannot be read stops the export", "        except Exception:\n            problems.append(f\"{path.name} cannot be read",
     "        except ZeroDivisionError:\n            problems.append(f\"{path.name} cannot be read",
     COUNT_TESTS + "AnUnreadableCatalog.test_a_catalog_file_that_is_not_valid_yaml_gives_unknown_and_the_export_still_succeeds"),
    (COUNTS, "the rules of an unreadable catalog file are named as rows", 'if rule["id"] in versions:', "if True:",
     COUNT_TESTS + "AnUnreadableCatalog.test_the_rules_of_an_unreadable_catalog_file_are_folded_into_other_rules_and_not_named"),
    (COUNTS, "a catalog entry with no version is digested as if it had one", "if type(version) is not int:", "if False:",
     COUNT_TESTS + "AnUnreadableCatalog.test_a_catalog_entry_with_no_version_gives_unknown_and_the_export_still_succeeds"),
    (EXPORT, "the unchecked label is dropped from the picked line", 'UNCHECKED = "[unchecked: model-judged, no tool verifies it]"', 'UNCHECKED = ""',
     JUDGED + "ModelJudgedExport.test_a_pick_adds_one_line_marked_unchecked_after_the_tool_checked_lines"),
    (EXPORT, "an accepted model-judged rule is exported without a pick",
     'prose = [(rule, False) for rule in rules if rule["tier"] == "instructed"] + [(rule, True) for rule in picked]',
     'prose = [(rule, False) for rule in rules if rule["tier"] == "instructed"] + [(rule, True) for rule in data["rules"] if rule["detection"]["method"] == "llm-review" and rule["status"] == "accepted"]',
     JUDGED + "ModelJudgedExport.test_an_accepted_model_judged_rule_is_not_exported_unless_picked"),
    (EXPORT, "a pick passes the prose budget silently", "if prose > limit:", "if False:",
     JUDGED + "PicksThatAreRefused.test_a_pick_that_would_leave_the_prose_budget"),
    (EXPORT, "a pick passes the block size budget silently", "if size > BLOCK_MAX_TOKENS:\n        return (", "if False:\n        return (",
     JUDGED + "PicksThatAreRefused.test_a_pick_that_would_make_the_block_pass_2000_tokens_is_refused"),
    (EXPORT, "the block size budget refuses one token too early", "if size > BLOCK_MAX_TOKENS:\n        return (", "if size >= BLOCK_MAX_TOKENS:\n        return (",
     JUDGED + "PicksThatAreRefused.test_a_pick_that_makes_the_block_exactly_2000_tokens_is_exported"),
    (EXPORT, "the token estimate rounds down", "math.ceil(len(text) / 4)", "len(text) // 4",
     JUDGED + "PicksThatAreRefused.test_a_pick_that_would_make_the_block_pass_2000_tokens_is_refused"),
    (EXPORT, "a rule that is not accepted can be picked", 'if rule["status"] != "accepted":', "if False:",
     JUDGED + "PicksThatAreRefused.test_a_model_judged_rule_that_is_not_accepted"),
    (EXPORT, "a tool-checked rule can be picked", 'if rule["detection"]["method"] != "llm-review":', "if False:",
     JUDGED + "PicksThatAreRefused.test_a_tool_checked_rule"),
    (EXPORT, "a pattern or all is read as an id", "if not RULE_ID.fullmatch(pick):", "if False:",
     JUDGED + "PicksThatAreRefused.test_all_and_patterns_are_not_ids"),
    (EXPORT, "picks are written in the order given", 'for pick in sorted(set(picks) - {rule["id"] for rule in required_judged}):', 'for pick in [p for p in picks if p not in {rule["id"] for rule in required_judged}]:',
     JUDGED + "ModelJudgedExport.test_two_picks_are_two_lines_in_id_order"),
    (EXPORT, "a pick the ledger lacks is ignored", 'if rule is None:\n        return f"{pick}: not in the ledger"', "if rule is None:\n        return None",
     JUDGED + "PicksThatAreRefused.test_an_id_that_is_not_in_the_ledger"),
    # --- where the counts file may be written
    (COUNTS, "an existing file is replaced without --overwrite", "if not overwrite:", "if False:", OUT + "AnExistingFile.test_is_kept_unless_the_user_passes_overwrite"),
    (COUNTS, "a file that is not a counts file is replaced with --overwrite", "if not written_by_this_command(path):", "if False:",
     OUT + "AnExistingFile.test_that_is_not_a_counts_file_is_kept_even_with_overwrite"),
    (COUNTS, "a file with the counts keys and more is taken for a counts file", "set(data) == FILE_KEYS", "set(data) >= FILE_KEYS",
     OUT + "AnExistingFile.test_that_looks_like_a_counts_file_but_has_another_key_is_kept"),
    (COUNTS, "a file that exists but is not a regular file is not refused", "        if not path.is_file():\n            return", "        if False:\n            return",
     OUT + "AnExistingFile.test_that_is_not_a_regular_file_is_refused"),
    (COUNTS, "a folder is not refused by name", "    if path.is_dir():\n        return", "    if False:\n        return",
     OUT + "AnExistingFile.test_a_folder_is_refused_with_or_without_overwrite"),
    (COUNTS, "a path outside the repository is written", "if not inside(real.parent, root):", "if False:",
     OUT + "OutsideTheRepository.test_a_path_outside_the_repository_is_refused_new_or_existing"),
    (COUNTS, "no link is looked for", "        if part.is_symlink() and inside(Path(os.path.realpath(part.parent)), root):", "        if False:",
     OUT + "LinksAndFolders.test_a_link_as_the_file_even_a_dangling_one_is_refused"),
    (COUNTS, "the file itself may be a link", "for part in (path, *path.parents):", "for part in path.parents:",
     OUT + "LinksAndFolders.test_a_link_as_the_file_even_a_dangling_one_is_refused"),
    (COUNTS, "only the folder next to the file is looked at for a link", "for part in (path, *path.parents):", "for part in (path, path.parent):",
     OUT + "LinksAndFolders.test_a_link_anywhere_in_the_parent_chain_inside_the_repository_is_refused"),
    (COUNTS, "a link above the repository counts as a link in it", "if part.is_symlink() and inside(Path(os.path.realpath(part.parent)), root):", "if part.is_symlink():",
     OUT + "OutsideTheRepository.test_a_repository_reached_through_a_link_is_not_refused_for_that"),
    (COUNTS, "the default path follows a link to the ledger folder", "return root / ledger.DEFAULT_FILE.parent / OUT_NAME, True", "return (root / ledger.DEFAULT_FILE).resolve().parent / OUT_NAME, True",
     OUT + "LinksAndFolders.test_a_ledger_folder_that_is_a_link_to_a_folder_outside_is_refused_for_the_default_path"),
    (COUNTS, "the .git folder is written in", 'if any(part.casefold() == ".git" for part in real.relative_to(root).parts):', "if False:",
     OUT + "FilesTheSkillReads.test_nothing_under_the_git_folder_is_written_over_or_created"),
    (COUNTS, "AGENTS.md and CLAUDE.md may be created", "if path.name.casefold() in GUARDED_NAMES:", "if False:",
     OUT + "FilesTheSkillReads.test_agents_md_and_claude_md_are_never_written_over_or_created"),
    (COUNTS, "the skill's own folder is written in", "if inside(real, SKILL_DIR):", "if False:",
     OUT + "FilesTheSkillReads.test_a_file_in_the_skills_own_folder_is_never_written_over_or_created"),
    (COUNTS, "the ledger path may be taken", "if any(same_file(real, Path(os.path.realpath(one))) for one in ledgers):", "if False:",
     OUT + "FilesTheSkillReads.test_the_ledger_that_file_names_is_never_written_over_and_neither_is_the_default_path"),
    (COUNTS, "the file demote.py writes may be taken", 'if same_file(real, root / DEFAULT_SKILLS_DIR / DEMOTED_SKILL / "SKILL.md"):', "if False:",
     OUT + "FilesTheSkillReads.test_the_file_a_demote_writes_is_never_written_over"),
    (COUNTS, "the file is written in place and not by rename", 'ledger.write_atomic(path, text.encode("utf-8"))', 'path.write_bytes(text.encode("utf-8"))',
     OUT + "HowItIsWritten.test_by_a_temporary_file_in_the_same_folder_and_one_rename_never_by_opening_the_target"),
    (COUNTS, "a folder that is missing is not refused by name", "if not default and not path.parent.is_dir():", "if False:",
     OUT + "LinksAndFolders.test_a_missing_folder_is_not_made_for_out_but_the_default_ledger_folder_is"),
    # --- what the counts file holds, and what the commands print
    (COUNTS, "a missing catalog folder gives the digest of nothing", "    if not paths:\n", "    if False:\n",
     COUNT_TESTS + "TheCatalogDigest.test_a_missing_catalog_folder_gives_unknown_and_the_rules_are_not_named"),
    (COUNTS, "the digest joins its pairs with a comma", 'text = "\\n".join(', 'text = ",".join(',
     COUNT_TESTS + "TheCatalogDigest.test_it_is_the_first_12_hex_digits_of_sha256_over_the_sorted_id_at_version_lines_joined_by_newlines"),
    (COUNTS, "the digest is not sorted", "for rule_id in sorted(versions))", "for rule_id in versions)",
     COUNT_TESTS + "TheCatalogDigest.test_the_order_of_entries_in_a_catalog_file_does_not_change_it"),
    (COUNTS, "a date that is not a day is written", "if not day:", "if False:",
     COUNT_TESTS + "TheDate.test_a_day_that_is_not_a_real_day_written_year_month_day_is_refused_and_nothing_is_written"),
    (COUNTS, "rows are not sorted by id", 'for rule in sorted(data["rules"], key=lambda r: r["id"]):', 'for rule in data["rules"]:',
     COUNT_TESTS + "TheRowsAreSortedByIdWhateverOrderTheLedgerFileHas.test_rows_come_out_sorted_from_a_ledger_whose_rules_are_in_reverse_order"),
    (COUNTS, "the dry run prints a decision note on stderr", "        print(SHARE_NOTE, file=sys.stderr)\n        return 0\n",
     '        print(SHARE_NOTE, file=sys.stderr)\n        print(ledger.load_valid(source)["rules"][0].get("decision", {}).get("note", ""), file=sys.stderr)\n        return 0\n',
     PRIVACY + "test_no_planted_ledger_text_is_on_any_stream_of_a_dry_run_a_write_or_a_write_with_out"),
    (COUNTS, "a write prints a decision note on stdout", '    print(f"wrote {path}")\n',
     '    print(f"wrote {path}")\n    print(ledger.load_valid(source)["rules"][0].get("decision", {}).get("note", ""))\n',
     PRIVACY + "test_no_planted_ledger_text_is_on_any_stream_of_a_dry_run_a_write_or_a_write_with_out"),
    # --- the explicit pick
    (EXPORT, "a pick is refused one line early", "if prose > limit:", "if prose >= limit:",
     JUDGED + "ModelJudgedExport.test_a_pick_that_lands_exactly_on_the_prose_limit_is_exported"),
    (EXPORT, "the paths a pick names are not checked", 'if not exists_in_repo(root, token):\n            return f"{pick}:', 'if False:\n            return f"{pick}:',
     PICK_OVER + "test_a_path_the_instruction_names_that_is_not_in_the_repository"),
    (EXPORT, "the block budget ignores earlier picks", "body_lines(data, [*picked, rule], required)", "body_lines(data, [rule], required)",
     PICK_OVER + "test_each_of_two_picks_fits_the_block_alone_and_the_second_is_refused_beside_the_first"),
    (EXPORT, "the prose budget ignores earlier picks", "+ len(picked) + 1", "+ 1",
     PICK_OVER + "test_a_second_pick_that_passes_the_prose_budget_with_the_first_is_refused_and_so_is_the_whole_export"),
    (EXPORT, "a pick given twice is exported twice", "for pick in sorted(set(picks) - {rule[\"id\"] for rule in required_judged}):", "for pick in sorted(list(picks)):",
     JUDGED + "ModelJudgedExport.test_the_same_id_given_twice_is_one_line"),
    (EXPORT, "a retired rule can be picked", 'if rule["status"] != "accepted":', 'if rule["status"] not in ("accepted", "retired"):',
     PICK_OVER + "test_a_retired_model_judged_rule"),
    (EXPORT, "the help no longer says a pick is only for an id the user named", '"only for an id the user named, never by default or in an accept-all",', '"never implied",',
     JUDGED + "TheRuleIsStatedAndHeldTwice.test_the_help_says_a_pick_is_only_for_an_id_the_user_named"),
    (EXPORT, "the export lists a model-judged rule that the ledger check missed", ' and rule["detection"]["method"] != "llm-review"', "",
     JUDGED + "TheRuleIsStatedAndHeldTwice.test_a_model_judged_rule_marked_instructed_is_never_a_line_even_when_the_ledger_check_missed_it"),
    # --- one visible line
    (LEDGER, "an instruction may hold any character", 'if not one_visible_line(rule["instruction"]):', "if False:",
     ONE_LINE + "test_a_line_break_or_control_character_in_a_picked_instruction_is_refused"),
    (LEDGER, "a control character is not looked for", '("Cc", "Zl", "Zp")', '("Zl", "Zp")',
     ONE_LINE + "test_a_line_break_or_control_character_in_a_picked_instruction_is_refused"),
    (LEDGER, "the line and paragraph separators are not looked for", '("Cc", "Zl", "Zp")', '("Cc",)',
     ONE_LINE + "test_a_line_break_or_control_character_in_a_picked_instruction_is_refused"),
    (LEDGER, "a bidi control is not looked for", "or char in BIDI_CONTROLS", "or False",
     ONE_LINE + "test_a_bidi_control_in_a_picked_instruction_is_refused"),
    (LEDGER, "a blank instruction is accepted", "return not blank(text) and not any(", "return not any(",
     ONE_LINE + "test_a_blank_looking_instruction_is_refused"),
    # --- the ledger limits
    (MINIYAML, "a number with thousands of digits ends in a traceback",
     '    except ValueError:  # a whole number with too many digits for int()\n        raise YamlError("a number in it has too many digits to read") from None\n', "",
     LIMITS + "test_a_count_with_thousands_of_digits_is_a_clean_refusal_in_every_command"),
    (MINIYAML, "a deep nesting ends in a traceback",
     '    except RecursionError:\n        raise YamlError("nested too deeply to read") from None\n', "",
     LIMITS + "test_nesting_thousands_of_levels_deep_is_a_clean_refusal_in_every_command"),
    (SCHEMA, "a count has no ceiling", '"count": {"type": "integer", "minimum": 0, "maximum": 1000000},', '"count": {"type": "integer", "minimum": 0},',
     LIMITS + "test_a_count_over_the_ceiling_is_refused_and_one_at_the_ceiling_is_read"),
    (SCHEMA, "the count ceiling is one too low", '"count": {"type": "integer", "minimum": 0, "maximum": 1000000},', '"count": {"type": "integer", "minimum": 0, "maximum": 999999},',
     LIMITS + "test_a_count_over_the_ceiling_is_refused_and_one_at_the_ceiling_is_read"),
]


def run_test(project: Path, test: str) -> subprocess.CompletedProcess:
    return subprocess.run([sys.executable, "-B", "-m", "unittest", test], cwd=project / "tests", capture_output=True, text=True)


class ExportMutants(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.scratch = tempfile.TemporaryDirectory()
        cls.project = Path(cls.scratch.name) / "project"
        shutil.copytree(ROOT, cls.project, ignore=shutil.ignore_patterns(".git", "__pycache__"))

    @classmethod
    def tearDownClass(cls):
        cls.scratch.cleanup()

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    @mutantgate.full_only
    def test_with_no_edit_every_named_test_passes_through_the_copy(self):
        for test in sorted({mutant[4] for mutant in MUTANTS}):
            with self.subTest(test):
                done = run_test(self.project, test)
                self.assertEqual(done.returncode, 0, done.stderr)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    @mutantgate.full_only
    def test_every_mutant_is_killed_by_its_named_test(self):
        for script, what, old, new, test in MUTANTS:
            with self.subTest(f"{script}: {what}"):
                path = self.project / SKILL.name / script
                original = path.read_text(encoding="utf-8")
                self.assertEqual(original.count(old), 1, "the mutant must change exactly one place")
                path.write_text(original.replace(old, new), encoding="utf-8")
                try:
                    done = run_test(self.project, test)
                finally:
                    path.write_text(original, encoding="utf-8")
                name = test.rsplit(".", 1)[1]
                self.assertNotEqual(done.returncode, 0, "survived")
                self.assertRegex(done.stderr, rf"(FAIL|ERROR): {name} ", "killed by something other than its named test")

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_control_one_mutant_is_killed_by_its_named_test_and_the_test_passes_without_the_edit(self):
        script, _, old, new, test = MUTANTS[0]
        mutantgate.control(self, self.project / SKILL.name / script, old, new, lambda: run_test(self.project, test).returncode == 0)


if __name__ == "__main__":
    unittest.main()
