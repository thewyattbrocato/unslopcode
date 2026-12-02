"""Weaken the apply command on purpose, one place at a time, and show a named test notices.

Each mutant is a one-place edit of one script in a throwaway copy of the whole project. Only the named test runs against the
copy, and a mutant is killed when that test fails. A control run of every named test on the unedited copy must pass first, so a
kill is never the harness breaking. Every named test runs without ruff, eslint or ast-grep installed (the real-ruff tests are
not used here), so the kills hold with and without the tools on PATH.

Survivors are not hidden. Some edits change nothing anyone can observe, because the command checks the same thing twice on
purpose (a layered check): removing one layer leaves the other, so no test can fail. They are not listed as mutants; they are
named in the note at the foot of MUTANTS, with the reason.
"""
# Assisted-by: Claude Code (agent worker), approved by the project owner
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from helpers import ROOT, SKILL
import mutantgate

REFUSALS = "test_fixapply_refusals.Refusals"
FLOW = "test_fixapply_flow"
UNDO = f"{FLOW}.Undo"
HAPPY = f"{FLOW}.HappyPath"
FAILS = "test_fixapply_failures"
STOPPED = f"{FAILS}.Stopped"
MORE = f"{FAILS}.MoreWaysToStop"
PROVED = f"{FAILS}.RestoreIsProved"
HOSTILE = "test_fixapply_hostile"
MALICIOUS = f"{HOSTILE}.MaliciousPlans"
ENVIRONMENT = f"{HOSTILE}.HostileEnvironment"
FILES = f"{HOSTILE}.Files"
SITE = "test_fixapply_site"
LEDGER_NOTE = f"{SITE}.LedgerNote"
LOCK = f"{SITE}.Lock"
PLACES = "test_fixapply_places"
CHANGED_GIT = f"{PLACES}.ChangedGit"
INTERRUPTS = f"{PLACES}.Interrupts"
NOTE = "test_ledger_note.Note"
SAFETY = "test_fixapply_safety"
GAPS = "test_fixapply_gaps"
UNDO_LEDGER = "test_fixapply_undo_ledger"
ROBUST = "test_fixapply_robust"

APPLY = "scripts/fixapply.py"
UNIT = "scripts/_applyunit.py"
REPO = "scripts/_applyrepo.py"
GIT = "scripts/_applygit.py"
CHECK = "scripts/_applycheck.py"
PLAN = "scripts/_applyplan.py"
EXEC = "scripts/_applyexec.py"
STATE = "scripts/_applystate.py"
RESTORE = "scripts/_applyrestore.py"
INTENT = "scripts/_applyintent.py"
LEDGER = "scripts/ledger.py"
FIXSITES = "scripts/_fixsites.py"

