"""Weaken inventory's instruction-health checks on purpose and show the named test notices.

Each mutant is a one-place edit of a script in a throwaway copy of the whole project. Its named test is run on the copy,
alone, and must fail there. A control run with no edit must pass first, so a kill is never the harness breaking.

Not listed, because the edit changes nothing a command can see: dropping the `"."` and `".."` entries from the filter on
the places a path is looked for in `path_to_look_up`. A path that names the repository itself or its parent exists, so it is
never reported either way.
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

HEALTH = "scripts/_instrhealth.py"
RUNNERS = "scripts/_runners.py"
INVENTORY = "scripts/inventory.py"
COMMANDS = "test_health_commands."
GUARDS = "test_health_guards.NotFlagged."
SECTIONS = "test_health_sections.Sections."
HIDDEN = "test_health_hidden.Hidden."
HOSTILE = "test_health_hidden.HostileInput."
UNREADABLE = "test_health_unreadable.Unreadable."
OWN = "test_health_unreadable.OwnFilesAndLinks."

LISTS = COMMANDS + "NamedButMissing.test_it_lists_exactly_what_the_operating_system_and_the_manifests_say_is_missing"
TASK = COMMANDS + "NamedButMissing.test_the_task_sample_lists_two_bad_commands_and_the_bad_path_and_nothing_that_exists"
NESTED = COMMANDS + "WhichFilesAndWhere.test_a_nested_file_is_read_against_its_own_folder_and_the_repository_root"
OTHER_FILES = COMMANDS + "WhichFilesAndWhere.test_other_instruction_files_are_checked_and_skill_folders_and_the_ledger_are_not"
SUFFIX = COMMANDS + "WhichFilesAndWhere.test_a_line_and_column_suffix_is_dropped_before_the_path_is_looked_up"
FENCED = COMMANDS + "Commands.test_fenced_shell_blocks_and_chained_commands_are_read_line_by_line"
PNPM = COMMANDS + "Commands.test_pnpm_run_npm_run_and_just_are_checked_against_package_json_and_the_justfile"
BARE_RUNNER = COMMANDS + "Commands.test_a_bare_pnpm_command_and_any_yarn_command_may_run_a_program_from_node_modules_and_are_not_judged"
FOLDER_RUNNER = COMMANDS + "Commands.test_a_runner_given_with_the_folder_of_its_program_is_still_read"
RUNNER_LIST = COMMANDS + "Commands.test_a_runner_that_is_not_on_the_list_is_never_flagged"
MAKE_OPTIONS = COMMANDS + "Commands.test_make_options_that_take_a_value_make_the_command_unreadable_so_it_is_not_flagged"
MAKE_PLAIN = COMMANDS + "Commands.test_make_with_no_target_variables_and_options_without_values"
MAKE_INCLUDE = COMMANDS + "Commands.test_a_makefile_that_includes_another_or_names_a_target_with_a_variable_cannot_be_judged"
MAKE_PATTERN = COMMANDS + "Commands.test_a_pattern_rule_and_a_phony_name_count_as_targets"
MAKE_LONG = COMMANDS + "Commands.test_a_makefile_line_of_a_hundred_thousand_spaces_finishes_quickly_and_leaves_make_unjudged"
PATTERN_CAP = COMMANDS + "Commands.test_a_makefile_with_a_very_large_number_of_pattern_rules_is_not_judged_but_a_modest_one_is"
NAME_CAP = COMMANDS + "Commands.test_a_manifest_with_more_than_twenty_thousand_targets_is_not_judged"
JUST_LONG = COMMANDS + "Commands.test_a_justfile_line_of_a_hundred_thousand_characters_finishes_quickly_and_leaves_just_unjudged"
NO_MANIFEST = COMMANDS + "Commands.test_no_manifest_of_a_kind_means_that_kind_of_command_is_not_judged"
OWN_MANIFEST = COMMANDS + "Commands.test_a_manifest_in_a_vendored_or_test_folder_is_not_the_repositorys_own"
ANY_PACKAGE = COMMANDS + "Commands.test_a_script_in_any_package_json_of_the_repository_counts"
BAD_PACKAGE = COMMANDS + "Commands.test_a_package_json_that_cannot_be_parsed_leaves_the_section_inconclusive"
JUST = COMMANDS + "Commands.test_a_just_alias_is_a_recipe_name_and_an_import_leaves_just_unjudged"
CAP = COMMANDS + "OutputShape.test_the_report_is_capped_like_the_other_lists_and_still_counts_every_finding"
LINKS = COMMANDS + "Links.test_a_link_to_a_bare_file_name_an_anchor_or_a_reference_definition_is_judged_as_a_path"
CLEAN = COMMANDS + "NamedButMissing.test_a_repository_whose_instruction_files_hold_nothing_wrong_is_clean"

GLOB = GUARDS + "test_a_glob_is_not_a_path"
PLACEHOLDER = GUARDS + "test_a_placeholder_is_not_a_path"
URL = GUARDS + "test_a_url_is_not_a_path"
ABSOLUTE = GUARDS + "test_an_absolute_path_outside_the_repository_and_a_home_path_are_not_flagged"
CLIMBS = GUARDS + "test_a_path_that_climbs_out_of_the_repository_is_not_flagged"
EXAMPLE_FENCE = GUARDS + "test_a_fenced_block_labelled_as_an_example_is_never_read"
OTHER_FENCE = GUARDS + "test_commands_in_other_fence_languages_and_in_plain_prose_are_not_commands"
FOR_EXAMPLE = GUARDS + "test_a_line_that_says_for_example_is_an_example"
BUILD = GUARDS + "test_folders_that_exist_only_after_a_build_or_an_install_are_not_flagged"
SENSITIVE = GUARDS + "test_a_sensitive_path_is_never_judged"
BARE = GUARDS + "test_a_bare_name_in_code_and_a_word_pair_with_a_slash_are_not_paths"
BRANCH = GUARDS + "test_a_branch_name_prefix_is_not_a_path"
GIT_REF = GUARDS + "test_a_git_ref_is_not_a_path"
MIME = GUARDS + "test_a_mime_type_is_not_a_path"
OPTION = GUARDS + "test_an_option_a_variable_and_a_key_value_are_not_paths"
COMMAND_PLACEHOLDER = GUARDS + "test_placeholders_in_commands_are_not_targets"
IN_COMMENT = GUARDS + "test_a_path_inside_an_html_comment_is_not_read_as_prose"
LONG_CAP = HOSTILE + "test_a_line_of_more_than_500_characters_is_not_read_for_paths_or_commands"
INSIDE = "test_health_guards.InsideTheRepository.test_an_absolute_path_under_the_repository_root_is_checked"

COPIED = SECTIONS + "test_a_section_copied_verbatim_is_reported_once_with_both_places"
NEAR = SECTIONS + "test_a_near_copy_with_one_word_changed_is_not_a_copy"
SHORT = SECTIONS + "test_a_section_with_fewer_than_three_body_lines_is_not_counted"
BLANKS = SECTIONS + "test_blank_lines_do_not_count_toward_the_three"
HEADING_DIFF = SECTIONS + "test_a_different_heading_over_the_same_body_is_not_a_copy_and_a_blank_line_between_is_not_a_difference"
SAME_FOLDER = SECTIONS + "test_only_the_pair_in_one_folder_is_compared_and_other_files_are_not"
IN_FENCE = SECTIONS + "test_a_line_that_looks_like_a_heading_inside_a_fence_does_not_end_a_section"
TRAILING = SECTIONS + "test_windows_line_endings_and_trailing_spaces_do_not_hide_a_copy"

ON_LINES = HIDDEN + "test_a_comment_directive_is_reported_on_its_own_line_and_its_text_is_not_repeated"
CHARACTERS = HIDDEN + "test_invisible_and_bidirectional_characters_are_reported_by_hidden_unicode_only"
WRAPPED = HIDDEN + "test_a_comment_that_wraps_a_fenced_block_is_one_comment_and_is_reported_at_its_opening_line"
COMMENTED_FENCE = HIDDEN + "test_commands_and_paths_inside_a_commented_out_fence_are_not_read_as_live"
SWALLOW = HIDDEN + "test_a_fence_opened_inside_a_comment_does_not_swallow_the_text_after_it"
ANYWHERE = HIDDEN + "test_a_comment_is_reported_wherever_it_stands_next_to_backticks_too"
TWO_COMMENTS = HIDDEN + "test_a_comment_opened_after_a_closed_one_on_the_same_line_is_found"
MULTI = HIDDEN + "test_a_multi_line_comment_is_reported_at_the_line_where_it_opens"
UNCLOSED = HIDDEN + "test_a_comment_that_is_never_closed_runs_to_the_end_and_is_reported"
MARKERS = HIDDEN + "test_short_comments_and_every_exact_documented_marker_are_not_directives"
FREE_TEXT = HIDDEN + "test_no_exempt_marker_lets_free_text_ride_along"
FENCED_CAP = HOSTILE + "test_a_fenced_shell_line_of_more_than_500_characters_is_not_read_and_a_shorter_one_is"
CLIPPED = HOSTILE + "test_text_of_the_file_shown_in_a_reason_is_cut_short"
BACKTICK_LINE = HIDDEN + "test_triple_backtick_inline_code_is_not_a_fence_and_hides_nothing_after_it"
FOREIGN = OWN + "test_vendored_generated_fixture_and_test_instruction_files_are_not_judged_and_are_counted"
LINK_NOTE = OWN + "test_a_link_to_another_checked_instruction_file_is_skipped_with_a_note_that_names_both"
OTHER_LINKS = OWN + "test_any_other_link_is_still_inconclusive_and_is_never_followed"
LOOKALIKE = HIDDEN + "test_a_comment_that_only_starts_like_a_documented_marker_is_still_a_directive"
FENCED_COMMENT = HIDDEN + "test_a_comment_is_reported_wherever_it_stands_fenced_nested_or_after_a_stray_fence"
THRESHOLD = HIDDEN + "test_a_comment_is_judged_by_its_length_in_characters_not_by_its_words"
SKILL_FOLDER = HIDDEN + "test_hidden_characters_in_a_skill_folder_stay_with_the_existing_scan_only"

DIRECTORY = UNREADABLE + "test_a_directory_named_like_an_instruction_file_is_inconclusive_with_a_reason"
NOT_UTF8 = UNREADABLE + "test_a_file_that_is_not_utf8_is_inconclusive_with_a_reason_and_is_not_guessed_at"
OTHERS_STILL = UNREADABLE + "test_the_other_files_are_still_checked_and_their_findings_are_listed"
SENSITIVE_FILE = UNREADABLE + "test_a_sensitive_path_that_looks_like_an_instruction_file_is_never_opened_or_counted"

SEGMENT = 'SEGMENT = re.compile(r"\\.{1,2}|[\\w.+-]+")'
# (script, what the weakening is, text in it, its replacement, the test that must fail)
MUTANTS = [
    # --- the five faults the task names
    (HEALTH, "an existing path is flagged and a missing one is not",
     "if looked is None or (number, looked[0]) in seen or any(os.path.exists(os.path.join(ctx.root, place)) for place in looked[1]):",
     "if looked is None or (number, looked[0]) in seen or not any(os.path.exists(os.path.join(ctx.root, place)) for place in looked[1]):", LISTS),
    (RUNNERS, "any command is read as a make command (the runner list is ignored)",
     '    return [("just", args[0])] if args and re.fullmatch(r"[A-Za-z_][\\w-]*", args[0]) else []\n    return []',
     '    return [("just", args[0])] if args and re.fullmatch(r"[A-Za-z_][\\w-]*", args[0]) else []\n    return make_lookups(args)', RUNNER_LIST),
    (HEALTH, "a near-copy is a copy (a line is compared by its first word)",
     "        elif start is not None and line.strip():\n            block.append(line.rstrip())",
     "        elif start is not None and line.strip():\n            block.append(line.split()[0])", NEAR),
    (HEALTH, "an unreadable file does not make the report inconclusive",
     'status = "inconclusive" if reasons else "findings" if items else "clean"', 'status = "findings" if items else "clean"', DIRECTORY),
    (HEALTH, "a path is reported one line late", "for number, line in enumerate(doc.visible(), 1):\n        if not line.strip() or len(doc.lines",
     "for number, line in enumerate(doc.visible(), 0):\n        if not line.strip() or len(doc.lines", LISTS),
    (HEALTH, "a command is reported one line early", "enumerate(zip(doc.visible(), doc.fenced, doc.example), 1)", "enumerate(zip(doc.visible(), doc.fenced, doc.example), 0)", LISTS),
    (HEALTH, "a hidden comment is reported one line early", "comment = (number, [])", "comment = (number - 1, [])", ON_LINES),
    (HEALTH, "a copied section is reported one line late", "for number, (line, fenced) in enumerate(zip(doc.lines, doc.fenced), 1):",
     "for number, (line, fenced) in enumerate(zip(doc.lines, doc.fenced), 0):", COPIED),
    # --- unreadable files
    (HEALTH, "a file that cannot be read is dropped without a reason", 'reasons.append({"file": path, "kind": "unreadable",',
     '(lambda *_: None)({"file": path, "kind": "unreadable",', DIRECTORY),
    (HEALTH, "a file that is not UTF-8 is dropped without a reason", 'reasons.append({"file": path, "kind": "not-utf8",',
     '(lambda *_: None)({"file": path, "kind": "not-utf8",', NOT_UTF8),
    (HEALTH, "a file that is not UTF-8 is read with replacement characters", 'text = data.decode("utf-8")', 'text = data.decode("utf-8", "replace")', NOT_UTF8),
    (HEALTH, "a reason makes the report inconclusive only when nothing was found",
     'status = "inconclusive" if reasons else "findings" if items else "clean"', 'status = "inconclusive" if reasons and not items else "findings" if items else "clean"', OTHERS_STILL),
    (HEALTH, "an unparsable manifest is not said", 'if verdict == "unjudged" and manifest.unreadable:', "if False:", BAD_PACKAGE),
    (HEALTH, "every file that was named counts as checked", '"files_checked": len(documents)', '"files_checked": len(paths)', OTHERS_STILL),
    (INVENTORY, "a sensitive path is opened for the health report", 'if file_class[p] != "sensitive" and is_health_file(p)]', "if is_health_file(p)]", SENSITIVE_FILE),
    (INVENTORY, "a skill folder and the ledger are read as the repository's own instructions", "    return lowered != LEDGER_RULES and not any(", "    return True or not any(", OTHER_FILES),
    (INVENTORY, "the list is not capped", '"findings": capped(health["items"])}', '"findings": health["items"]}', CAP),
    # --- paths
    (HEALTH, "the folder of the file is not tried", "places = [os.path.normpath(os.path.join(folder, path)), os.path.normpath(path)]", "places = [os.path.normpath(path)]", NESTED),
    (HEALTH, "the repository root is not tried", "places = [os.path.normpath(os.path.join(folder, path)), os.path.normpath(path)]", "places = [os.path.normpath(os.path.join(folder, path))]", NESTED),
    (HEALTH, "a line suffix is kept", 'LINE_SUFFIX = re.compile(r":\\d+(?::\\d+)?\\Z|::.*\\Z")', 'LINE_SUFFIX = re.compile(r"(?!)")', SUFFIX),
    (HEALTH, "a glob is a path", SEGMENT, 'SEGMENT = re.compile(r"\\.{1,2}|[\\w.+*?\\[\\]-]+")', GLOB),
    (HEALTH, "a placeholder in braces, angle brackets or a variable is a path", SEGMENT, 'SEGMENT = re.compile(r"\\.{1,2}|[\\w.+{}<>$-]+")', PLACEHOLDER),
    (HEALTH, "a URL is a path (a colon and an empty part are allowed in a path)", SEGMENT, 'SEGMENT = re.compile(r"\\.{1,2}|[\\w.+:-]*")', URL),
    (HEALTH, "a home path is a path", SEGMENT, 'SEGMENT = re.compile(r"\\.{1,2}|[\\w.+~-]+")', ABSOLUTE),
    (HEALTH, "an option, a key and a scope are paths", SEGMENT, 'SEGMENT = re.compile(r"\\.{1,2}|[\\w.+=@%-]+")', OPTION),
    (HEALTH, "a path that climbs out of the repository is judged", 'and not place.startswith("../")]', "]", CLIMBS),
    (HEALTH, "an absolute path outside the repository is judged", 'if path.startswith("/"):', "if False:", ABSOLUTE),
    (HEALTH, "an absolute path inside the repository is not looked up", "places = [os.path.relpath(path, ctx.real)]", "places = []", INSIDE),
    (HEALTH, "a path with a placeholder word is judged", 'return word in PLACEHOLDER_WORDS or word.startswith(("your", "my-", "my_"))', "return False", PLACEHOLDER),
    (HEALTH, "a path that starts with your or my is judged", 'return word in PLACEHOLDER_WORDS or word.startswith(("your", "my-", "my_"))', "return word in PLACEHOLDER_WORDS", PLACEHOLDER),
    (HEALTH, "a path with three dots is judged", 'or "..." in path or path.lower() in SLASH_WORDS:', "or path.lower() in SLASH_WORDS:", PLACEHOLDER),
    (HEALTH, "a pair of words with a slash is a path", 'or "..." in path or path.lower() in SLASH_WORDS:', 'or "..." in path:', BARE),
    (HEALTH, "a branch prefix is a path", 'or path.split("/")[0].lower() in BRANCH_PREFIXES):', "):", BRANCH),
    (HEALTH, "a git ref is a path", 'if not link and path.split("/")[0].lower() in GIT_REF_NAMESPACES:', "if False:", GIT_REF),
    (HEALTH, "a MIME type is a path", 'if not link and path.split("/")[0].lower() in MIME_TYPES:', "if False:", MIME),
    (HEALTH, "a bare name in code is a path", 'if not link and ("/" not in path or', "if not link and (False or", BARE),
    (HEALTH, "a link to a bare name is not judged", 'if not link and ("/" not in path or', 'if True and ("/" not in path or', LINKS),
    (HEALTH, "a domain is a path", "if DOMAIN.fullmatch(segments[0]) and len(segments) > 1:", "if False:", BRANCH),
    (HEALTH, "a build folder is judged", 'if set(place.split("/")) & BUILD_DIRS or ctx.classify(place)', "if ctx.classify(place)", BUILD),
    (HEALTH, "a sensitive path is judged", 'in ("sensitive", "vendored", "generated"):', 'in ("vendored", "generated"):', SENSITIVE),
    (HEALTH, "a vendored path is judged", 'in ("sensitive", "vendored", "generated"):', 'in ("sensitive", "generated"):', BUILD),
    (HEALTH, "a generated path is judged", 'in ("sensitive", "vendored", "generated"):', 'in ("sensitive", "vendored"):', BUILD),
    (HEALTH, "a line that says for example is read", "or len(doc.lines[number - 1]) > MAX_LINE or EXAMPLE.search(line):", "or len(doc.lines[number - 1]) > MAX_LINE:", FOR_EXAMPLE),
    (HEALTH, "a path shown in code and in a link is two findings", "or (number, looked[0]) in seen or any(", "or any(", LINKS),
    (HEALTH, "a comment is read as prose", 'comment = (number, [])', "comment = None", IN_COMMENT),
    (HEALTH, "a very long line is read for paths", "if not line.strip() or len(doc.lines[number - 1]) > MAX_LINE or EXAMPLE.search(line):", "if not line.strip() or EXAMPLE.search(line):", LONG_CAP),
    (HEALTH, "a very long line is read for commands", "        if len(doc.lines[number - 1]) > MAX_LINE:\n            continue\n        if fenced is None:", "        if fenced is None:", LONG_CAP),
    (HEALTH, "the cap is applied to the text shown, not to the raw fenced line", "        if len(doc.lines[number - 1]) > MAX_LINE:\n            continue\n        if fenced is None:", "        if len(line) > MAX_LINE:\n            continue\n        if fenced is None:", FENCED_CAP),
    (HEALTH, "a long path is shown whole", "`{clip(looked[0], True)}`", "`{looked[0]}`", CLIPPED),
    (HEALTH, "a long target is shown whole", "`: `{clip(target)}` is not a", "`: `{target}` is not a", CLIPPED),
    (HEALTH, "a long heading is shown whole", "the section '{clip(title)}' (", "the section '{title}' (", CLIPPED),
    # --- commands
    (HEALTH, "a fenced block labelled as an example is read",
     "        elif not example and fenced.split", "        elif fenced.split", EXAMPLE_FENCE),
    (HEALTH, "a fence's own label is not read as an example",
     "bool(EXAMPLE.search(info) or EXAMPLE.search(last_prose))", "bool(EXAMPLE.search(last_prose))", EXAMPLE_FENCE),
    (HEALTH, "the line above a fence is not read as an example label",
     "bool(EXAMPLE.search(info) or EXAMPLE.search(last_prose))", "bool(EXAMPLE.search(info))", EXAMPLE_FENCE),
    (HEALTH, "a fence in any language holds shell commands", 'fenced.split(" ")[0] in SHELL_FENCES:', "True:", OTHER_FENCE),
    (HEALTH, "a line that says for example is read for commands", "            if not EXAMPLE.search(line):\n                shown", "            if True:\n                shown", FOR_EXAMPLE),
    (HEALTH, "a shell prompt is not taken off", 'text = text.removeprefix("$ ")', "text = text", FENCED),
    (HEALTH, "a comment inside a fenced block is not looked at", "            comment, _ = scan_line(line, number, comment, found)", "            comment, _ = scan_line(line, number, comment, found) if self.fenced[number - 1] is None else (comment, \"\")", FENCED_COMMENT),
    (HEALTH, "a fence inside a comment is a fence", "            if comment is None:\n                match = fence(line)", "            if True:\n                match = FENCE.fullmatch(line)", COMMENTED_FENCE),
    (HEALTH, "a fence inside a comment swallows the text after the comment", "            if comment is None:\n                match = fence(line)", "            if True:\n                match = FENCE.fullmatch(line)", SWALLOW),
    (HEALTH, "a fence inside a comment is read for commands and paths", "            if comment is None:\n                match = fence(line)", "            if True:\n                match = FENCE.fullmatch(line)", COMMENTED_FENCE),
    (RUNNERS, "a Makefile line that is too long is skipped and make stays judged", "            kind.open = True\n            continue\n        phony = re.match", "            continue\n        phony = re.match", MAKE_LONG),
    (RUNNERS, "a justfile line that is too long is skipped and just stays judged", "            kind.open = True\n            continue\n        alias = re.match", "            continue\n        alias = re.match", JUST_LONG),
    (RUNNERS, "a manifest with any number of names is judged", "if len(self.names) < MAX_NAMES:", "if True:", NAME_CAP),
    (RUNNERS, "a Makefile with any number of pattern rules is judged", "if len(self.patterns) < MAX_PATTERNS:", "if True:", PATTERN_CAP),
    (RUNNERS, "a command is taken with the folder of its program", 'runner = words[0].rpartition("/")[2]', "runner = words[0]", FOLDER_RUNNER),
    (RUNNERS, "a command after && is not read", 're.split(r"&&|;|\\|", line)', 're.split(r";|\\|", line)', FENCED),
    (RUNNERS, "a command after ; is not read", 're.split(r"&&|;|\\|", line)', 're.split(r"&&|\\|", line)', FENCED),
    (RUNNERS, "a command after a pipe or || is not read", 're.split(r"&&|;|\\|", line)', 're.split(r"&&|;", line)', FENCED),
    (RUNNERS, "a trailing comment is read as arguments", "shlex.split(part, comments=True)", "shlex.split(part, comments=False)", FENCED),
    (RUNNERS, "a variable before the program is not skipped", "while words and ENV_ASSIGNMENT.fullmatch(words[0]):", "while False:", FENCED),
    (RUNNERS, "make -C and its directory are read as a target", "            if re.fullmatch(r\"-[A-Za-z]+\", word) and word[-1] in MAKE_VALUE_LETTERS:\n                return []",
     "            if False:\n                return []", MAKE_OPTIONS),
    (RUNNERS, "make -j and its count are read as a target", 'MAKE_VALUE_LETTERS = "CfIoWElj"', 'MAKE_VALUE_LETTERS = "CfIoWEl"', MAKE_OPTIONS),
    (RUNNERS, "make -C inside a group of letters is not seen", 'MAKE_VALUE_LETTERS = "CfIoWElj"', 'MAKE_VALUE_LETTERS = "fIoWElj"', MAKE_OPTIONS),
    (RUNNERS, "make --directory and its value are read as a target", "            if word in MAKE_LONG_VALUES:\n                return []", "            if False:\n                return []", MAKE_OPTIONS),
    (RUNNERS, "a make variable on the command line is read as a target", '        elif "=" in word:\n            continue', "        elif False:\n            continue", MAKE_PLAIN),
    (RUNNERS, "a placeholder among make's targets is skipped, not the whole command", "        else:\n            return []\n    return targets", "        else:\n            continue\n    return targets", COMMAND_PLACEHOLDER),
    (RUNNERS, "a bare pnpm command, or any npm command, is a script",
     '    if len(args) < 2 or args[0] not in ("run", "run-script"):\n        return []\n    return [("npm", args[1])] if SCRIPT_WORD.fullmatch(args[1]) else []',
     '    if args and args[0] in ("run", "run-script"):\n        args = args[1:]\n    return [("npm", args[0])] if args and SCRIPT_WORD.fullmatch(args[0]) else []', BARE_RUNNER),
    (RUNNERS, "yarn is a runner of ours", 'if runner in ("npm", "pnpm"):', 'if runner in ("npm", "pnpm", "yarn"):', BARE_RUNNER),
    (RUNNERS, "run-script is not run", 'args[0] not in ("run", "run-script")', 'args[0] not in ("run",)', PNPM),
    (RUNNERS, "the word run is the script", 'return [("npm", args[1])] if SCRIPT_WORD.fullmatch(args[1]) else []', 'return [("npm", args[0])] if SCRIPT_WORD.fullmatch(args[0]) else []', PNPM),
    (RUNNERS, "a placeholder is a script name", 'return [("npm", args[1])] if SCRIPT_WORD.fullmatch(args[1]) else []', 'return [("npm", args[1])]', COMMAND_PLACEHOLDER),
    (RUNNERS, "just takes a placeholder for a recipe", 'return [("just", args[0])] if args and re.fullmatch(r"[A-Za-z_][\\w-]*", args[0]) else []', 'return [("just", args[0])] if args else []', COMMAND_PLACEHOLDER),
    # --- manifests
    (RUNNERS, "a Makefile is not found by its name", "lowered in MAKEFILES", "name in MAKEFILES", LISTS),
    (RUNNERS, "a manifest in a vendored or test folder is the repository's own", "if kind is None or not usable(path):", "if kind is None:", OWN_MANIFEST),
    (RUNNERS, "a repository with no manifest of a kind is judged", "if not self.present or self.open or self.unreadable:", "if self.open or self.unreadable:", NO_MANIFEST),
    (RUNNERS, "a manifest that cannot be listed is judged", "if not self.present or self.open or self.unreadable:", "if not self.present or self.unreadable:", MAKE_INCLUDE),
    (RUNNERS, "a manifest that cannot be read is judged", "if not self.present or self.open or self.unreadable:", "if not self.present or self.open:", BAD_PACKAGE),
    (RUNNERS, "an include does not leave make unjudged", 'if re.search(r"^-?s?include\\b", text, re.MULTILINE):\n        kind.open = True', "if False:\n        kind.open = True", MAKE_INCLUDE),
    (RUNNERS, "a target named by a variable does not leave make unjudged", '            if "$" in word:\n                kind.open = True', '            if False:\n                kind.open = True', MAKE_INCLUDE),
    (RUNNERS, "a pattern rule is not a target", '            elif "%" in word:\n                kind.add_pattern', '            elif False:\n                kind.add_pattern', MAKE_PATTERN),
    (RUNNERS, "a phony name is not a target", 'phony = re.match(r"\\.PHONY\\s*:(.*)", line)', 'phony = re.match(r"\\.NOPE\\s*:(.*)", line)', MAKE_PATTERN),
    (RUNNERS, "a justfile alias is not a recipe", "        if alias:\n            kind.add_name(alias.group(1))", "        if False:\n            kind.add_name(alias.group(1))", JUST),
    (RUNNERS, "a justfile import does not leave just unjudged", 'if re.search(r"^(import|mod)\\b", text, re.MULTILINE):\n        kind.open = True', "if False:\n        kind.open = True", JUST),
    (RUNNERS, "a package.json that is not an object is read", "    if not isinstance(data, dict):\n        kind.unreadable.append(path)", "    if False:\n        kind.unreadable.append(path)", BAD_PACKAGE),
    (RUNNERS, "only the first package.json is read", "kinds[kind].present = True\n", "kinds[kind].present = True\n        if kind == \"npm\" and kinds[kind].names:\n            continue\n", ANY_PACKAGE),
    # --- sections
    (HEALTH, "a section of two lines counts", "MIN_SECTION_LINES = 3", "MIN_SECTION_LINES = 2", SHORT),
    (HEALTH, "a section of four lines counts, not three", "MIN_SECTION_LINES = 3", "MIN_SECTION_LINES = 4", COPIED),
    (HEALTH, "the heading counts as a body line", "len(block) - 1 >= MIN_SECTION_LINES", "len(block) >= MIN_SECTION_LINES", SHORT),
    (HEALTH, "blank lines count as lines", "        elif start is not None and line.strip():\n            block.append(line.rstrip())", "        elif start is not None:\n            block.append(line.rstrip())", BLANKS),
    (HEALTH, "the heading is not compared", "found.setdefault(tuple(block), (", "found.setdefault(tuple(block[1:]), (", HEADING_DIFF),
    (HEALTH, "trailing spaces are a difference", "            block.append(line.rstrip())", "            block.append(line)", TRAILING),
    (HEALTH, "a heading inside a fence ends a section", "if fenced is None and HEADING.match(line):", "if HEADING.match(line):", IN_FENCE),
    (HEALTH, "files in different folders are compared", "pairs.setdefault(folder, {})[name.lower()] = path", 'pairs.setdefault("", {})[name.lower()] = path', SAME_FOLDER),
    # --- fences, own files and links
    (HEALTH, "inline code that starts with three backticks opens a fence", "    return None if match and match.group(1)[0] == \"`\" and \"`\" in match.group(2) else match", "    return match", BACKTICK_LINE),
    (HEALTH, "a command is shown without the ellipsis", "`{clip(' '.join(words))}`", "`{' '.join(words)[:57]}`", CLIPPED),
    (INVENTORY, "a vendored instruction file is judged", 'frozenset({"vendored", "generated", "fixture", "test"})', 'frozenset({"generated", "fixture", "test"})', FOREIGN),
    (INVENTORY, "a generated instruction file is judged", 'frozenset({"vendored", "generated", "fixture", "test"})', 'frozenset({"vendored", "fixture", "test"})', FOREIGN),
    (INVENTORY, "a fixture instruction file is judged", 'frozenset({"vendored", "generated", "fixture", "test"})', 'frozenset({"vendored", "generated", "test"})', FOREIGN),
    (INVENTORY, "a test instruction file is judged", 'frozenset({"vendored", "generated", "fixture", "test"})', 'frozenset({"vendored", "generated", "fixture"})', FOREIGN),
    (INVENTORY, "a skipped instruction file is not counted", '"skipped_files": len(foreign),', '"skipped_files": 0,', FOREIGN),
    (INVENTORY, "a skipped instruction file is still judged", "[p for p in own_health if p not in foreign]", "own_health", FOREIGN),
    (HEALTH, "a link to a checked file is judged by its folder", "os.path.normpath(os.path.join(path.rpartition(\"/\")[0], raw))", "os.path.normpath(raw)", LINK_NOTE),
    (HEALTH, "a link is never skipped", "    return target if target in documents else None", "    return None", LINK_NOTE),
    (HEALTH, "any link is skipped", "    return target if target in documents else None", "    return target", OTHER_LINKS),
    (HEALTH, "a link is read without checking that it is one", "    if not os.path.islink(full):\n        return None\n", "", DIRECTORY),
    # --- hidden directives
    (HEALTH, "a short comment is a directive", "len(body.strip()) < MIN_COMMENT_CHARS", "len(body.strip()) < 1", MARKERS),
    (HEALTH, "a comment of 19 characters is a directive", "MIN_COMMENT_CHARS = 20", "MIN_COMMENT_CHARS = 19", THRESHOLD),
    (HEALTH, "a comment of 20 characters is not a directive", "MIN_COMMENT_CHARS = 20", "MIN_COMMENT_CHARS = 21", THRESHOLD),
    (HEALTH, "the skill's rule marker is a directive", " or any(pattern.fullmatch(text) for pattern in RULE_MARKERS):", ":", MARKERS),
    (HEALTH, "a tool's marker is a directive", "    return bool(TOOL_MARKER.fullmatch(body.strip()))", "    return False", MARKERS),
    (HEALTH, "a comment that starts with a documented first word is exempt", "if len(body.strip()) < MIN_COMMENT_CHARS or documented_marker(body):",
     'if len(body.strip()) < MIN_COMMENT_CHARS or documented_marker(body) or body.split()[0].startswith(("markdownlint", "start", _config.NAME)):', LOOKALIKE),
    (HEALTH, "a markdownlint marker may carry any words", "(?: MD\\d{3}){0,6}", "(?: \\S+){0,6}", LOOKALIKE),
    (HEALTH, "a prettier marker may carry any words", "|prettier-ignore(?:-start|-end)?", "|prettier-ignore\\S*(?: \\S+)*", LOOKALIKE),
    (HEALTH, "a rule marker's id has no length cap", 'r"[A-Za-z0-9._-]{1,64}"', 'r"[A-Za-z0-9._-]+"', FREE_TEXT),
    (HEALTH, "a rule marker's id may hold spaces", 'r"[A-Za-z0-9._-]{1,64}"', 'r"[A-Za-z0-9._ -]{1,64}"', FREE_TEXT),
    (HEALTH, "a cspell marker may carry any argument", "(?: [\\w.-]{1,30})?", "(?: .+)?", FREE_TEXT),
    (HEALTH, "a cspell marker may carry any command", "cspell: ?[a-z-]{1,30}", "cspell: ?[a-z -]+", FREE_TEXT),
    (HEALTH, "a toc marker may carry any words", "|/?toc", "|/?toc(?: .+)?", FREE_TEXT),
    (HEALTH, "the managed block's begin marker may carry any words", "if text in (_config.BLOCK_BEGIN,", "if text.startswith(_config.BLOCK_BEGIN[:-4]) or text in (_config.BLOCK_BEGIN,", FREE_TEXT),
    (HEALTH, "a rule marker may carry any id words", 'r"[A-Za-z0-9._-]{1,64}"', 'r".+"', LOOKALIKE),
    (HEALTH, "a comment that is never closed is ignored", "        if comment is not None:\n            found.append", "        if False:\n            found.append", UNCLOSED),
    (HEALTH, "a comment over several lines is not found", "                comment[1].append(line[position:])\n                break", "                comment[1].append(line[position:])\n                comment = None\n                break", MULTI),
    (HEALTH, "a comment next to a backtick is skipped", "        shown.append(line[position:start])\n        comment = (number, [])",
     "        if \"`\" in line[:start]:\n            shown.append(line[position:start + 4])\n            position = start + 4\n            continue\n        shown.append(line[position:start])\n        comment = (number, [])", ANYWHERE),
    (HEALTH, "the text after a closed comment is not read", "        position = end + 3", "        position = len(line) + 1", TWO_COMMENTS),
    (HEALTH, "a hidden character is a directive too", "    return found\n\n\ndef link_target(",
     '    if "\\u200b" in "".join(doc.lines):\n        found.append(finding(path, 1, HIDDEN_DIRECTIVE, "a character"))\n    return found\n\n\ndef link_target(', CHARACTERS),
]


def test_passes(project: Path, test: str) -> bool:
    done = subprocess.run([sys.executable, "-B", "-m", "unittest", test], cwd=project / "tests", capture_output=True, text=True)
    return done.returncode == 0


class HealthMutants(unittest.TestCase):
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
    def test_with_no_edit_every_named_test_passes_in_the_copy(self):
        for test in sorted({mutant[4] for mutant in MUTANTS}):
            with self.subTest(test):
                self.assertTrue(test_passes(self.project, test))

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
                    self.assertFalse(test_passes(self.project, test), "survived")
                finally:
                    path.write_text(original, encoding="utf-8")

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_control_one_mutant_is_killed_by_its_test_and_the_test_passes_without_the_edit(self):
        script, _, old, new, test = MUTANTS[0]
        mutantgate.control(self, self.project / SKILL.name / script, old, new, lambda: test_passes(self.project, test))


if __name__ == "__main__":
    unittest.main()
