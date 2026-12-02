"""Weaken the batch plan on purpose, one place at a time, and show a named test notices.

Each mutant is a one-place edit of one script in a throwaway copy of the whole project. Only the named test runs
against the copy (a plan test takes seconds, so running a whole module per mutant would not be practical), and a mutant
is killed when that test fails. A control run of every named test on the unedited copy must pass first, so a kill is
never the harness breaking. Every named test runs without ruff, eslint or ast-grep installed, so the kills hold with and
without the tools on PATH.

Equivalent mutants are not listed; the one survivor candidate, the tracked-mode guard, is explained in the note at the
foot of MUTANTS.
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

PLAN = "test_fixplan_plan"
TESTED = "test_fixplan_tested"
HOSTILE = "test_fixplan_hostile"
TOOLS = "test_fixplan_tools"
CLI = "test_fixplan_cli"
REVIEW = "test_fixplan_review"
FIXPLAN = "scripts/fixplan.py"
SITES = "scripts/_fixsites.py"
RISK = "scripts/_fixrisk.py"
LEDGER = "scripts/ledger.py"
FILTER = "scripts/_fixfilter.py"
SETTINGS = f"{REVIEW}.RuffSettings"
LFS = f"{REVIEW}.LfsFilter"
COVERS = f"{REVIEW}.TestCommandCovers"
LEDGER_FILE = f"{REVIEW}.LedgerFile"
ROOTED = f"{REVIEW}.SubdirectoryRoot"
TRUST = f"{REVIEW}.TrustedToolOutput"
HOSTILE_JS = f"{REVIEW}.HostileTestFile"
INSIDE = f"{REVIEW}.ToolInsideRepository"
NAMES = f"{REVIEW}.FileNames"
DISCOVERY = f"{REVIEW}.RunnerDiscovery"
UNITTEST = f"{REVIEW}.UnittestDiscovery"
OTHERS = f"{REVIEW}.OtherScriptsKeepTheirCounts"
CAPS = f"{PLAN}.Caps"
NOT_BATCHED = f"{PLAN}.WhatIsNotBatched"
BATCHES = f"{PLAN}.Batches"
UNSAFE = f"{NOT_BATCHED}.test_a_fix_the_tool_marks_unsafe_or_does_not_offer_is_manual_never_batched"
INSERTS = f"{NOT_BATCHED}.test_a_fix_marked_safe_that_only_inserts_text_is_manual_with_every_other_site_of_its_file"
SURVIVORS = "test_fixplan_survivors"
ESLINT_INSERTS = f"{TOOLS}.EslintShim.test_a_fix_that_only_inserts_text_is_manual_even_for_a_rule_on_the_safe_list"
# (script, what the weakening is, text in it, its replacement, the test that must notice)
MUTANTS = [
    # the fix must be marked safe by the tool
    (SITES, "an unsafe ruff fix is marked safe", 'if label == "unsafe":\n        return False,', 'if label == "unsafe":\n        return True,', UNSAFE),
    (SITES, "a ruff fix that only inserts text is marked safe", 'if any(isinstance(edit, dict) and edit.get("location") == edit.get("end_location") for edit in edits or []):', "if False:", INSERTS),
    (SITES, "an eslint fix with an empty range is marked safe", 'if fix["range"][0] == fix["range"][1]:', "if False:", ESLINT_INSERTS),
    (SITES, "a display-only ruff fix is marked safe", 'if label == "display_only":\n        return False,', 'if label == "display_only":\n        return True,', UNSAFE),
    (SITES, "a ruff label this script does not know is marked safe", '    return False, "ruff gave a fix safety label this script does not know, so it is treated as unsafe", spans',
     '    return True, "ruff gave a fix safety label this script does not know, so it is treated as unsafe", spans',
     f"{NOT_BATCHED}.test_a_safety_label_this_script_does_not_know_is_treated_as_unsafe"),
    (SITES, "a site is safe when any one of its diagnostics is", 'if site["safe"] and not item["safe"]:', 'if False:',
     f"{NOT_BATCHED}.test_a_site_with_one_safe_and_one_unsafe_diagnostic_is_not_safe"),
    (FIXPLAN, "a safe fix with no edit is batched", 'elif not site["edits"]:', 'elif False:',
     f"{NOT_BATCHED}.test_a_fix_marked_safe_that_carries_no_edit_cannot_be_sized_or_checked_so_it_is_manual"),
    (SITES, "a notebook cell is treated like a file", 'if item.get("cell") is not None:', 'if False:',
     f"{NOT_BATCHED}.test_a_diagnostic_in_a_notebook_cell_is_manual_because_its_lines_are_not_the_files"),
    (SITES, "an eslint rule off the safe list is safe", "elif message.get(\"suggestions\"):", "elif False:",
     f"{TOOLS}.EslintShim.test_a_suggestion_is_not_a_fix_even_for_a_rule_on_the_safe_list"),
    (SITES, "an eslint fix is safe whatever the rule", "if marked_safe or rule in SAFE_ESLINT_FIXES:", "if True:",
     f"{TOOLS}.EslintShim.test_a_rule_on_the_safe_list_is_batched_and_one_that_is_not_stays_manual"),
    (SITES, "no-var drops off the eslint safe list", 'SAFE_ESLINT_FIXES = frozenset({"no-extra-boolean-cast", "no-useless-rename", "no-var", "prefer-const"})',
     'SAFE_ESLINT_FIXES = frozenset({"no-extra-boolean-cast", "no-useless-rename", "prefer-const"})',
     f"{TOOLS}.EslintShim.test_every_rule_on_the_safe_list_is_batched"),
    (SITES, "the catalog mark is ignored for eslint", "if marked_safe or rule in SAFE_ESLINT_FIXES:", "if rule in SAFE_ESLINT_FIXES:",
     f"{TOOLS}.EslintShim.test_the_catalog_can_mark_a_rules_fixes_safe_and_nothing_else_can"),
    (SITES, "an ast-grep rewrite is safe without the catalog's mark", "                safe = marked_safe\n", "                safe = True\n",
     f"{TOOLS}.AstGrepShim.test_a_rewrite_the_catalog_does_not_mark_safe_is_manual"),
    (SITES, "a rule with no rewrite is safe when marked", 'if match.get("replacement") is None or not isinstance(match.get("replacementOffsets"), dict):',
     'if False:', f"{TOOLS}.AstGrepShim.test_a_rule_with_no_rewrite_is_manual_even_when_marked_safe"),
    (SITES, "ast-grep reads the repository's own config", '"scan", "--config", str(config), ', '"scan", ',
     f"{TOOLS}.AstGrepShim.test_ast_grep_is_given_a_config_of_the_skills_own_not_the_repositorys"),
    (SITES, "eslint runs without permission to load the repository's config", "if not allow_repo_code:", "if False:",
     f"{TOOLS}.EslintShim.test_without_allow_repo_code_eslint_is_not_run_and_nothing_is_planned"),
    (SITES, "ruff is run with a fixing flag", '"--no-cache", "--no-fix", "--exit-zero"', '"--no-cache", "--fix", "--exit-zero"',
     f"{CLI}.Output.test_the_plan_runs_ruff_without_any_fixing_flag"),
    (SITES, "the size of a fix leaves out the lines it adds", "return sum(last - first + 1 + added for first, last, added in edits)",
     "return sum(last - first + 1 for first, last, added in edits)", f"{TOOLS}.AstGrepShim.test_a_rewrite_the_catalog_marks_safe_is_batched"),
    (SITES, "a fix ending at column one touches that last line", 'if end["row"] > start["row"] and end["column"] == 1 else end["row"]',
     'if False else end["row"]', f"{CAPS}.test_the_line_cap_counts_changed_lines_not_sites"),
    # the tested heuristic
    (RISK, "a module no test imports or names counts as tested", 'else (False, "no test file imports or names this module")',
     'else (True, "no test file imports or names this module")', f"{BATCHES}.test_a_site_in_a_module_no_test_names_or_imports_is_never_batched"),
    (RISK, "a Python test that only names a module counts for nothing", 'self.note(stems[found.group("stem")][0], "named", test)\n\n    def _python_imports',
     'pass\n\n    def _python_imports', f"{BATCHES}.test_a_test_that_only_names_the_module_counts_as_testing_it"),
    (RISK, "a stem two Python modules share names both", 'if found and len(stems.get(found.group("stem"), [])) == 1:\n                    self.note',
     'if found and len(stems.get(found.group("stem"), [])) >= 1:\n                    self.note',
     f"{TESTED}.PythonImports.test_a_name_two_modules_share_is_not_enough"),
    (RISK, "a name two JavaScript files share names both", 'if found and len(stems.get(found.group("stem"), [])) == 1:\n                self.note',
     'if found and len(stems.get(found.group("stem"), [])) >= 1:\n                self.note',
     f"{TESTED}.JavaScriptImports.test_a_name_two_files_share_is_not_enough"),
    (RISK, "an ambiguous Python path suffix is accepted", "return matches[0] if len(matches) == 1 else None", "return matches[0] if matches else None",
     f"{TESTED}.PythonImports.test_an_import_that_two_modules_could_satisfy_counts_for_neither"),
    (RISK, "an ambiguous exact package name is accepted", "if len(exact) == 1:\n                return exact[0]", "if exact:\n                return exact[0]",
     f"{TESTED}.PythonImports.test_an_import_that_two_modules_could_satisfy_counts_for_neither"),
    (RISK, "a single-name import is matched by suffix", 'if exact or "." not in name:', "if exact:",
     f"{TESTED}.PythonImports.test_imports_that_do_not_name_the_module_do_not_count"),
    (RISK, "from pkg import mod does not name pkg.mod", 'names.update(f"{module}.{alias.name}" if module else alias.name for alias in node.names if alias.name != "*")',
     "pass", f"{TESTED}.PythonImports.test_forms_of_import_that_name_the_module"),
    (RISK, "a relative import is read as absolute", "if node.level:", "if False:",
     f"{TESTED}.PythonImports.test_a_relative_import_inside_a_test_package_counts"),
    (RISK, "a commented-out JavaScript import counts", 'text = LINE_COMMENT.sub("", strip_block_comments(text))', "pass",
     f"{TESTED}.JavaScriptImports.test_an_alias_a_package_name_a_comment_and_a_climb_out_of_the_repository_do_not_count"),
    (RISK, "a bare package name resolves like a relative path", 'if not (spec in (".", "..") or spec.startswith(("./", "../"))):', "if False:",
     f"{TESTED}.JavaScriptImports.test_a_bare_path_from_a_test_at_the_repository_root_is_not_resolved_either"),
    (RISK, "a .js import is not read as .ts", "candidates += [base[:-len(ext)] + other for other in JS_TO_TS.get(ext, ())]", "pass",
     f"{TESTED}.JavaScriptImports.test_relative_imports_that_resolve_to_the_file_count"),
    (RISK, "a folder import is not read as its index", 'candidates += [f"{base}/index{suffix}" for suffix in JS_SUFFIXES]', "pass",
     f"{TESTED}.JavaScriptImports.test_an_index_file_is_reached_by_its_folder"),
    # public API and risk
    (RISK, "a module that declares __all__ is not public", "if ALL_ASSIGN.search(text):", "if False:", f"{TESTED}.PublicApi.test_python_public_surfaces"),
    (RISK, "a package __init__ is not public", 'if name == "__init__.py":', "if False:", f"{TESTED}.PublicApi.test_python_public_surfaces"),
    (RISK, "a package.json entry is not public", 'if posixpath.splitext(path)[0] in package_entries(root, tracked, path):', "if False:",
     f"{TESTED}.PublicApi.test_typescript_public_surfaces"),
    (RISK, "an export line is not public", "if EXPORT_LINE.match(site):", "if False:", f"{TESTED}.PublicApi.test_typescript_public_surfaces"),
    (RISK, "an untested site costs nothing", "SITE_BASE, SITE_SIZE_STEP, SITE_SIZE_MAX, PUBLIC_POINTS, UNTESTED_POINTS = 1, 3, 10, 25, 40",
     "SITE_BASE, SITE_SIZE_STEP, SITE_SIZE_MAX, PUBLIC_POINTS, UNTESTED_POINTS = 1, 3, 10, 25, 0", f"{BATCHES}.test_the_plan_matches_the_oracle_batch_for_batch"),
    (RISK, "public API adds no risk", "SITE_BASE, SITE_SIZE_STEP, SITE_SIZE_MAX, PUBLIC_POINTS, UNTESTED_POINTS = 1, 3, 10, 25, 40",
     "SITE_BASE, SITE_SIZE_STEP, SITE_SIZE_MAX, PUBLIC_POINTS, UNTESTED_POINTS = 1, 3, 10, 0, 40", f"{BATCHES}.test_the_plan_matches_the_oracle_batch_for_batch"),
    (RISK, "the size of a change adds no risk", "SITE_BASE, SITE_SIZE_STEP, SITE_SIZE_MAX, PUBLIC_POINTS, UNTESTED_POINTS = 1, 3, 10, 25, 40",
     "SITE_BASE, SITE_SIZE_STEP, SITE_SIZE_MAX, PUBLIC_POINTS, UNTESTED_POINTS = 1, 0, 10, 25, 40", f"{BATCHES}.test_the_plan_matches_the_oracle_batch_for_batch"),
    (RISK, "the size of a change has no ceiling", "SITE_BASE, SITE_SIZE_STEP, SITE_SIZE_MAX, PUBLIC_POINTS, UNTESTED_POINTS = 1, 3, 10, 25, 40",
     "SITE_BASE, SITE_SIZE_STEP, SITE_SIZE_MAX, PUBLIC_POINTS, UNTESTED_POINTS = 1, 3, 1000, 25, 40", f"{CLI}.Output.test_the_risk_of_a_site_is_the_sum_of_its_stated_parts"),
    # the order and the caps
    (RISK, "files are packed riskiest last", 'key=lambda f: (-f["peak"], -f["total"], f["path"])', 'key=lambda f: (f["peak"], f["total"], f["path"])',
     f"{BATCHES}.test_the_first_batch_holds_the_riskiest_site_and_risk_never_rises_after_it"),
    (RISK, "a file over a cap is batched anyway", 'if entry["sites"] > max_sites or entry["lines"] > max_lines:', "if False:",
     f"{CAPS}.test_the_default_cap_is_twenty_sites_and_a_file_over_it_is_one_at_a_time"),
    (RISK, "the site cap is passed by one", 'sites_in + entry["sites"] > max_sites or', 'sites_in + entry["sites"] > max_sites + 1 or',
     f"{CAPS}.test_no_batch_ever_passes_either_cap_and_batches_are_the_oracles"),
    (RISK, "the line cap is not applied when filling a batch", ' or lines_in + entry["lines"] > max_lines:', ":",
     f"{CAPS}.test_no_batch_ever_passes_either_cap_and_batches_are_the_oracles"),
    (RISK, "a file over the line cap is batched", 'or entry["lines"] > max_lines:', ":", f"{CAPS}.test_the_line_cap_counts_changed_lines_not_sites"),
    (RISK, "a batch does not start empty", "            sites_in = lines_in = 0\n        batches[-1].append(entry)", "        batches[-1].append(entry)",
     f"{CAPS}.test_no_batch_ever_passes_either_cap_and_batches_are_the_oracles"),
    (FIXPLAN, "sites inside a batch run least risky first", 'key=lambda s: (-s["risk"], s["file"], s["line"]))\n        names',
     'key=lambda s: (s["risk"], s["file"], s["line"]))\n        names', f"{BATCHES}.test_the_plan_matches_the_oracle_batch_for_batch"),
    (FIXPLAN, "the default site cap is changed", "DEFAULT_MAX_SITES, DEFAULT_MAX_LINES = 20, 200", "DEFAULT_MAX_SITES, DEFAULT_MAX_LINES = 25, 200",
     f"{CAPS}.test_the_default_cap_is_twenty_sites_and_a_file_over_it_is_one_at_a_time"),
    (FIXPLAN, "the default line cap is changed", "DEFAULT_MAX_SITES, DEFAULT_MAX_LINES = 20, 200", "DEFAULT_MAX_SITES, DEFAULT_MAX_LINES = 20, 2000",
     f"{CAPS}.test_the_default_cap_is_twenty_sites_and_a_file_over_it_is_one_at_a_time"),
    (FIXPLAN, "a cap may be set above its limit", "if not 1 <= args.max_sites <= LIMIT_MAX_SITES:", "if not 1 <= args.max_sites:",
     f"{CAPS}.test_a_cap_that_is_zero_negative_or_absurd_is_refused"),
    (FIXPLAN, "a line cap may be set above its limit", "if not 1 <= args.max_lines <= LIMIT_MAX_LINES:", "if not 1 <= args.max_lines:",
     f"{CAPS}.test_a_cap_that_is_zero_negative_or_absurd_is_refused"),
    (FIXPLAN, "a cap of zero is accepted", "if not 1 <= args.max_sites <= LIMIT_MAX_SITES:", "if not 0 <= args.max_sites <= LIMIT_MAX_SITES:",
     f"{CAPS}.test_a_cap_that_is_zero_negative_or_absurd_is_refused"),
    # what is never batched
    (FIXPLAN, "a site with no test is batched", "        elif not tested:\n", "        elif False:\n",
     f"{BATCHES}.test_a_site_in_a_module_no_test_names_or_imports_is_never_batched"),
    (FIXPLAN, "a site is batched without a test command", 'if tests["command"] is None:\n            site["disposition"]', 'if False:\n            site["disposition"]',
     f"{NOT_BATCHED}.test_without_a_test_command_nothing_is_batched"),
    (FIXPLAN, "two test commands count as one", "if len(items) == 1:", "if items:",
     f"{NOT_BATCHED}.test_with_two_test_commands_in_the_repository_nothing_is_batched"),
    (FIXPLAN, "test files are edited for a rule that targets them", 'if check["targets_tests"]:\n            site["fix"]', 'if False:\n            site["fix"]',
     f"{NOT_BATCHED}.test_a_rule_that_targets_tests_is_planned_as_manual_only"),
    (FIXPLAN, "files that are not source are planned", 'if classes[item["file"]] == evidence:', "if True:",
     f"{NOT_BATCHED}.test_generated_vendored_fixture_and_test_files_are_left_out_and_counted"),
    (FIXPLAN, "sites outside the rule's scope are planned", 'inside = [d for d in diagnostics if detect.in_scope(check["scope"], d["file"])]',
     "inside = list(diagnostics)", f"{NOT_BATCHED}.test_a_site_outside_the_rules_scope_is_counted_and_left_out"),
    (FIXPLAN, "a read-only file is batched", "elif not os.access(os.path.join(root, path), os.W_OK):", "elif False:",
     f"{HOSTILE}.Hostile.test_a_read_only_file_and_a_symlink_are_not_batched_and_stay_as_they_were"),
    (FIXPLAN, "a file with uncommitted changes is batched", "elif path in dirty:", "elif False:",
     f"{HOSTILE}.Hostile.test_a_dirty_working_tree_is_reported_and_refused_unless_told"),
    # refusals and safety
    (FIXPLAN, "a dirty tree is planned over", 'if not tree["clean"] and not args.allow_dirty:', "if False:",
     f"{HOSTILE}.Hostile.test_a_dirty_working_tree_is_reported_and_refused_unless_told"),
    (FIXPLAN, "a staged change is not dirty", 'parts = git_lines(root, "status", "--porcelain=v1", "-z", "--untracked-files=no", "--ignore-submodules=all")',
     'parts = git_lines(root, "diff", "--name-only", "-z")', f"{HOSTILE}.Hostile.test_a_staged_change_and_a_deleted_file_also_make_the_tree_dirty"),
    (FIXPLAN, "an assume-unchanged file is not dirty", 'if entry[0].islower() or entry[0] == "S"]', 'if False]',
     f"{HOSTILE}.Hostile.test_a_flag_that_hides_changes_from_git_status_is_treated_as_dirty"),
    (FIXPLAN, "a skip-worktree file is not dirty", 'if entry[0].islower() or entry[0] == "S"]', 'if entry[0].islower()]',
     f"{HOSTILE}.Hostile.test_a_flag_that_hides_changes_from_git_status_is_treated_as_dirty"),
    (FIXPLAN, "a clean filter in the repository config is run", 'if scope in ("local", "worktree") and FILTER_KEY.match(key):', "if False:",
     f"{HOSTILE}.Hostile.test_a_git_clean_filter_in_the_repository_config_is_refused_and_never_run"),
    (FIXPLAN, "the git-lfs filter is refused", 'if value not in LFS_OWN_COMMANDS.get(key, ()):', "if True:",
     f"{HOSTILE}.Hostile.test_the_git_lfs_filter_is_not_a_hazard"),
    (FIXPLAN, "the plan file may be written in the repository", "if detect.at_or_below(folder, base):", "if False:",
     f"{HOSTILE}.Hostile.test_the_plan_file_may_not_be_written_inside_the_repository"),
    (FIXPLAN, "the plan file path is not resolved", "real = os.path.realpath(target)\n    folder", "real = os.path.abspath(target)\n    folder",
     f"{HOSTILE}.Hostile.test_a_plan_file_that_is_a_symlink_into_the_repository_is_refused_and_the_target_kept"),
    (FIXPLAN, "a rule that is not accepted is planned", 'if status != "accepted" and not allow_unrecorded:', "if False:",
     f"{CLI}.LedgerGate.test_a_rule_that_is_not_accepted_is_refused_with_its_status"),
    (FIXPLAN, "allow-unrecorded is ignored", 'if status != "accepted" and not allow_unrecorded:', 'if status != "accepted":',
     f"{CLI}.LedgerGate.test_allow_unrecorded_plans_anyway_and_records_that_the_next_step_must_refuse"),
    (FIXPLAN, "a repository with no commit is planned", 'if result.code or not result.out.strip():', "if False:",
     f"{HOSTILE}.Hostile.test_a_repository_with_no_commit_is_refused"),
    (FIXPLAN, "a control character in a name is printed raw", 'return "".join(c if c.isprintable() or c == " " else', 'return "".join(c if True else',
     f"{HOSTILE}.Hostile.test_odd_file_names_are_planned_and_printed_without_raw_control_characters"),
    (FIXPLAN, "a file name in a command is not quoted", 'return " ".join(shlex.quote(part) for part in argv)', 'return " ".join(argv)',
     f"{HOSTILE}.Hostile.test_odd_file_names_are_planned_and_printed_without_raw_control_characters"),
    (FIXPLAN, "the restore command does not name HEAD", '"checkout", "HEAD", "--", *names', '"checkout", "--", *names',
     f"{CLI}.Output.test_the_plan_names_the_test_command_the_revert_command_and_the_undo_command_for_every_batch"),
    (FIXPLAN, "the plan records the wrong blob", 'batch["blobs"] = {name: entries[name][1] for name in names}', 'batch["blobs"] = {name: entries[name][0] for name in names}',
     f"{CLI}.Output.test_the_blob_ids_are_the_ones_git_has_for_the_planned_files"),
    (FIXPLAN, "ruff is applied with unsafe fixes", '"--fix", "--no-unsafe-fixes"', '"--fix", "--unsafe-fixes"',
     f"{CLI}.Output.test_the_apply_command_for_ruff_is_the_safe_fix_on_the_batch_files_only"),
    # the review's fixes (F-1 to F-9): each is undone in one place and a named test must notice
    (SITES, "the plan's run on ruff's own defaults is run on the repository's settings", '*(["--isolated"] if isolated else [])', "*([])",
     f"{SETTINGS}.test_a_fix_is_safe_only_when_ruff_on_its_own_defaults_says_so_too"),
    (SITES, "the label ruff gives on its own defaults is not consulted", "for item in ruff_report(exe, root, check, scope, timeout, True, targets):",
     "for item in ruff_report(exe, root, check, scope, timeout, False, targets):", f"{SETTINGS}.test_a_fix_is_safe_only_when_ruff_on_its_own_defaults_says_so_too"),
    (SITES, "a fix the repository's settings call unsafe is safe when ruff's defaults say so", 'item["safe"] = own["safe"] and item["safe"]',
     'item["safe"] = own["safe"]', f"{SETTINGS}.test_a_fix_the_repositorys_settings_call_unsafe_stays_unsafe"),
    (SITES, "a fix ruff's defaults call unsafe is safe when the repository's settings say so", 'item["safe"] = own["safe"] and item["safe"]',
     'item["safe"] = item["safe"]', f"{SETTINGS}.test_a_fix_is_safe_only_when_ruff_on_its_own_defaults_says_so_too"),
    (SITES, "a fix only the repository's settings report is safe", 'item["safe"], item["why"] = False, "ruff on its own defaults does not report',
     'item["safe"], item["why"] = item["safe"], "ruff on its own defaults does not report',
     f"{SETTINGS}.test_a_site_ruff_reports_only_under_the_repositorys_settings_is_not_safe"),
    (FIXPLAN, "the apply command reads the repository's ruff settings", '[exe, "check", "--isolated", "--select", refs,', '[exe, "check", "--select", refs,',
     f"{SETTINGS}.test_the_apply_command_ignores_the_repositorys_ruff_settings_and_names_the_ruff_the_plan_used"),
    (FIXPLAN, "the apply command names ruff by its bare name", '[exe, "check", "--isolated", "--select", refs,', '["ruff", "check", "--isolated", "--select", refs,',
     f"{SETTINGS}.test_the_apply_command_ignores_the_repositorys_ruff_settings_and_names_the_ruff_the_plan_used"),
    (FIXPLAN, "any filter named lfs is let by when its command starts with git-lfs", 'if value not in LFS_OWN_COMMANDS.get(key, ()):',
     'if not (key.startswith("filter.lfs.") and value.startswith("git-lfs ")):', f"{LFS}.test_a_filter_named_lfs_that_runs_something_else_is_refused_and_never_run"),
    (FIXPLAN, "git-lfs's own commands are refused", 'if value not in LFS_OWN_COMMANDS.get(key, ()):', "if True:",
     f"{LFS}.test_the_commands_git_lfs_installs_for_itself_are_not_a_hazard"),
    (FIXPLAN, "another filter is let by on git-lfs's command", 'LFS_OWN_COMMANDS.get(key, ())', 'LFS_OWN_COMMANDS.get(key, ("git-lfs clean -- %f",))',
     f"{LFS}.test_a_filter_with_another_name_is_refused_even_when_its_command_starts_with_git_lfs"),
    (FIXPLAN, "a test counts without the command running it", 'if tested and tests["command"] is not None:', "if False:",
     f"{COVERS}.test_a_python_test_is_not_covered_by_a_jest_command_in_another_package"),
    (RISK, "the test command's folder is not asked", 'return path[len(folder) + 1:] if path.startswith(folder + "/") else None',
     "return path[len(folder) + 1:]",
     f"{COVERS}.test_cases_where_the_command_runs_the_test_are_batched_and_the_others_are_one_at_a_time"),
    (RISK, "a test outside the command's folder counts", "                if discovers(command, test, self.tracked):", "                if True:",
     f"{COVERS}.test_cases_where_the_command_runs_the_test_are_batched_and_the_others_are_one_at_a_time"),
    (RISK, "a module outside the command's folder counts", "        if below(command, path) is not None:", "        if True:",
     f"{COVERS}.test_cases_where_the_command_runs_the_test_are_batched_and_the_others_are_one_at_a_time"),
    (FIXPLAN, "the plan reads the ledger the way every ledger command does", "ledger.load_valid(path, strict=True)", "ledger.load_valid(path)",
     f"{LEDGER_FILE}.test_a_ledger_that_is_a_symlink_to_an_ordinary_file_is_refused_too"),
    (LEDGER, "the ledger commands refuse a symlinked ledger", "        text = read_strict(path, what)\n    else:", "        text = read_strict(path, what)\n    elif True:\n        text = read_strict(path, what)\n    else:",
     f"{LEDGER_FILE}.test_the_ledger_commands_still_read_a_symlinked_ledger_as_they_always_did_while_the_plan_refuses_it"),
    (LEDGER, "a ledger that is a symlink is read", "if stat.S_ISLNK(os.lstat(path).st_mode):", "if False:",
     f"{LEDGER_FILE}.test_a_ledger_that_is_a_symlink_to_an_ordinary_file_is_refused_too"),
    (LEDGER, "a ledger is opened in a way that waits for a pipe", 'flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0)',
     'flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0)', f"{LEDGER_FILE}.test_a_pipe_where_the_ledger_should_be_is_refused_and_does_not_hang_the_plan"),
    (LEDGER, "a ledger that is not an ordinary file is read", "if not stat.S_ISREG(os.fstat(handle.fileno()).st_mode):", "if False:",
     f"{LEDGER_FILE}.test_a_pipe_where_the_ledger_should_be_is_refused_and_does_not_hang_the_plan"),
    (LEDGER, "a ledger of any size is read", "if len(data) > MAX_LEDGER_BYTES:", "if False:",
     f"{LEDGER_FILE}.test_a_ledger_far_larger_than_any_ledger_is_refused_though_every_rule_in_it_is_valid"),
    (FIXPLAN, "paths from the top of the repository are used as given", "return path[len(prefix):]", "return path",
     f"{ROOTED}.test_a_changed_file_is_recognised_when_the_root_is_a_folder_of_the_repository"),
    (FIXPLAN, "a path outside the root is not written from it", 'return posixpath.relpath(path, prefix.rstrip("/"))', "return path",
     f"{ROOTED}.test_a_change_outside_the_root_blocks_the_tree_but_not_a_clean_file_inside_it"),
    (FIXPLAN, "git is not asked where root is in the repository", "    prefix = top_prefix(root)\n", '    prefix = ""\n',
     f"{ROOTED}.test_a_changed_file_is_recognised_when_the_root_is_a_folder_of_the_repository"),
    (FIXPLAN, "the old name of a renamed file is written from the top", "dirty.append(from_root(parts[index], prefix))", "dirty.append(parts[index])",
     f"{ROOTED}.test_a_staged_rename_names_both_paths_from_the_root"),
    (FIXPLAN, "the plan does not say where its paths start", '"prefix": prefix, ', '"prefix": "", ',
     f"{ROOTED}.test_the_plan_says_where_its_paths_start"),
    (SITES, "an edit that runs backwards is sized", "    if not valid_edits(edits):\n        return 0\n", "",
     f"{TRUST}.test_an_edit_that_ends_before_it_starts_or_starts_before_line_one_is_not_planned"),
    (SITES, "an edit that starts before line one is valid", "and 1 <= edit[0] <= edit[1] and", "and 0 <= edit[0] <= edit[1] and",
     f"{TRUST}.test_an_edit_that_ends_before_it_starts_or_starts_before_line_one_is_not_planned"),
    (SITES, "an edit that ends before it starts is valid", "and 1 <= edit[0] <= edit[1] and", "and 1 <= edit[0] and",
     f"{TRUST}.test_sites_with_impossible_spans_cannot_open_room_under_the_line_cap"),
    (FIXPLAN, "a site whose edit is not a valid span is batched", 'elif not _fixsites.valid_edits(site["edits"]):', "elif False:",
     f"{TRUST}.test_an_edit_that_ends_before_it_starts_or_starts_before_line_one_is_not_planned"),
    (SITES, "a report of the wrong shape is a crash", "except (KeyError, TypeError, ValueError, AttributeError, IndexError):", "except KeyboardInterrupt:",
     f"{TRUST}.test_a_report_of_the_wrong_shape_is_a_refusal_with_exit_three_not_a_traceback"),
    (RISK, "the JavaScript import scan reads on past the next import keyword", "(?:(?!\\b(?:import|export)\\b)[^'\\\"`;])*?", "[^'\\\"`;]*?",
     f"{HOSTILE_JS}.test_a_test_file_that_is_one_import_keyword_after_another_does_not_stall_the_plan"),
    (RISK, "the JavaScript import scan stops after a short stretch", "(?:(?!\\b(?:import|export)\\b)[^'\\\"`;])*?", "[^'\\\"`;]{0,300}?",
     f"{HOSTILE_JS}.test_a_long_import_list_still_resolves_to_its_module"),
    (RISK, "block comments are cut with a pattern that backtracks", 'text = LINE_COMMENT.sub("", strip_block_comments(text))',
     'text = LINE_COMMENT.sub("", re.sub(r"/\\*.*?\\*/", "", text, flags=re.S))',
     f"{HOSTILE_JS}.test_a_test_file_of_unterminated_block_comments_does_not_stall_the_plan"),
    (RISK, "the text after a comment that never ends is kept", '        if end < 0:\n            return "".join(parts)', '        if end < 0:\n            parts.append(text[start:])\n            return "".join(parts)',
     f"{HOSTILE_JS}.test_comments_are_still_ignored_when_reading_imports"),
    (RISK, "a comment may end on the star of the one that opens it", 'end = text.find("*/", start + 2)', 'end = text.find("*/", start + 1)',
     f"{HOSTILE_JS}.test_comments_are_still_ignored_when_reading_imports"),
    (SITES, "a program of the repository found on the PATH is run", "if exe and any(detect.at_or_below(Path(exe), Path(base)) for base in (root, detect.repository_top(root))):",
     "if False:", f"{INSIDE}.test_a_tool_the_path_reaches_inside_the_repository_is_not_run"),
    (SITES, "a link on the PATH is not followed to where it leads", "exe = os.path.realpath(found) if found else None", "exe = found",
     f"{INSIDE}.test_a_symlink_on_the_path_that_leads_into_the_repository_is_not_run_either"),
    (SITES, "only the scanned folder counts as the repository", "for base in (root, detect.repository_top(root))):", "for base in (root,)):",
     f"{INSIDE}.test_a_tool_elsewhere_in_the_repository_than_the_scanned_folder_is_not_run_either"),
    # the test a site counts on must be one the runner collects
    (RISK, "a helper under tests is collected by pytest", "and any(pattern.match(name) for pattern in PY_NAMED)", "and name.endswith(\".py\")",
     f"{DISCOVERY}.test_a_module_only_a_helper_under_tests_imports_is_not_tested_under_pytest"),
    (RISK, "pytest is read with any option", "all(word in PYTEST_FLAGS for word in words[3:])", "True",
     f"{UNITTEST}.test_a_command_the_plan_cannot_read_collects_nothing"),
    (RISK, "pytest collects without the plan having found it unconfigured", 'runner == "pytest" and ', "",
     f"{UNITTEST}.test_pytest_collects_nothing_unless_the_plan_found_no_configuration_for_it"),
    (RISK, "a pytest configuration is not asked about", 'return None if pytest_configured(os.path.join(root, folder), top) else "pytest"',
     'return "pytest"', f"{DISCOVERY}.test_a_pytest_configuration_makes_tested_unknown_and_no_configuration_leaves_it_credited"),
    (RISK, "a pytest configuration file is not noticed", 'PYTEST_CONFIG_FILES = ("pytest.ini", ".pytest.ini", "pytest.toml", ".pytest.toml")',
     'PYTEST_CONFIG_FILES = ()', f"{DISCOVERY}.test_a_pytest_configuration_makes_tested_unknown_and_no_configuration_leaves_it_credited"),
    (RISK, "a pytest table in a settings file is not noticed", "if data is not None and table.search(data.decode(\"utf-8\", \"replace\")):",
     "if False:", f"{DISCOVERY}.test_a_pytest_configuration_makes_tested_unknown_and_no_configuration_leaves_it_credited"),
    (RISK, "a pytest configuration above the command's folder is not noticed", "                return True\n        parent = os.path.dirname(folder)\n        if folder == top or parent == folder:\n            return False\n        folder = parent\n\n\ndef js_configured",
     "                return True\n        parent = os.path.dirname(folder)\n        if True:\n            return False\n        folder = parent\n\n\ndef js_configured", f"{DISCOVERY}.test_a_pytest_configuration_above_the_package_makes_tested_unknown_too"),
    (RISK, "the pattern in the unittest command is ignored", 'elif flag in ("-p", "--pattern"):\n                pattern = value',
     'elif flag in ("-p", "--pattern"):\n                pass', f"{DISCOVERY}.test_the_pattern_in_the_command_decides_which_tests_count"),
    (RISK, "the start folder of the unittest command is ignored", 'if not (start == "." or relative.startswith(start + "/")):\n        return False',
     'if False:\n        return False', f"{UNITTEST}.test_the_plan_collects_the_files_unittest_runs_and_no_others"),
    (RISK, "unittest is taken to enter a folder that is not a package", "        if not package(inner):\n            return False", "        if False:\n            return False",
     f"{UNITTEST}.test_the_plan_collects_the_files_unittest_runs_and_no_others"),
    (RISK, "a file name unittest cannot import is collected", "return bool(UNITTEST_FILE.match(name)) and fnmatch.fnmatchcase(name, pattern)",
     "return fnmatch.fnmatchcase(name, pattern)", f"{UNITTEST}.test_the_plan_collects_the_files_unittest_runs_and_no_others"),
    (RISK, "an option unittest discover is not known to ignore is let by", "        elif arg not in UNITTEST_FLAGS:\n            return False",
     "        elif False:\n            return False", f"{UNITTEST}.test_a_command_the_plan_cannot_read_collects_nothing"),
    (RISK, "only the first of commands joined by && is asked", "any(collects(segment, relative, package, command.get(\"runner\")) for segment in segments if segment)",
     "collects(segments[0], relative, package, command.get(\"runner\"))", f"{DISCOVERY}.test_commands_joined_by_and_are_each_asked"),
    (RISK, "a command that cannot be split is taken as collecting", "    except ValueError:\n        return False\n    segments", "    except ValueError:\n        return True\n    segments",
     f"{UNITTEST}.test_a_command_the_plan_cannot_read_collects_nothing"),
    (RISK, "any package script a JavaScript manager runs collects tests", 'words[1:] == ["run", "test"]', 'words[1:2] == ["run"]',
     f"{UNITTEST}.test_a_command_the_plan_cannot_read_collects_nothing"),
    (FIXPLAN, "a lint script can be the one test command", 'items = [i for i in listed if not _fixrisk.is_not_a_test_script(i["command"])]',
     "items = list(listed)", f"{DISCOVERY}.test_a_lint_or_typecheck_script_is_not_a_test_command_and_collects_nothing"),
    (RISK, "jest collects any JavaScript file under tests", 'return bool(JEST_TEST.match(name)) or ("__tests__" in relative.split("/")[:-1] and relative.endswith(JEST_ENDINGS))',
     "return relative.endswith(JEST_ENDINGS)", f"{DISCOVERY}.test_jest_collects_dot_test_and_dot_spec_names_and_files_under_dunder_tests"),
    (RISK, "jest does not collect files under __tests__", 'return bool(JEST_TEST.match(name)) or ("__tests__" in relative.split("/")[:-1] and relative.endswith(JEST_ENDINGS))',
     "return bool(JEST_TEST.match(name))", f"{DISCOVERY}.test_jest_collects_dot_test_and_dot_spec_names_and_files_under_dunder_tests"),
    (RISK, "jest collects the module and common-js endings", 'JEST_TEST = re.compile(r"^.+\\.(?:test|spec)\\.[jt]sx?$")', 'JEST_TEST = re.compile(r"^.+\\.(?:test|spec)\\.[cm]?[jt]sx?$")',
     f"{DISCOVERY}.test_javascript_tests_count_only_when_the_test_script_names_the_runner_that_collects_them"),
    (RISK, "vitest does not collect the module and common-js endings", 'VITEST_TEST = re.compile(r"^.+\\.(?:test|spec)\\.[cm]?[jt]sx?$")', 'VITEST_TEST = re.compile(r"^.+\\.(?:test|spec)\\.[jt]sx?$")',
     f"{DISCOVERY}.test_javascript_tests_count_only_when_the_test_script_names_the_runner_that_collects_them"),
    (RISK, "vitest is taken to collect files under __tests__", "        if runner == \"vitest\":\n            return bool(VITEST_TEST.match(name))",
     "        if runner == \"vitest\":\n            return bool(VITEST_TEST.match(name)) or \"__tests__\" in relative.split(\"/\")[:-1]",
     f"{DISCOVERY}.test_javascript_tests_count_only_when_the_test_script_names_the_runner_that_collects_them"),
    (RISK, "a test script with arguments is taken to be the bare runner", "    return words[0] if all(word in JS_RUNNER_FLAGS for word in rest) else None", "    return words[0]",
     f"{DISCOVERY}.test_javascript_tests_count_only_when_the_test_script_names_the_runner_that_collects_them"),
    (RISK, "the allowed flags are not allowed", 'JS_RUNNER_FLAGS = frozenset({"--ci", "--coverage"})', "JS_RUNNER_FLAGS = frozenset()", f"{DISCOVERY}.test_javascript_tests_count_only_when_the_test_script_names_the_runner_that_collects_them"),
    (RISK, "npx is not read", 'if words[:1] == ["npx"]:\n        words = words[1:]', "if False:\n        words = words[1:]", f"{DISCOVERY}.test_javascript_tests_count_only_when_the_test_script_names_the_runner_that_collects_them"),
    (RISK, "vitest run is not read", 'if words[0] == "vitest" and rest[:1] == ["run"]:', "if False:", f"{DISCOVERY}.test_javascript_tests_count_only_when_the_test_script_names_the_runner_that_collects_them"),
    (RISK, "run is let by after jest", 'if words[0] == "vitest" and rest[:1] == ["run"]:', 'if rest[:1] == ["run"]:', f"{DISCOVERY}.test_javascript_tests_count_only_when_the_test_script_names_the_runner_that_collects_them"),
    (RISK, "the runner is not asked for a JavaScript test command", '        if runner == "jest":\n', '        if runner != "vitest":\n',
     f"{UNITTEST}.test_npm_run_test_collects_nothing_without_a_known_runner"),
    # what the plan leaves out on top of inventory's classes, and nothing else changes
    (FIXPLAN, "the plan uses inventory's classes alone", 'classes = _fixfilter.refine(root, inventory.classify_paths(root, sorted({d["file"] for d in inside}), tracked))',
     'classes = inventory.classify_paths(root, sorted({d["file"] for d in inside}), tracked)', f"{NAMES}.test_names_that_mark_a_test_are_left_out_as_tests"),
    (FILTER, "other names of a test file are not read", 'EXTRA_TEST_NAME = re.compile(r"(^tests?\\.\\w+$|[_-](tests?|specs?)\\.\\w+$|[a-z0-9]Tests?\\.\\w+$|^Tests?\\.\\w+$)")',
     'EXTRA_TEST_NAME = re.compile(r"(?!)")', f"{NAMES}.test_names_that_mark_a_test_are_left_out_as_tests"),
    (FILTER, "other names of a test file match in any case", '|^Tests?\\.\\w+$)")', '|^Tests?\\.\\w+$)", re.I)',
     f"{NAMES}.test_ordinary_names_that_only_look_like_those_stay_in_the_plan"),
    (FILTER, "build output folders are source", 'EXTRA_GENERATED_DIRS = frozenset({"build", "out", "target", "gen"})', "EXTRA_GENERATED_DIRS = frozenset()",
     f"{NAMES}.test_build_output_folders_and_generated_names_are_left_out_as_generated"),
    (FILTER, "folder names are matched in the case they are written", 'directories, name = set(parts[:-1]), path.rsplit("/", 1)[-1]', 'directories, name = set(path.split("/")[:-1]), path.rsplit("/", 1)[-1]',
     f"{NAMES}.test_build_output_folders_and_generated_names_are_left_out_as_generated"),
    (FILTER, "names that say generated are source", 'EXTRA_GENERATED_NAME = re.compile(r"(_generated\\.\\w+$|\\.gen\\.\\w+$)")', 'EXTRA_GENERATED_NAME = re.compile(r"(?!)")',
     f"{NAMES}.test_build_output_folders_and_generated_names_are_left_out_as_generated"),
    (FILTER, "a header that says generated by is not read", 'inventory.GENERATED_HEADER.pattern + rb"|Generated by")', "inventory.GENERATED_HEADER.pattern)",
     f"{NAMES}.test_a_file_that_says_in_its_first_lines_that_it_was_generated_is_left_out_as_generated"),
    (FILTER, "no header is read", "if data is not None and GENERATED_HEADER.search(data[:inventory.HEADER_BYTES]):", "if False:",
     f"{NAMES}.test_a_file_that_says_in_its_first_lines_that_it_was_generated_is_left_out_as_generated"),
    (FILTER, "a header anywhere in the file counts", "GENERATED_HEADER.search(data[:inventory.HEADER_BYTES])", "GENERATED_HEADER.search(data)",
     f"{NAMES}.test_a_header_far_below_the_top_of_a_file_does_not_make_it_generated"),
    (FILTER, "vendored copies under other names are source", 'EXTRA_VENDORED_DIRS = frozenset({"_vendor", "extern", "external", "deps", "site_packages", ".tox"})',
     "EXTRA_VENDORED_DIRS = frozenset()", f"{NAMES}.test_folders_that_hold_a_vendored_copy_are_left_out_as_vendored"),
    (RISK, "jest and vitest configuration is not looked for", "or js_configured(os.path.join(root, folder), top):", ":",
     f"{REVIEW}.RunnerDiscovery.test_any_jest_or_vitest_configuration_makes_tested_unknown_and_no_configuration_leaves_it_credited"),
    (RISK, "configuration files are not found by name", "if any(JS_CONFIG_NAME.match(name) for name in os.listdir(folder)):", "if False:",
     f"{REVIEW}.RunnerDiscovery.test_any_jest_or_vitest_configuration_makes_tested_unknown_and_no_configuration_leaves_it_credited"),
    (RISK, "a vitest workspace or projects file is not configuration", "|vitest\\.(?:workspace|projects))", ")",
     f"{REVIEW}.RunnerDiscovery.test_any_jest_or_vitest_configuration_makes_tested_unknown_and_no_configuration_leaves_it_credited"),
    (RISK, "a jest key in package.json is not configuration", 'if data is None or "jest" in json.loads(data.decode("utf-8", "replace")):', "if data is None:",
     f"{REVIEW}.RunnerDiscovery.test_any_jest_or_vitest_configuration_makes_tested_unknown_and_no_configuration_leaves_it_credited"),
    (RISK, "configuration above the package is not looked for", "        parent = os.path.dirname(folder)\n        if folder == top or parent == folder:\n            return False\n        folder = parent\n\n\ndef test_runner",
     "        return False\n\n\ndef test_runner",
     f"{REVIEW}.RunnerDiscovery.test_any_jest_or_vitest_configuration_makes_tested_unknown_and_no_configuration_leaves_it_credited"),
    # a plan's own edges: where it may be written, what it is based on, and which reports are sites
    (FIXPLAN, "a plan file inside the repository's top is allowed when the root is a folder below it", 'for base in (Path(root), Path(detect.repository_top(root))):', 'for base in (Path(root),):', f"{SURVIVORS}.RuffPlans.test_the_plan_file_may_not_go_anywhere_in_the_repository_even_when_the_root_is_a_folder_below_its_top"),
    (SITES, 'an astral character is counted as one unit in an eslint offset', 'position += sum(2 if ord(char) > 0xFFFF else 1 for char in text[last:found.end()])', 'position += len(text[last:found.end()])', f"{SURVIVORS}.EslintPlans.test_a_fix_that_starts_at_a_line_break_after_an_astral_character_covers_the_line_before"),
    (SITES, "the lines an eslint message reports are left out of a site's span", 'return [min(first, reported[0]), max(last, reported[1]), added_lines(replacement)]', 'return [first, last, added_lines(replacement)]', f"{SURVIVORS}.EslintPlans.test_the_span_of_a_site_covers_the_lines_the_message_reports_as_well_as_the_lines_of_its_fix"),
    (SITES, 'an eslint message of another rule is a site', 'if rule not in check["refs"]:\n                continue', 'if False:\n                continue', f"{SURVIVORS}.EslintPlans.test_a_message_of_another_rule_or_of_no_rule_is_not_a_site"),
    (SITES, 'a ruff diagnostic of another rule is a site', 'if not code or not code.startswith(tuple(check["refs"])):', 'if not code:', f"{SURVIVORS}.RuffPlans.test_a_diagnostic_of_another_rule_is_not_a_site_of_this_one"),
    (SITES, 'two reports of one line list their edits twice', 'site["edits"] += [list(edit) for edit in item["edits"] if list(edit) not in site["edits"]]', 'site["edits"] += [list(edit) for edit in item["edits"]]', f"{SURVIVORS}.RuffPlans.test_two_rules_reporting_one_line_with_the_same_fix_make_one_edit_of_one_line"),
    (FIXPLAN, 'the plan records the commit twice and never the tree', 'for name in ("HEAD", "HEAD^{tree}"):', 'for name in ("HEAD", "HEAD"):', f"{SURVIVORS}.RuffPlans.test_the_plan_is_based_on_the_commit_and_the_tree_of_head"),
    (FIXPLAN, 'a file hidden from git status is not counted as changed', 'dirty = set(tree["dirty"]) | set(tree["hidden"])', 'dirty = set(tree["dirty"])', f"{SURVIVORS}.RuffPlans.test_a_file_hidden_from_git_status_is_not_planned_even_when_a_dirty_tree_is_allowed"),
]
# Not listed, with the reason: the check that a ledger's byte count is not past its cap happens once, on the bytes read, so
# there is no second place to undo; the guard `added >= 0` in valid_edits cannot be reached by any tool's output (an added
# count is a line count); and "eslint is taken from the repository" (the repository's node_modules copy added as a second
# name to look up) no longer changes any plan, because a program found inside the repository is refused whatever name found it.
# The tracked-mode guard in fixplan.py (`elif mode not in ("100644", "100755")`) is not listed: a tracked symlink is
# already left out as a file that is not a regular file before the guard is reached, so removing it changes no plan.


def run_test(project: Path, test: str) -> bool:
    done = subprocess.run([sys.executable, "-B", "-m", "unittest", test], cwd=project / "tests", capture_output=True, text=True)
    return done.returncode == 0


class PlanMutants(unittest.TestCase):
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
        for test in sorted({m[4] for m in MUTANTS}):
            with self.subTest(test):
                self.assertTrue(run_test(self.project, test))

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
                    self.assertFalse(run_test(self.project, test), f"survived {test}")
                finally:
                    path.write_text(original, encoding="utf-8")

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_control_one_mutant_is_killed_by_its_named_test_and_the_test_passes_without_the_edit(self):
        script, _, old, new, test = MUTANTS[0]
        mutantgate.control(self, self.project / SKILL.name / script, old, new, lambda: run_test(self.project, test))


if __name__ == "__main__":
    unittest.main()