BASELINE_RED = f"{REFUSALS}.test_a_baseline_that_is_already_red_refuses_and_nothing_is_attributed_to_the_fix"
FLAGS = f"{REFUSALS}.test_without_both_confirmation_flags_it_prints_the_exact_test_command_and_changes_nothing"
DIRTY = f"{REFUSALS}.test_a_dirty_tracked_file_staged_or_not_and_an_untracked_file_are_refused_and_nothing_is_stashed_or_cleaned"
HALF = f"{REFUSALS}.test_a_detached_head_and_a_half_finished_merge_rebase_cherry_pick_or_revert_are_refused"
STALE = f"{REFUSALS}.test_a_plan_whose_commit_or_tree_is_not_the_repositorys_now_is_stale"
COMMAND = f"{REFUSALS}.test_a_test_command_that_is_not_the_one_the_plan_recorded_is_refused_and_never_run"
IDENTITY = f"{REFUSALS}.test_a_missing_committer_identity_is_refused_before_anything_is_written"
HAZARDS = f"{REFUSALS}.test_a_repository_config_that_names_a_filter_or_a_merge_driver_is_refused_and_the_program_never_runs"
TOOL = f"{REFUSALS}.test_a_tool_that_is_not_the_one_the_plan_used_is_refused"
NONE = f"{REFUSALS}.test_a_plan_with_no_batchable_site_is_refused"
RED = f"{STOPPED}.test_a_red_run_after_the_fix_reverts_the_batch_and_stops"
OUTSIDE = f"{STOPPED}.test_a_tool_that_changes_a_line_outside_the_reported_sites_fails_the_changed_lines_check"
CREATES = f"{STOPPED}.test_a_tool_that_creates_a_file_is_caught_and_the_new_file_is_reported_not_deleted"
CAP = f"{STOPPED}.test_the_size_cap_is_enforced_again_on_the_real_diff"
MOVED = f"{STOPPED}.test_head_moving_during_the_run_stops_it_and_nothing_of_the_new_head_is_touched"
TEST_HANG = f"{STOPPED}.test_a_test_command_that_hangs_is_killed_at_the_timeout_and_the_batch_is_reverted"
TOOL_HANG = f"{STOPPED}.test_a_tool_that_hangs_is_killed_and_the_batch_is_reverted"
FIXED_ARGV = f"{HAPPY}.test_the_fix_is_asked_for_on_the_batch_files_only_with_no_unsafe_fixes_and_never_on_the_whole_repository"
SUMMARY = f"{HAPPY}.test_the_summary_leads_with_the_commit_count_then_the_one_undo_command_then_the_sites_the_hint_alone_vouches_for"
PUSH = f"{HAPPY}.test_nothing_is_pushed_and_no_hook_runs"
ODD = f"{FILES}.test_file_names_built_to_look_like_options_pathspecs_or_shell_words_are_taken_literally"
FILE_KINDS = f"{MALICIOUS}.test_a_file_the_tool_does_not_fix_or_a_sensitive_file_is_refused"
TRAVERSAL = f"{MALICIOUS}.test_a_path_that_leaves_the_repository_or_is_not_a_plain_path_is_refused"
COMMAND_FROM_PLAN = f"{MALICIOUS}.test_a_plan_cannot_name_its_own_command_or_options_or_raise_a_cap"
BLOB = f"{MALICIOUS}.test_a_plan_that_claims_a_blob_the_file_does_not_have_is_refused_before_the_tool_runs"
SITES = f"{MALICIOUS}.test_a_plan_that_adds_a_site_the_tool_does_not_report_is_refused_before_the_tool_fixes_anything"
ORDER = f"{MALICIOUS}.test_a_plan_whose_batches_are_not_riskiest_first_is_refused"
SUBMODULE = f"{MALICIOUS}.test_a_submodule_or_a_file_inside_one_is_refused"
LFS = f"{MALICIOUS}.test_an_lfs_file_is_refused_by_its_attribute_and_by_its_pointer"
HOOKS = f"{ENVIRONMENT}.test_hooks_never_run_not_even_with_core_hooks_path_set_and_a_hook_that_rewrites_files"
GIT_VARIABLES = f"{ENVIRONMENT}.test_git_variables_in_the_callers_environment_cannot_point_it_at_another_repository"
FILE_MODE = f"{ENVIRONMENT}.test_a_repository_with_file_mode_checking_turned_off_still_sees_a_mode_change"
UNDO_EXACT = f"{UNDO}.test_undo_reverts_every_commit_newest_first_and_restores_the_exact_tree_without_rewriting_history"
UNDO_OTHER_LINE = f"{UNDO}.test_undo_refuses_when_head_is_on_another_line_of_history_and_changes_nothing"
UNDO_SAME_FILE = f"{UNDO}.test_undo_refuses_when_head_moved_to_a_commit_that_touches_the_same_files_and_changes_nothing"
UNDO_STAGED = f"{UNDO}.test_undo_refuses_staged_changes_a_detached_head_an_unknown_hash_and_a_bad_hash"
POST_COMMIT = f"{CHANGED_GIT}.test_a_commit_that_holds_more_than_the_batch_is_reported_and_left_exactly_as_git_made_it"
UNDO_FAILS = f"{CHANGED_GIT}.test_an_undo_whose_revert_fails_stops_names_the_state_and_leaves_history_alone"
ONE_SITE = f"{SITE}.OneAtATime.test_naming_only_some_of_a_files_safe_sites_is_refused_because_the_tool_fixes_the_whole_file"
NOTE_ADDED = f"{LEDGER_NOTE}.test_a_dated_note_is_added_to_the_rules_history_and_no_decision_or_count_moves"
NO_LEDGER = f"{LEDGER_NOTE}.test_no_ledger_leaves_the_ledger_file_byte_for_byte_alone"
NO_NOTE = f"{LEDGER_NOTE}.test_nothing_committed_means_no_note"
REWRITE = f"{MORE}.test_a_tool_that_rewrites_a_site_instead_of_fixing_it_fails_the_rule_check_again"
ESCAPES = f"{MORE}.test_what_a_tool_prints_goes_only_to_the_report_with_control_characters_spelled_out"
TOOL_ENV = f"{MORE}.test_the_tool_runs_with_a_short_environment_and_never_sees_the_callers_secrets"
TEST_ENV = f"{MORE}.test_the_test_command_runs_with_the_callers_environment_less_the_variables_that_point_git_at_a_repository"
BYTES = f"{PROVED}.test_a_restoration_that_changes_bytes_git_cannot_see_is_reported_and_not_called_verified"
CONC = f"{SAFETY}.ConcurrentEdit"
CONC_EDIT = f"{CONC}.test_an_edit_saved_to_a_batch_file_while_the_tests_run_is_kept_not_overwritten_and_the_unedited_file_is_restored"
CONC_INDEX = f"{CONC}.test_an_index_entry_someone_else_staged_while_the_tests_run_is_not_discarded_even_if_the_file_still_holds_the_fix"
SIGNALS = f"{SAFETY}.Signals"
SIG_EACH = f"{SIGNALS}.test_each_terminating_signal_restores_the_batch_and_kills_the_whole_test_group"
SIG_IGNORED = f"{SIGNALS}.test_a_signal_the_run_was_started_ignoring_stays_ignored"
SIG_KILL = f"{SIGNALS}.test_a_kill_that_cannot_be_caught_is_recognised_by_the_next_run_which_says_what_was_left_and_the_command_that_puts_it_back"
SIG_KILL_EDIT = f"{SIGNALS}.test_a_killed_run_whose_files_were_since_edited_by_the_user_is_not_called_clean_by_the_next_run"
KILL_EARLY = f"{SAFETY}.KilledBeforeAnyChange.test_a_run_killed_while_the_tool_had_changed_nothing_leaves_nothing_for_the_next_run_to_worry_about"
INTERRUPTED = f"{SAFETY}.InterruptedCommit"
IC_FIND = f"{INTERRUPTED}.test_a_kill_between_the_commit_and_the_state_write_leaves_a_commit_that_undo_finds_and_reverts"
IC_HELD = f"{INTERRUPTED}.test_a_stop_signal_during_the_commit_is_held_until_the_commit_is_recorded_and_then_stops_the_run"
IC_SUBJECT = f"{INTERRUPTED}.test_a_commit_that_is_not_the_one_the_killed_run_was_making_is_not_adopted_by_undo"
IC_FILES = f"{INTERRUPTED}.test_a_commit_with_more_files_than_the_killed_run_was_making_is_not_adopted_by_undo"
IC_HEAD = f"{INTERRUPTED}.test_a_checkout_that_moves_head_while_a_batch_is_put_back_is_reported_and_not_called_verified"
ONE_AT_A_TIME = f"{SITE}.OneAtATime"
LEDGER_FLOW = f"{ONE_AT_A_TIME}.test_the_ledger_note_is_committed_by_the_call_itself_so_the_next_call_and_the_undo_need_nothing_from_the_user"
TWO_FILES = f"{ONE_AT_A_TIME}.test_sites_in_two_files_in_one_call_are_refused_with_a_message_that_says_one_file_per_call"
STARRED = f"{ONE_AT_A_TIME}.test_a_one_at_a_time_fix_is_not_reported_as_covered_by_the_tests"
UNTRACKED_LEDGER = f"{SITE}.LedgerEdges.test_a_ledger_git_does_not_track_gets_the_note_and_no_commit"
REWRITTEN_LEDGER = f"{SITE}.LedgerRewrite.test_a_ledger_the_note_would_rewrite_beyond_adding_lines_gets_no_note_and_is_put_back_exactly"
UNDO_COMMAND = f"{GAPS}.UndoCommand.test_the_printed_undo_command_runs_verbatim_from_another_folder_in_a_repository_whose_path_has_a_space_and_a_quote"
BY_HAND = f"{GAPS}.UndoCommand.test_a_refused_undo_says_how_to_revert_by_hand_with_the_commits_newest_first"
UNDO_REFUSALS = f"{GAPS}.UndoRefusals"
UNDO_DIRTY = f"{UNDO_REFUSALS}.test_an_uncommitted_edit_in_a_file_the_plan_changed_stops_the_undo_and_says_so"
UNDO_MERGE = f"{UNDO_REFUSALS}.test_a_merge_after_the_last_commit_stops_the_undo"
UNDO_NO_COMMIT = f"{UNDO_REFUSALS}.test_a_git_revert_that_says_it_worked_and_made_no_commit_is_not_believed"
UNDO_HASH = f"{UNDO_REFUSALS}.test_a_short_or_ambiguous_plan_hash_is_refused_and_nothing_changes"
STATE_TREE = f"{UNDO_REFUSALS}.test_a_state_whose_recorded_tree_is_not_the_commits_tree_is_not_used"
ODD_PLANS = f"{GAPS}.OddPlansAndTrees"
SKIP_WORKTREE = f"{ODD_PLANS}.test_a_file_hidden_from_git_status_with_skip_worktree_counts_as_a_change"
PLAN_CAP = f"{ODD_PLANS}.test_a_batch_with_more_sites_than_the_plans_own_cap_is_refused_before_anything_runs"
PLAN_FILES = f"{ODD_PLANS}.test_a_batch_that_lists_a_file_none_of_its_sites_are_in_is_refused_before_anything_runs"
ABBREVIATION = f"{ODD_PLANS}.test_an_abbreviated_confirmation_flag_is_not_a_confirmation"
PRIVATE = f"{GAPS}.PrivateAndBounded.test_the_state_folder_and_every_file_in_it_are_private_to_the_user"
NO_INPUT = f"{GAPS}.PrivateAndBounded.test_neither_the_test_command_nor_the_tool_can_read_the_callers_input"
PERMISSIONS = f"{GAPS}.Permissions.test_a_batch_that_is_put_back_keeps_the_permission_bits_git_does_not_track"
CONSENT = "test_fixapply_ledger_consent.Consent"
CONFIRM_NAMES_NOTE = f"{CONSENT}.test_the_confirmation_names_the_ledger_note_and_the_extra_commit_before_anything_is_written"
CONFIRM_NO_LEDGER = f"{CONSENT}.test_with_no_ledger_the_confirmation_says_the_ledger_is_left_alone_and_nothing_is_written_or_committed"
UNDO_NO_NOTE = f"{CONSENT}.test_undo_without_the_flag_writes_no_ledger_note_leaves_the_ledger_as_the_apply_made_it_and_the_tree_clean"
UNDO_NOTE = f"{CONSENT}.test_undo_with_the_flag_commits_the_note_as_its_own_commit_and_the_tree_is_clean"
UNDO_LEDGER_EDIT = f"{UNDO_LEDGER}.UndoAfterLedgerWork.test_a_later_commit_that_edits_the_ledger_does_not_stop_the_undo_and_the_ledger_keeps_its_edit"
UNDO_NOT_NOTE = f"{UNDO_LEDGER}.UndoAfterLedgerWork.test_undo_reverts_exactly_the_code_commits_and_never_the_note_commit"
UNDO_CONFLICT = f"{UNDO_LEDGER}.ConflictingRevert.test_a_revert_that_conflicts_is_aborted_cleanly_and_the_batch_and_the_file_are_named"
IC_RECORDED = f"{INTERRUPTED}.test_a_commit_that_fails_its_check_afterwards_is_still_listed_and_the_printed_undo_reverts_it"
TWO_RULES = f"{PLACES}.EslintTwoRules.test_a_check_with_two_rules_where_only_one_is_a_safe_fix_applies_that_rules_sites_and_leaves_the_other_alone"
NAMED_TWICE = f"{ONE_AT_A_TIME}.test_a_site_named_twice_counts_once_in_the_commit_the_state_and_the_summary"
SPLIT = f"{GAPS}.SplitTestCommand.test_a_recorded_command_is_split_at_and_and_anything_a_shell_would_read_differently_is_refused"
DELTA = "test_fixapply_delta"
EDIT = f"{DELTA}.EditWhileTheToolRuns"
EDIT_FIX = f"{EDIT}.test_an_edit_saved_while_the_tool_fixes_is_kept_and_named_and_the_file_nobody_touched_is_put_back"
EDIT_REPORT = f"{EDIT}.test_an_edit_saved_while_the_tool_reports_the_sites_before_it_fixes_is_kept_too"
EDIT_UNSHOWN = f"{EDIT}.test_a_change_git_does_not_show_as_lines_is_left_and_named_because_it_cannot_be_told_from_the_users"
LANDS = f"{DELTA}.ACommitThatLandsWhileGitReportsFailure"
LANDS_FAILS = f"{LANDS}.test_a_commit_that_is_made_while_git_exits_with_failure_is_recorded_so_undo_finds_it"
LANDS_STALLS = f"{LANDS}.test_a_commit_that_is_made_while_git_runs_out_of_time_is_recorded_so_undo_finds_it"
LANDS_FOREIGN = f"{LANDS}.test_a_head_that_moved_to_somebody_elses_commit_keeps_the_marker_so_no_later_run_guesses"
UNDO_CHECKED = f"{DELTA}.UndoIsChecked"
R6 = f"{UNDO_CHECKED}.test_an_undo_whose_files_do_not_hold_their_earlier_contents_afterwards_says_so_and_exits_with_five"
R8 = f"{UNDO_CHECKED}.test_an_undone_plan_is_used_up_and_applying_it_again_changes_nothing"
UNTRACKED_NOTE = f"{DELTA}.AClosedStandardOutput.test_the_confirmation_does_not_promise_a_ledger_commit_for_a_ledger_git_does_not_track"
CRAFTED = f"{DELTA}.ACraftedMarker.test_a_marker_with_a_huge_process_group_or_fields_of_the_wrong_type_is_refused_cleanly_by_apply_and_undo"
ESCAPES_IN_MARKER = f"{DELTA}.ACraftedMarker.test_a_label_with_escape_sequences_reaches_the_terminal_spelled_out_not_as_it_is"
BESIDE = f"{DELTA}.ALineAddedBesideASite"
BESIDE_KEPT = f"{BESIDE}.test_a_line_saved_beside_a_site_line_survives_a_later_failing_step_and_the_run_exits_with_five"
PURE = f"{DELTA}.APureInsertionAroundASite"
PURE_PAIR = f"{PURE}.test_two_adjacent_site_edits_that_each_add_a_line_and_are_made_by_the_tool_itself_still_pass_and_are_committed"
SIGNALLED = f"{DELTA}.AStopSignalWhileTheVerdictOnTheFilesIsBeingMade.test_the_users_line_survives_a_stop_signal_that_arrives_while_the_diff_against_head_is_read"
BESIDE_STOPS = f"{BESIDE}.test_a_line_saved_beside_a_site_line_stops_a_run_in_which_every_other_step_passes_and_is_not_committed"
MIXED = f"{DELTA}.AHunkThatMixesDeletedAndCutLines"
MIXED_OK = f"{MIXED}.test_a_whole_line_deleted_next_to_a_line_cut_short_is_the_tools_own_in_either_order_and_among_three"
MIXED_USER = f"{MIXED}.test_a_line_somebody_saved_beside_such_a_hunk_is_never_the_tools_own"
MULTI_ROW = f"{MIXED}.test_the_lines_a_multi_row_edit_adds_count_only_for_a_hunk_that_covers_the_whole_edit"
SAID = f"{DELTA}.TheLimitIsSaidBeforeAnythingRuns"
SAID_RUN = f"{SAID}.test_the_apply_command_says_the_check_is_best_effort_before_the_baseline_and_before_the_tool_runs"
SAID_REFUSED = f"{SAID}.test_the_refusal_to_run_without_consent_also_shows_it"
MIXED_ADDED = f"{MIXED}.test_a_line_an_edit_adds_is_still_explained_and_one_more_is_not"
IN_A_COPY = f"{DELTA}.UndoLedgerNoteInACopy.test_an_undo_with_a_ledger_note_in_a_copy_writes_into_the_copy_and_never_into_the_original"

# (script, what the weakening is, text in it, its replacement, the test that must notice)
MUTANTS = [
    # confirmation, repository state, the plan's age
    (APPLY, "the confirmation flags are not required", "    if not (args.yes_apply and args.run_tests):", "    if False:", FLAGS),
    (APPLY, "--run-tests alone is not asked for", "    if not (args.yes_apply and args.run_tests):", "    if not args.yes_apply:", FLAGS),
    (REPO, "the stale-plan check is skipped", "        if head != base_head or tree != base_tree:", "        if False:", STALE),
    (REPO, "the stale-plan check ignores the tree", "        if head != base_head or tree != base_tree:", "        if head != base_head:", STALE),
    (REPO, "a dirty or untracked tree is accepted", "    if shown or hidden:", "    if False:", DIRTY),
    (GIT, "untracked files are not looked for", '"--untracked-files=all", "--ignore-submodules=none", "--no-renames")', '"--untracked-files=no", "--ignore-submodules=none", "--no-renames")', DIRTY),
    (REPO, "a detached HEAD is accepted", "    if branch is None:", "    if False:", HALF),
    (REPO, "a half-done operation is accepted", "    if pending:", "    if False:", HALF),
    (APPLY, "the baseline test run is not judged", '        if baseline.status != "pass" or left or repo.git.head()[0] != prep.head:', "        if False:", BASELINE_RED),
    (APPLY, "the test command is not compared with the plan's", '    if derived["command"] != plan.command or (derived["root"] or ".") != plan.command_root:', "    if False:", COMMAND),
    (REPO, "a missing identity is accepted", "    if missing:", "    if False:", IDENTITY),
    (REPO, "a filter in the repository's config is accepted", "    if found:\n        raise Refusal(f\"the repository's git config defines", "    if False:\n        raise Refusal(f\"the repository's git config defines", HAZARDS),
    (REPO, "a merge driver is not a hazard", '        elif key.lower().startswith("merge.") and key.lower().endswith(MERGE_KEY_SUFFIXES):', "        elif False:", HAZARDS),
    (APPLY, "a tool at another path or version is accepted", "    if os.path.realpath(exe) != os.path.realpath(plan.tool_path) or version != plan.tool_version:", "    if False:", TOOL),
    (APPLY, "a plan with nothing to apply is accepted", "        if not units:", "        if False:", NONE),
    (APPLY, "a second run is not kept out", "    plan, repo = prep.plan, prep.repo\n    repo.store.acquire()", "    plan, repo = prep.plan, prep.repo", LOCK),
    # the plan is untrusted
    (APPLY, "a submodule is accepted", '        if any(path.startswith(link + "/") for link in links) or mode == "160000":', "        if False:", SUBMODULE),
    (APPLY, "a filter attribute is accepted", '        if attributes.get(path, "unspecified") not in ("unspecified", "unset"):', "        if False:", LFS),
    (APPLY, "an LFS pointer is accepted", "        if held.data.startswith(_applygit.LFS_POINTER):", "        if False:", LFS),
    (PLAN, "a path may climb out of the plan's folder", '    if value.startswith("/") or value.endswith("/") or any(part in ("", ".", "..") for part in value.split("/")):', "    if False:", TRAVERSAL),
    (PLAN, "a cap past its limit is accepted", 'max_lines = whole(caps.get("max_lines"), "plan.caps.max_lines", 1, fixplan.LIMIT_MAX_LINES)', 'max_lines = whole(caps.get("max_lines"), "plan.caps.max_lines", 1, 10 ** 12)', COMMAND_FROM_PLAN),
    (PLAN, "a rule code that is an option is accepted", "    if not 1 <= len(refs) <= MAX_REFS or not all(REF.match(r) for r in refs):", "    if False:", COMMAND_FROM_PLAN),
    (PLAN, "batches out of order are accepted", "    if peaks != sorted(peaks, reverse=True):", "    if False:", ORDER),
    (APPLY, "a file the tool does not fix is accepted", "        if not name.lower().endswith(wanted):", "        if False:", FILE_KINDS),
    (APPLY, "git's and the ledger's folders and sensitive files are accepted", '        if any(part in FORBIDDEN_PARTS for part in path.split("/")) or inventory.classify_path(path) == "sensitive":', "        if False:", FILE_KINDS),
    (APPLY, "a file that is not the recorded blob is accepted", "            if blob != unit.blobs[name] or git.blob_at(\"HEAD\", path) != blob or git.worktree_blob(path) != blob:", "            if False:", BLOB),
    (APPLY, "sites the tool no longer reports are accepted", "        difference = _applyunit.sites_difference(unit, found)\n        if difference:", "        difference = ''\n        if difference:", SITES),
    (APPLY, "a site named without the rest of its file is accepted", "        if missing:\n            raise Refusal(f\"{fixplan.show(name)}: the tool's fix changes every safe site", "        if False:\n            raise Refusal(f\"{fixplan.show(name)}: the tool's fix changes every safe site", ONE_SITE),
    # what the tool is asked to do
    (UNIT, "the unsafe fixes are applied", '"--fix", "--no-unsafe-fixes",', '"--fix", "--unsafe-fixes",', FIXED_ARGV),
    (UNIT, "the tool is asked to fix the whole repository", '"--no-cache", "--", *files]', '"--no-cache", "--", "."]', FIXED_ARGV),
    (UNIT, "the repository's settings are read by the tool", '[exe, "check", "--isolated", "--select"', '[exe, "check", "--select"', FIXED_ARGV),
    (UNIT, "the tool is not told where the files start", '"--no-cache", "--", *files]', '"--no-cache", *files]', ODD),
    (GIT, "a path may be read as an option by git", '        args = ["ls-files", "-s", "-z"] + (["--", *paths] if paths is not None else [])', '        args = ["ls-files", "-s", "-z"] + ([*paths] if paths is not None else [])', ODD),
    (UNIT, "a path may be read as an option by git add", '    git.must("add", "--", *files, write=True)', '    git.must("add", *files, write=True)', ODD),
    (GIT, "a path may be read as a pathspec", '        return ["git", "--no-pager", "--literal-pathspecs", *self.config, "-C", self.top, *args]', '        return ["git", "--no-pager", *self.config, "-C", self.top, *args]', ODD),
    # the checks on the change
    (CHECK, "a hunk outside the sites is accepted", "        if not all(line in allowed for line in range(first, first + count)):", "        if False:", OUTSIDE),
    (CHECK, "git status is not read, so an untracked file is not seen", "    for state, name in git.status():", "    for state, name in []:", CREATES),
    (CHECK, "the size cap is not checked again", "    if total > cap_lines:", "    if False:", CAP),
    (UNIT, "the changed-lines check does not run before the tests", "        verified_tree(run, step, head, files, spans, plan.max_lines, before, None)\n", "", OUTSIDE),
    (UNIT, "a site the tool left is accepted", '        if any(d["safe"] for d in after) or any(after_counts.get(n, 0) > before_counts.get(n, 0) - safe_counts.get(n, 0) for n in unit.files):', "        if False:", REWRITE),
    # tests, commit, restore
    (UNIT, "a red run after the fix is accepted", '        if result.status != "pass":\n            raise UnitFailure(step, f"the test command is not green after the fix ({result.status})")', "        if False:\n            raise UnitFailure(step, f'{result.status}')", RED),
    (UNIT, "the tests after the fix are not run", '        result = run_tests(run, f"{unit.label} tests after")', "        result = TestResult('pass', 0, 0.0)", RED),
    (RESTORE, "the restore does not look for a moved HEAD", "    if now != head:\n        left = tuple", "    if False:\n        left = tuple", MOVED),
    (RESTORE, "the restore is not verified byte for byte", "        if held != before[path]:", "        if False:", BYTES),
    (UNIT, "a commit that holds more than the batch is accepted", "    if made != set(files) or len(changes) != len(files):", "    if False:", POST_COMMIT),
    (RESTORE, "the restore runs git clean", '        done = git.run("checkout", "HEAD", "--", *restorable, write=True)', '        done = git.run("checkout", "HEAD", "--", *restorable, write=True)\n        git.run("clean", "-fdx", write=True)', CREATES),
    (UNIT, "the batch is pushed", '        new, tree = git.head()\n        # The commit is written down', '        __import__("subprocess").run(["git", "-C", run.repo.top, "push", "origin", "HEAD"], capture_output=True)\n        new, tree = git.head()\n        # The commit is written down', PUSH),
    (GIT, "git hooks run", 'settings = [s for s in _safegit.OVERRIDES if not s.startswith("core.excludesFile=")]', 'settings = [s for s in _safegit.OVERRIDES if not s.startswith(("core.excludesFile=", "core.hooksPath="))]', HOOKS),
    (UNIT, "an interrupt is not handled", "    except KeyboardInterrupt:\n        return interrupted_unit(", "    except ZeroDivisionError:\n        return interrupted_unit(", INTERRUPTS),
    # bounds, environments, git's own settings
    (UNIT, "the tool has no timeout", "        done = _applyexec.run(argv, run.root, _applyexec.tool_env(), run.tool_timeout, started=lambda pid: remember_group(run, pid))", "        done = _applyexec.run(argv, run.root, _applyexec.tool_env(), 10 ** 6, started=lambda pid: remember_group(run, pid))", TOOL_HANG),
    (UNIT, "the test command has no timeout", "_applyexec.test_env(run.original_env), max(left, 1.0),", "_applyexec.test_env(run.original_env), 10 ** 6,", TEST_HANG),
    (EXEC, "the process group is not killed", "    kill_group(process.pid)\n    process.wait()\n    reader.join(timeout=5)", "    process.wait()\n    reader.join(timeout=5)", TEST_HANG),
    (EXEC, "the tool gets the whole environment", "    found = {name: os.environ[name] for name in TOOL_ENV_KEYS if name in os.environ}", "    found = dict(os.environ)", TOOL_ENV),
    (EXEC, "the test command gets git's location variables", '    found = {name: value for name, value in original.items() if name not in GIT_LOCATION_VARIABLES}', "    found = dict(original)", TEST_ENV),
    (APPLY, "git variables stay in this process's environment", '        if name.startswith("GIT_") and name != "GIT_CONFIG_GLOBAL":\n            del os.environ[name]', "        pass", GIT_VARIABLES),
    (GIT, "file mode changes are not forced visible", '    "commit.gpgsign=false", "tag.gpgsign=false", "core.fileMode=true",', '    "commit.gpgsign=false", "tag.gpgsign=false",', FILE_MODE),
    (STATE, "a tool's control characters reach the report as they are", '    return "\\n".join(fixplan.show(line) for line in lines)', '    return "\\n".join(lines)', ESCAPES),
    # the summary, undo and the ledger
    (APPLY, "the sites the hint alone vouches for are not listed", "    if heuristic:\n        out += [", "    if False:\n        out += [", SUMMARY),
    (APPLY, "the undo command is not printed", "    if total:\n        out += [\"Undo everything", "    if False:\n        out += [\"Undo everything", SUMMARY),
    (APPLY, "the undo goes in the order the commits were made", "    return list(reversed(commits)), (", "    return list(commits), (", UNDO_EXACT),
    (APPLY, "the undo ignores a HEAD on another line of history", '        if git.run("merge-base", "--is-ancestor", last, head).code != 0:', "        if False:", UNDO_OTHER_LINE),
    (APPLY, "the undo ignores later commits on the same files", "        if moved & set(touched):", "        if False:", UNDO_SAME_FILE),
    (APPLY, "the undo ignores staged changes", '    if git.parts("diff", "--cached", "--name-only", "-z", "--"):', "    if False:", UNDO_STAGED),
    (APPLY, "a failed revert is not noticed", "            if result.code or after == before:", "            if False:", UNDO_FAILS),
    (APPLY, "--no-ledger is ignored", "    if disabled:\n        return", "    if False:\n        return", NO_LEDGER),
    (APPLY, "a note is written when nothing was committed", "    if not made:\n        return \"\"", "    if False:\n        return \"\"", NO_NOTE),
    (LEDGER, "a note may read like a decision", "    if TRANSITION.fullmatch(summary):", "    if False:", f"{NOTE}.test_a_note_that_reads_like_a_status_change_is_refused_because_it_would_count_as_a_decision"),
    # a file somebody else edits while the run works is never overwritten
    (RESTORE, "a file changed after the fix is put back over", "    if now not in allowed:", "    if False:", CONC_EDIT),
    (RESTORE, "an index entry staged by somebody else is put back over", '    if stage != "0" or blob not in blobs or mode not in ("100644", "100755"):', "    if False:", CONC_INDEX),
    (RESTORE, "the permission bits git does not track are not set back", "held.mode != before[path].mode and _applygit.set_mode(top, path, before[path].mode):", "held.mode != before[path].mode and False:", PERMISSIONS),
    (RESTORE, "a restoration that moved HEAD is called verified", "        if git.head() != (head, tree):", "        if False:", IC_HEAD),
    # stop signals, kills and the marker of a run that was killed
    (EXEC, "a closed terminal is not caught", 'TERMINATING = ("SIGHUP", "SIGINT", "SIGQUIT", "SIGTERM")', 'TERMINATING = ("SIGINT", "SIGQUIT", "SIGTERM")', SIG_EACH),
    (EXEC, "a quit signal is not caught", 'TERMINATING = ("SIGHUP", "SIGINT", "SIGQUIT", "SIGTERM")', 'TERMINATING = ("SIGHUP", "SIGINT", "SIGTERM")', SIG_EACH),
    (EXEC, "a signal the run started ignoring is taken over", "            if signal.getsignal(number) != signal.SIG_IGN:", "            if True:", SIG_IGNORED),
    (UNIT, "a stop signal can cut the commit in two", "    with _applyexec.critical(True):\n        git.must(\"add\"", "    if True:\n        git.must(\"add\"", IC_HELD),
    (UNIT, "no marker is written before the tool runs", "        touched = True\n        begin_intent(run, unit, files, before)\n        try:", "        touched = True\n        try:", SIG_KILL),
    (UNIT, "the files as the fix left them are not in the marker", '    intent["written"] = {path: list(fp) for path, (fp, _) in written.items()}', '    intent["written"] = None', SIG_KILL_EDIT),
    (UNIT, "the test command's process group is not in the marker", "                              started=lambda pid: remember_group(run, pid))", "                              started=None)", SIG_KILL),
    (INTENT, "a marker with nothing behind it stops the next run", "        if not status:\n            return None", "        if False:\n            return None", KILL_EARLY),
    (INTENT, "a commit with another subject is taken for the killed run's", '        if git.text("log", "-1", "--format=%s", "HEAD") != intent["subject"]:\n            return None', "        if False:\n            return None", IC_SUBJECT),
    (INTENT, "a commit with other files is taken for the killed run's", '    if made != set(intent.get("files", [])) or len(changes) != len(made):', "    if False:", IC_FILES),
    (APPLY, "undo does not adopt the killed run's commit", "                _applyintent.adopt(git, state, commit)\n                found_line", "                found_line", IC_FIND),
    # the ledger note and the one-at-a-time calls
    (UNIT, "the ledger note is not committed", '        new, tree = commit_unit(run, unit, [path], run.head, before, written, "n/a", "n/a")', "        new, tree = run.head, run.tree", LEDGER_FLOW),
    (UNIT, "a note that rewrites existing lines is committed", "        if deleted or not added:", "        if False:", REWRITTEN_LEDGER),
    (UNIT, "an untracked ledger is committed to", '        if held[0] not in _applycheck.REGULAR_MODES or held[2] != "0" or git.blob_at("HEAD", path) != held[1] or git.worktree_blob(path) != held[1]:', "        if False:", UNTRACKED_LEDGER),
    (APPLY, "sites in two files are taken in one call", "    if len(files) > 1:", "    if False:", TWO_FILES),
    (APPLY, "a one-at-a-time pass is shown as plain pass", '        star = "*" if r.unit.kind == "site" else ""', '        star = ""', STARRED),
    (UNIT, "a one-at-a-time commit says the tests covered it", '            tests = "The test command passed before and after, but no test is known to run these lines: it says nothing about them."', '            tests = "The tests passed before and after."', STARRED),
    (APPLY, "an abbreviated flag is a confirmation", 'with the checks, tests and commits", allow_abbrev=False)', 'with the checks, tests and commits")', ABBREVIATION),
    (APPLY, "a refused undo does not say how to revert by hand", '    by_hand = by_hand_command(git, commits, head)', '    by_hand = ""', BY_HAND),
    # gaps the first review found
    (EXEC, "the test command and the tool inherit the caller's input", "stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,", "stdin=None, stdout=subprocess.PIPE,", NO_INPUT),
    (STATE, "state files are readable by everyone", 'os.O_EXCL | getattr(os, "O_NOFOLLOW", 0), 0o600)', 'os.O_EXCL | getattr(os, "O_NOFOLLOW", 0), 0o666)', PRIVATE),
    (STATE, "the state folder is open to everyone", "os.mkdir(self.folder, 0o700)", "os.mkdir(self.folder, 0o777)", PRIVATE),
    (REPO, "a file hidden with skip-worktree is not a change", 'if e[0].islower() or e[0] == "S"]', "if e[0].islower()]", SKIP_WORKTREE),
    (APPLY, "a revert that made no commit is believed", "            if result.code or after == before:", "            if result.code:", UNDO_NO_COMMIT),
    (APPLY, "undo ignores uncommitted edits in the plan's files", "    dirty = [name for _, name in git.status() if name in touched]\n    if dirty:", "    dirty = []\n    if dirty:", UNDO_DIRTY),
    (APPLY, "undo ignores a merge after the last commit", '        if git.text("rev-list", "--merges", "--count", f"{last}..{head}") != "0":', "        if False:", UNDO_MERGE),
    (PLAN, "a batch may list a file none of its sites are in", "    if len(set(files)) != len(files) or set(files) != {s.file for s in sites}:", "    if False:", PLAN_FILES),
    (PLAN, "the plan's site cap is not enforced when reading", "    if not sites or len(sites) > max_sites:", "    if not sites:", PLAN_CAP),
    (REPO, "the recorded trees are not compared", 'git.text("rev-parse", f"{item[\'commit\']}^{{tree}}") != item.get("tree")', "False", STATE_TREE),
    (APPLY, "a one-character plan hash is accepted", 'HASH = re.compile(r"^[0-9a-f]{8,64}$")', 'HASH = re.compile(r"^[0-9a-f]{1,64}$")', UNDO_HASH),
    (APPLY, "an ambiguous plan hash picks the first plan", "    if len(found) != 1:", "    if not found:", UNDO_HASH),
    (EXEC, "a variable assignment in front of the test command is run", "    if not all(segments) or ASSIGNMENT.match(segments[0][0]) or any(ASSIGNMENT.match(s[0]) for s in segments):", "    if not all(segments):", SPLIT),
    (APPLY, "the printed undo command names no repository", '"undo", digest, "--repo", top))', '"undo", digest, "--repo", "."))', UNDO_COMMAND),
    (APPLY, "the printed undo command is not quoted", 'return " ".join(shlex.quote(part) for part in (sys.executable', 'return " ".join(part for part in (sys.executable', UNDO_COMMAND),
    (APPLY, "the printed undo command names the script from nowhere", '"-B", os.path.abspath(__file__), "undo"', '"-B", "fixapply.py", "undo"', UNDO_COMMAND),
    # the ledger is written only for what the user was shown
    (APPLY, "the confirmation does not name the ledger note", "    if no_ledger:\n        lines.append(", "    if True:\n        lines.append(", CONFIRM_NAMES_NOTE),
    (APPLY, "the confirmation does not say the note is one more commit", 'and, when git tracks the ledger, commit it as one more commit on the branch "', 'and, when git tracks the ledger, record it "', CONFIRM_NAMES_NOTE),
    (APPLY, "the confirmation does not say --no-ledger leaves the ledger alone", '"--no-ledger: the ledger is not touched and no ledger commit is made."', '"--no-ledger given."', CONFIRM_NO_LEDGER),
    (APPLY, "undo writes the ledger note without being asked", '        if not args.ledger_note:\n            print("Ledger: no note', '        if False:\n            print("Ledger: no note', UNDO_NO_NOTE),
    (APPLY, "undo's note is not committed", "        commit, message = _applyunit.commit_note(noter,", "        commit, message = None, 'x'  # _applyunit.commit_note(noter,", UNDO_NOTE),
    (APPLY, "the ledger file is back in the undo's overlap check", '    touched = sorted({name for c in commits for name in c["files"]})', '    touched = sorted({name for c in state["commits"] for name in c["files"]})', UNDO_LEDGER_EDIT),
    (APPLY, "undo reverts the note commit too", '    commits = [c for c in state["commits"] if c["kind"] != "note" and c["commit"] not in state["undone"]]', '    commits = [c for c in state["commits"] if c["commit"] not in state["undone"]]', UNDO_NOT_NOTE),
    (APPLY, "undo leaves a conflicted revert in the tree", '                    git.run("revert", "--abort", write=True)', "                    pass", UNDO_CONFLICT),
    (UNIT, "a commit is recorded only after its check", '        run.state["commits"].append(record)\n        run.state["intent"] = None\n        run.save()\n        problems = [reported_failure]', '        run.state["intent"] = None\n        problems = [reported_failure]', IC_RECORDED),
    (UNIT, "an eslint rule the plan did not mark safe is safe at apply time", '            if item["safe"] and not set(item["rule"].split(",")) <= safe:', "            if False:", TWO_RULES),
    (APPLY, "a site named twice counts twice", "        if site not in found:\n            found.append(site)", "        if True:\n            found.append(site)", NAMED_TWICE),
    # the residual faults of the delta review
    (UNIT, "what is restored is decided from the fingerprint taken after the tool, not from the diff against the bytes before the run",
     "                suspect = _applyrestore.suspects(git, run.repo.top, files, spans, before, written)", "                suspect = {}", EDIT_FIX),
    (UNIT, "the restore is not told which files are suspect", "        return _applyrestore.restore_unit(run.git, run.repo.top, run.tree, files, head_blobs, before, head, written, suspect)",
     "        return _applyrestore.restore_unit(run.git, run.repo.top, run.tree, files, head_blobs, before, head, written, {})", EDIT_FIX),
    (RESTORE, "a changed line outside the batch's sites does not make a file suspect", "        if outside:\n            found[path] = (", "        if False:\n            found[path] = (", EDIT_REPORT),
    (RESTORE, "a change git does not show as lines does not make a file suspect", "        elif not shown:", "        elif False:", EDIT_UNSHOWN),
    (UNIT, "all of a check's rules are passed to eslint, not only the plan's safe ones", "sorted(set(plan.refs) & safe_rules(plan))", "sorted(set(plan.refs))", TWO_RULES),
    (UNIT, "the marker is cleared whatever HEAD is", '        if now == parent and self.state.get("intent") is not None:', '        if self.state.get("intent") is not None:', LANDS_FOREIGN),
    (UNIT, "a commit that failed is not looked for at HEAD again", "            made = _applyintent.committed_by_it(git, intent)\n            if not made:", "            made = None\n            if not made:", LANDS_FAILS),
    (UNIT, "a commit git reported as failed is passed as a plain success", "        problems = [reported_failure] if reported_failure else []", "        problems = []", LANDS_FAILS),
    (UNIT, "a git commit that ran out of time is taken for one that did not commit", "        if done.code:\n            # git can fail, or run out of time", "        if done.code > 0:\n            # git can fail, or run out of time", LANDS_STALLS),
    (APPLY, "undo writes its ledger note to the path recorded at apply time", 'path = Path(repo.top) / state["prefix"] / _config.LEDGER_DIR / "rules.yaml"', 'path = Path(state["root"]) / _config.LEDGER_DIR / "rules.yaml"', IN_A_COPY),
    (APPLY, "undo writes its ledger note at the top of the repository, not in the plan's folder", 'path = Path(repo.top) / state["prefix"] / _config.LEDGER_DIR / "rules.yaml"', 'path = Path(repo.top) / _config.LEDGER_DIR / "rules.yaml"', IN_A_COPY),
    # the review's further gaps, and what was found beside them
    (APPLY, "undo no longer checks that the files hold their earlier contents", '        wrong = [name for name, blob in first.items() if git.blob_at("HEAD", name) != blob]', "        wrong = []", R6),
    (REPO, "an undone plan is not used up", '    if state.get("undone"):\n        return "this plan was applied and then undone; it is used up, so make a new one with fixplan.py"', '    if False:\n        return "x"', R8),
    (APPLY, "the confirmation does not say a ledger git does not track gets no commit", '"(a ledger git does not track gets the note and no commit). --no-ledger skips this.")', '"--no-ledger skips this.")', UNTRACKED_NOTE),
    (INTENT, "a marker with fields of the wrong type is used", "    if good:\n        return None", "    if True:\n        return None", CRAFTED),
    (INTENT, "a process group of any size is trusted", "(pgid is None or (type(pgid) is int and 0 <= pgid <= MAX_PGID))", "True", CRAFTED),
    (APPLY, "undo does not look at the shape of the marker", '            bad = _applyintent.shape_problem(state["intent"])\n            if bad:\n                raise Refusal(bad)', '            bad = None\n            if bad:\n                raise Refusal(bad)', CRAFTED),
    (INTENT, "a marker's label reaches the terminal as it is", 'label = fixplan.show(intent.get("label", "a unit"))', 'label = intent.get("label", "a unit")', ESCAPES_IN_MARKER),
    # a line saved beside a site line is merged by git into the tool's own hunk
    (CHECK, "a hunk is accepted whenever it lies inside the edit spans, whatever it adds", "        elif edits is not None and not explained(edits, first, count, new_count, old, new):", "        elif False:", BESIDE_STOPS),
    (CHECK, "the lines the covering edits add are not counted against a hunk", "    if new_count <= predicted:\n        return True", "    return True", BESIDE_KEPT),
    (CHECK, "a line that was not cut at all may be what a partial edit leaves of a line", "len(new) < len(old) and bool(new.strip()) and", "bool(new.strip()) and", MIXED_USER),
    (CHECK, "a blank line may be what a partial edit leaves of a line", "len(new) < len(old) and bool(new.strip()) and", "len(new) < len(old) and", MIXED_USER),
    (CHECK, "a line deleted outright is counted against the edits", "row.append(min(cost[j + 1], row[j] + 1,", "row.append(min(cost[j + 1] + 1, row[j] + 1,", MIXED_OK),
    (CHECK, "a line cut short is counted against the edits", "cost[j] + (0 if not added and _cut_from(new_line, old_line) else 1)))", "cost[j] + 1))", MIXED_OK),
    (CHECK, "a cut line is not charged against the edit that adds a line for it", "cost[j] + (0 if not added and _cut_from(new_line, old_line) else 1)))", "cost[j] + (0 if _cut_from(new_line, old_line) else 1)))", MIXED_USER),
    (CHECK, "a line somebody saved among the tool's own is not counted", "row.append(min(cost[j + 1], row[j] + 1,", "row.append(min(cost[j + 1], row[j],", MIXED_USER),
    (CHECK, "the lines the edits add are not what the unmatched new lines are held to", "    return cost[new_count] <= predicted", "    return True", MIXED_USER),
    (CHECK, "an edit adds its lines to a hunk that holds only part of it", "if first <= begin and end <= last]", "if True]", MULTI_ROW),
    (APPLY, "the apply command does not say the check is best effort", "    lines.append(BEST_EFFORT)\n", "", SAID_RUN),
    (APPLY, "the confirmation is shown without the limit", "    lines.append(BEST_EFFORT)\n", "", SAID_REFUSED),
    (CHECK, "a replaced line is not counted against the edits", "cost[j] + (0 if not added and _cut_from(new_line, old_line) else 1)))", "cost[j]))", MIXED_ADDED),
    (CHECK, "an edit's new line need not be its old line with text removed in the same place", "all(byte in rest for byte in new)", "True", BESIDE_STOPS),
    (CHECK, "the edits are not kept with the spans, so the hunk is compared with nothing", "    lines.edits = tuple(sorted({(first, last, added) for first, last, added in edits}))", "    lines.edits = None", BESIDE_STOPS),
    # a line saved on its own is never the tool's, and the verdict on the files is never cut short by a stop signal
    (CHECK, "the lines a recorded edit adds are not predicted", "    predicted = sum(added for _, _, added in edits)", "    predicted = 0", PURE_PAIR),
    (FIXSITES, "a ruff fix that only inserts text is marked safe, so the run is asked to apply it", 'if any(isinstance(edit, dict) and edit.get("location") == edit.get("end_location") for edit in edits or []):', "if False:", f"{DELTA}.AFixThatOnlyInsertsIsNeverAppliedByTheRun.test_the_insertion_site_is_manual_and_only_the_deleting_site_is_fixed_and_committed"),
    (UNIT, "a stop signal can reach the comparison before its verdict is set", "            with _applyexec.critical(True):  # a stop signal waits", "            if True:  # a stop signal waits", SIGNALLED),
    (LEDGER, "the note changes the ledger it was given", "    data = copy.deepcopy(data)\n    find_rule(data, rule_id).setdefault(\"history\", [])", "    find_rule(data, rule_id).setdefault(\"history\", [])", f"{NOTE}.test_the_history_grows_by_the_note_and_nothing_else_changes"),
    # the edges of the apply and undo commands
    (UNIT, "a closed terminal stops the run at a progress line", "    try:\n        print(text, flush=True)\n    except (OSError, ValueError):\n        pass\n",
     "    print(text, flush=True)\n", f"{ROBUST}.ClosedStandardOutput.test_a_run_whose_standard_output_is_closed_still_finishes_its_batches_and_commits"),
    (UNIT, "a stop signal can reach the ledger note's read-back before its verdict is set",
     "            with _applyexec.critical(True):  # held off until `written` is set: the restore needs to know what the write left",
     "            if True:  # held off until `written` is set: the restore needs to know what the write left",
     f"{ROBUST}.SignalInTheLedgerNote.test_a_stop_signal_while_the_note_is_read_back_leaves_the_ledger_as_it_was_and_the_run_says_so"),
    (UNIT, "the fix tool's process group is not in the marker", "_applyexec.tool_env(), run.tool_timeout, started=lambda pid: remember_group(run, pid))",
     "_applyexec.tool_env(), run.tool_timeout)", f"{ROBUST}.FixToolKilledWithTheRun.test_a_run_killed_while_the_fix_tool_works_names_the_tools_process_group_to_the_next_run"),
    (INTENT, "the next run calls a fix tool a test command", 'running = "fix tool" if intent.get("stage") == "fix" else "test command"', 'running = "test command"',
     f"{ROBUST}.FixToolKilledWithTheRun.test_a_run_killed_while_the_fix_tool_works_names_the_tools_process_group_to_the_next_run"),
    (APPLY, "the by-hand command names a commit that already has its revert", 'left = [c["commit"][:12] for c in reversed(commits) if c["commit"] not in reverted]',
     'left = [c["commit"][:12] for c in reversed(commits)]',
     f"{ROBUST}.UndoKilledBetweenSteps.test_the_by_hand_command_after_an_undo_killed_after_a_revert_leaves_out_the_commit_already_reverted"),
]
# Not listed, with the reason. Each is an edit nobody can observe, because the same thing is checked twice on purpose:
# - the permission-bits check on a batch file (check_changes) and the mode check on git's raw diff: either alone catches a tool
#   that changes a mode, so removing one leaves the other;
# - the HEAD check after the tests and the one at the start of the commit: either alone catches a HEAD that moved;
# - the clean-start check, the blob check and the sites check at the start of a unit, and the same three before anything runs
#   (the unit's own copy is what protects a run in which something changes in between, which a test cannot time);
# - `--no-verify` on the commit: the hooks directory is also pointed at nothing, so no hook can run with or without it;
# - the cut of a program's output to its last bytes: the report keeps only a tail either way, so only the memory use changes;
# - the refusal of an eslint check none of whose rules is safe in the plan (`if not rules` in tool_argv): the sites check before
#   anything runs already refuses such a plan, so no plan reaches it;
# - the stop-signal hold around `note_written` (it only keeps the marker's `written` field, which nothing reads once the unit has
#   been put back or kept), and the hold around `written_of` beside the one that is tested: a signal in the shim's window is
#   held by the one block they share;
# - the size limit on the hunks `explained` matches (`MAX_MATCHED`): a hunk over it is refused, and the match of one over it would
#   refuse it too, only slower, so no test can tell the two apart except by the time it takes;
# - the separate refusal of a hunk with no old line in `outside_spans`: `explained` refuses it too, since no edit is inside a hunk
#   that spans no line, so the branch only gives it a plainer message;
# - the suspect check's `GitError` branch and its "changed again while it was looked at" branch: git failing at that moment, or a
#   save landing in the milliseconds between two reads, cannot be timed from a test;
# - the check on the index before the commit and the check on the commit after it: the shim that adds a file races only the
#   second, and no test can time a change between the first and the commit.


def run_test(project: Path, test: str) -> bool:
    done = subprocess.run([sys.executable, "-B", "-m", "unittest", test], cwd=project / "tests", capture_output=True, text=True)
    return done.returncode == 0


class ApplyMutants(unittest.TestCase):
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
    def test_there_are_at_least_forty_mutants_and_each_names_a_test_that_exists(self):
        self.assertGreaterEqual(len(MUTANTS), 40)
        for script, what, old, new, test in MUTANTS:
            module, _, rest = test.partition(".")
            self.assertTrue((ROOT / "tests" / f"{module}.py").is_file(), test)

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
