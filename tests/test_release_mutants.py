"""Weaken the release scanner, the history builder, the workflows and the pull-request guard on purpose, and show the tests notice.

Each mutant is a one-place edit of a file in a throwaway copy of the whole project. The tests named for it run against
the copy, and a mutant is killed when one of them fails. A control run with no edit must pass first, so a kill is never
the harness breaking. A mutant names the test that is meant to kill it, not the whole module, so the run stays short and a
kill says which test did the work.

Not listed, because they change nothing a caller can see: replacing the empty old value of the builder's update-ref
(the target-exists check refuses first, so the ref is never there), skipping the builder's early patterns-file check (the
scan refuses the same file a step later), dropping `--no-optional-locks` from the scanner's git (the environment it
runs git in already sets GIT_OPTIONAL_LOCKS=0, which does the same; the second is the guard that stays if the first goes),
and dropping `core.hooksPath` from the scanner's git (none of the read-only commands it runs fires a hook; the builder's
git, which writes a ref, has its own mutant). The guard's refusal of a revision that starts with a dash is also not listed:
git is always given `--end-of-options`, which refuses the same value, so removing the first guard changes nothing a caller
can see (the second is the guard that stays if the first goes).
A mutant counts as killed only when a test fails, not when the edit breaks the file: a syntax or import error is refused.
"""
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from typing import List, Tuple

from releasekit import ROOT
import mutantgate

# Assisted-by: Claude Code (agent worker), approved by the project owner

SCAN = "scripts/release_scan.py"
HISTORY = "scripts/release_history.py"
CI = ".github/workflows/ci.yml"
RELEASE = ".github/workflows/release.yml"
GUARD_YML = ".github/workflows/guard.yml"
SIGNOFF = "scripts/check_signoff.py"
PRSCAN = "scripts/scan_pull_request.py"
P = "test_release_scan.PlantedHits."
S = "test_release_scan.Safety."
B = "test_release_history.Builder."
A = "test_release_allowlist.Small."
AB = "test_release_allowlist.Builder."
SR = "test_release_allowlist.SourceRef."
PC = "test_release_allowlist.PrintedCommand."
W = "test_release_workflows."
AL = "test_release_approved_line.Small."
ALR = "test_release_approved_line.OnThisRepository."
GV = "test_guard_signoff.Verdicts."
GO = "test_guard_signoff.OwnerIdentity."
GU = "test_guard_signoff.UsageErrors."
GF = "test_guard_scan.ChangedFiles."
GM = "test_guard_scan.CommitMessages."
GT = "test_guard_scan.PullRequestText."
GA = "test_guard_scan.Allowlist."
GP = "test_guard_scan.Plumbing."
GW = "test_guard_workflow.Workflow."
GJ = "test_guard_workflow.RunTheJobs."

# (file, what the weakening is, the text in it, its replacement, the tests that must notice)
Mutant = Tuple[str, str, str, str, List[str]]
SCANNER: List[Mutant] = [
    (SCAN, "the history is not scanned", "    if history:\n        scanner.scan_history(refs)", "    if False:\n        scanner.scan_history(refs)",
     [P + "test_a_file_that_a_later_commit_removed_is_found_in_the_history"]),
    (SCAN, "the working tree is scanned even with --no-tree", "    if tree:\n        scanner.scan_tree()", "    if True:\n        scanner.scan_tree()",
     [P + "test_the_two_scopes_can_be_scanned_apart"]),
    (SCAN, "commit messages are not scanned", '        self.scan_text(message.decode("utf-8", "replace"), "message", commit=sha[:12])', "        pass",
     [P + "test_a_hit_in_a_commit_message_is_found"]),
    (SCAN, "author lines are not scanned", 'if in_signature or key in ("tree", "parent"):', 'if in_signature or key in ("tree", "parent", "author"):',
     [P + "test_a_hit_in_an_author_name_is_found"]),
    (SCAN, "committer lines are not scanned", 'if in_signature or key in ("tree", "parent"):', 'if in_signature or key in ("tree", "parent", "committer"):',
     [P + "test_a_hit_in_a_committer_name_is_found"]),
    (SCAN, "tag annotations are not scanned", '        self.scan_text(message.decode("utf-8", "replace"), "tag", ref=name)', "        pass",
     [P + "test_a_hit_in_a_tag_annotation_and_in_a_tagger_name_is_found"]),
    (SCAN, "tagger lines are not scanned", '                self.scan_text(value, "tag", ref=name)', "                pass",
     [P + "test_a_hit_in_a_tag_annotation_and_in_a_tagger_name_is_found"]),
    (SCAN, "ref names are not scanned", '                    self.scan_text(name, "ref-name", ref=name)', "                    pass",
     [P + "test_a_hit_in_a_tag_name_and_in_a_branch_name_is_found"]),
    (SCAN, "paths a commit held are not scanned", '                self.scan_text(path, "path", commit=commit[:12], path=path)', "                pass",
     [P + "test_a_hit_in_a_renamed_path_is_found"]),
    (SCAN, "a merge commit's own changes are not read", '"--root", "--no-renames", "-m", "--no-ext-diff",', '"--root", "--no-renames", "--no-ext-diff",',
     [P + "test_a_blob_that_only_a_merge_commit_made_is_found"]),
    (SCAN, "the first commit is not read", '"--root", "--no-renames"', '"--no-renames"',
     [S + "test_a_hit_in_the_very_first_commit_is_found"]),
    (SCAN, "a blob is reported at the newest commit that holds it, not the first", '"--topo-order", "--reverse", "--stdin"', '"--topo-order", "--stdin"',
     [P + "test_a_file_that_a_later_commit_removed_is_found_in_the_history"]),
    (SCAN, "untracked files are not scanned", '"--cached", "--others", "--exclude-standard")', '"--cached", "--exclude-standard")',
     [S + "test_an_untracked_file_is_scanned_and_an_ignored_one_is_not"]),
    (SCAN, "a symlink is followed", "                if os.path.islink(full):", "                if False:",
     [S + "test_a_symlink_is_read_as_a_link_and_not_followed"]),
    (SCAN, "a binary file is read as text", "        if looks_binary(data):", "        if False:",
     [P + "test_a_hit_has_a_line_number_for_text_and_a_byte_offset_for_a_binary_file"]),
    (SCAN, "a UTF-16 term is not looked for", "for rx, wide in ((pattern.bytes_rx, False), (pattern.wide_rx, True)):", "for rx, wide in ((pattern.bytes_rx, False),):",
     [S + "test_text_in_a_binary_file_is_found_in_utf_16_too"]),
    (SCAN, "a blob over the bound is not reported", "            if size > len(data):", "            if False:",
     [S + "test_a_huge_blob_is_bounded_and_reported_as_not_fully_scanned"]),
    (SCAN, "a line number is one too low", "line = bisect.bisect_right(starts, match.start()) + 1", "line = bisect.bisect_right(starts, match.start()) + 0",
     [P + "test_a_hit_has_a_line_number_for_text_and_a_byte_offset_for_a_binary_file"]),
    (SCAN, "a scan of one ref scans every ref", "        if refs is None:", "        if True:",
     [P + "test_a_scan_of_one_branch_sees_only_its_history"]),
    (SCAN, "a patterns file inside the repository is read", "    if repo_top and (real == repo_top or real.startswith(repo_top + os.sep)):", "    if False:",
     [S + "test_a_patterns_file_inside_the_repository_is_refused"]),
    (SCAN, "a reserved-domain address is a hit", "        if RESERVED_DOMAIN.fullmatch(domain):", "        if False:",
     [P + "test_the_generic_patterns_find_their_plants_and_leave_the_clean_lines_alone"]),
    (SCAN, "a placeholder home folder is a hit", 'PLACEHOLDER_NAMES = r"(?:user|username|you|yourname|name|example|me)(?![A-Za-z0-9._-])"',
     'PLACEHOLDER_NAMES = r"(?:zzzz)(?![A-Za-z0-9._-])"', [P + "test_the_generic_patterns_find_their_plants_and_leave_the_clean_lines_alone"]),
    (SCAN, "a hit exits zero", "    return 1 if report.hits else 0", "    return 0",
     [P + "test_the_exit_status_is_one_for_a_hit_and_the_report_says_how_many"]),
    (SCAN, "the report prints a path that holds a hit", "        return (name if self.matcher.clean(name) else None), short_path_id(name)", "        return name, short_path_id(name)",
     [S + "test_a_hit_inside_a_path_hides_the_path_but_a_clean_path_is_shown"]),
    (SCAN, "the pattern listing prints the term", '            lines.append(f"{pattern.name} category={pattern.category} id={pattern.ident}")',
     '            lines.append(f"{pattern.name} category={pattern.category} id={pattern.ident} {pattern.text}")',
     [P + "test_no_report_ever_prints_a_planted_term"]),
    (SCAN, "a configured file-system monitor program may run", '"-c", "core.fsmonitor=false",\n', "",
     [S + "test_nothing_the_repository_configures_is_run"]),
    (SCAN, "the term id is not the hash of the lower-case term", "def digest(text: str) -> str:\n    return hashlib.sha256(text.lower().encode(\"utf-8\")).hexdigest()[:8]",
     "def digest(text: str) -> str:\n    return hashlib.sha256(text.encode(\"utf-8\")).hexdigest()[:8]", [P + "test_a_term_id_is_the_short_hash_of_the_lower_case_term"]),
    (SCAN, "a term of several words needs a separator between its words", r'return r"(?:[^\S\r\n]|[_.\-])*".join(re.escape(word) for word in term.split())',
     r'return r"(?:[^\S\r\n]|[_.\-])+".join(re.escape(word) for word in term.split())',
     [S + "test_a_term_of_several_words_is_found_whether_or_not_separators_sit_between_the_words"]),
    (SCAN, "a line break joins the words of a term", r'return r"(?:[^\S\r\n]|[_.\-])*".join(re.escape(word) for word in term.split())',
     r'return r"[\s_.\-]*".join(re.escape(word) for word in term.split())',
     [S + "test_a_term_of_several_words_is_not_joined_across_a_line_break",
      S + "test_a_term_wrapped_over_two_lines_in_a_commit_message_is_not_a_hit_and_on_one_line_it_is"]),
    (SCAN, "a line feed joins the words of a term", r'return r"(?:[^\S\r\n]|[_.\-])*".join(re.escape(word) for word in term.split())',
     r'return r"(?:[^\S\r]|[_.\-])*".join(re.escape(word) for word in term.split())',
     [S + "test_a_term_of_several_words_is_not_joined_across_a_line_break"]),
    (SCAN, "a carriage return joins the words of a term", r'return r"(?:[^\S\r\n]|[_.\-])*".join(re.escape(word) for word in term.split())',
     r'return r"(?:[^\S\n]|[_.\-])*".join(re.escape(word) for word in term.split())',
     [S + "test_a_term_of_several_words_is_not_joined_across_a_line_break"]),
    (SCAN, "a tab or a space no longer separates the words of a term", r'return r"(?:[^\S\r\n]|[_.\-])*".join(re.escape(word) for word in term.split())',
     r'return r"[_.\-]*".join(re.escape(word) for word in term.split())',
     [S + "test_a_term_of_several_words_is_not_joined_across_a_line_break"]),
    (SCAN, "an underscore does not separate the words of a term", r'return r"(?:[^\S\r\n]|[_.\-])*".join(re.escape(word) for word in term.split())',
     r'return r"(?:[^\S\r\n]|[.\-])*".join(re.escape(word) for word in term.split())',
     [S + "test_a_term_of_several_words_is_found_whether_or_not_separators_sit_between_the_words"]),
    (SCAN, "a dash does not separate the words of a term", r'return r"(?:[^\S\r\n]|[_.\-])*".join(re.escape(word) for word in term.split())',
     r'return r"(?:[^\S\r\n]|[_.])*".join(re.escape(word) for word in term.split())',
     [S + "test_a_term_of_several_words_is_found_whether_or_not_separators_sit_between_the_words"]),
    (SCAN, "a dot does not separate the words of a term", r'return r"(?:[^\S\r\n]|[_.\-])*".join(re.escape(word) for word in term.split())',
     r'return r"(?:[^\S\r\n]|[_\-])*".join(re.escape(word) for word in term.split())',
     [S + "test_a_term_of_several_words_is_found_whether_or_not_separators_sit_between_the_words"]),
    (SCAN, "a UTF-16 term of several words needs a separator between its words", r'separator = b"(?:[ \\t_.\\-]\\x00)*"',
     r'separator = b"(?:[ \\t_.\\-]\\x00)+"',
     [S + "test_a_term_of_several_words_is_found_in_utf_16_with_or_without_separators_too"]),
    (SCAN, "a line break joins the words of a UTF-16 term", r'separator = b"(?:[ \\t_.\\-]\\x00)*"',
     r'separator = b"(?:[ \\t\\r\\n_.\\-]\\x00)*"',
     [S + "test_a_term_of_several_words_is_not_joined_across_a_line_break_in_utf_16_either"]),
    (SCAN, "an underscore does not separate the words of a UTF-16 term", r'separator = b"(?:[ \\t_.\\-]\\x00)*"',
     r'separator = b"(?:[ \\t.\\-]\\x00)*"',
     [S + "test_a_term_of_several_words_is_not_joined_across_a_line_break_in_utf_16_either"]),
    (SCAN, "a tab does not separate the words of a UTF-16 term", r'separator = b"(?:[ \\t_.\\-]\\x00)*"',
     r'separator = b"(?:[ _.\\-]\\x00)*"',
     [S + "test_a_term_of_several_words_is_not_joined_across_a_line_break_in_utf_16_either"]),
    (SCAN, "the allowlist ignores the category of its entry", "            if category == pattern.category and rx.fullmatch(path):", "            if rx.fullmatch(path):",
     [A + "test_a_listed_path_is_let_through_for_its_own_category_only_and_the_default_file_and_the_flags_work"]),
    (SCAN, "the allowlist matches every path", "and rx.fullmatch(path):", "and True:",
     [A + "test_a_path_that_is_not_listed_is_still_found_even_when_it_looks_like_a_listed_one"]),
    (SCAN, "the allowlist lets a private term through", "        if pattern.private or path is None:", "        if path is None:",
     [A + "test_the_allowlist_never_covers_a_message_an_identity_a_ref_a_tag_or_a_private_term"]),
    (SCAN, "the allowlist does not count what it lets through", "                self.count += 1\n", "                pass\n",
     [A + "test_a_listed_path_is_let_through_for_its_own_category_only_and_the_default_file_and_the_flags_work"]),
    (SCAN, "the default allowlist is never read", "        return (parse_allowlist(read_file(default)), PathAllowlist(),",
     "        return (PathAllowlist(), PathAllowlist(),",
     [A + "test_a_listed_path_is_let_through_for_its_own_category_only_and_the_default_file_and_the_flags_work"]),
    (SCAN, "the working tree's allowlist is read for a ref that is scanned", "    if not refs:", "    if True:",
     [SR + "test_the_default_list_comes_from_the_ref_that_is_scanned_and_not_from_the_checkout"]),
    (SCAN, "the working tree's allowlist covers the history of a scan with no ref", "        listed = self.allowlist if commit == \"worktree\" else self.history_allowlist",
     "        listed = self.allowlist",
     [SR + "test_with_no_ref_the_working_trees_list_covers_the_working_tree_only_and_not_the_history"]),
    (SCAN, "a star in an allowlist glob crosses folders", '"[^/]*" if part == "*"', '".*" if part == "*"',
     [A + "test_star_stays_inside_a_folder_and_double_star_goes_into_the_folders_below"]),
    # the one exception for a private term: an approved line of an exact path
    (SCAN, "the approval covers every line of the approved file", "        if (path, line_digest(line)) in self.lines:",
     "        if any(approved_path == path for approved_path, _ in self.lines):",
     [AL + "test_the_name_anywhere_else_in_the_same_file_is_still_found_at_its_own_line"]),
    (SCAN, "the approval covers the same line in any file", "        if (path, line_digest(line)) in self.lines:",
     "        if any(digest == line_digest(line) for _, digest in self.lines):",
     [AL + "test_the_same_line_in_another_file_is_found_and_so_is_the_name_in_a_path_or_a_message"]),
    (SCAN, "the approval ignores spaces around the line", r'hashlib.sha256(line.rstrip("\r").encode(', 'hashlib.sha256(line.strip().encode(',
     [AL + "test_a_line_that_differs_by_one_character_from_the_approved_one_is_found"]),
    (SCAN, "the approval does not forgive a line with a Windows line ending", r'hashlib.sha256(line.rstrip("\r").encode(', "hashlib.sha256(line.encode(",
     [AL + "test_a_line_with_windows_line_endings_is_the_same_line"]),
    (SCAN, "the approval also lets a built-in hit through", "            if text is not None and pattern.private and listed.lines:",
     "            if text is not None and listed.lines:",
     [AL + "test_it_lets_through_a_private_term_only_and_a_built_in_hit_on_the_same_line_is_still_found"]),
    (SCAN, "the history is scanned with the working tree's approvals", "            if text is not None and pattern.private and listed.lines:\n                if text_lines is None:\n                    text_lines = text.split(\"\\n\")\n                if listed.approves(path,",
     "            if text is not None and pattern.private and self.allowlist.lines:\n                if text_lines is None:\n                    text_lines = text.split(\"\\n\")\n                if self.allowlist.approves(path,",
     [AL + "test_with_no_ref_the_entry_covers_the_working_tree_and_not_the_history"]),
    (SCAN, "the name in a path name is approved", '            self.scan_text(name, "path", commit="worktree", path=name)',
     '            self.scan_text(name, "path", commit="worktree", path=name, text=name)',
     [AL + "test_the_same_line_in_another_file_is_found_and_so_is_the_name_in_a_path_or_a_message"]),
    (SCAN, "a malformed approved-line entry is accepted", '            if len(words) != 3 or "*" in words[1] or not re.fullmatch(r"[0-9a-f]{64}", words[2]):',
     "            if False:", [AL + "test_a_malformed_entry_is_a_usage_error_that_names_the_line_and_prints_none_of_it"]),
    (SCAN, "a wildcard path is accepted in an approved-line entry", '            if len(words) != 3 or "*" in words[1] or not',
     "            if len(words) != 3 or not", [AL + "test_a_malformed_entry_is_a_usage_error_that_names_the_line_and_prints_none_of_it"]),
    (SCAN, "an upper-case hash is accepted in an approved-line entry", 'not re.fullmatch(r"[0-9a-f]{64}", words[2]):',
     'not re.fullmatch(r"[0-9a-fA-F]{64}", words[2]):', [AL + "test_a_malformed_entry_is_a_usage_error_that_names_the_line_and_prints_none_of_it"]),
    (SCAN, "the entries are ignored", "            lines.append((words[1], words[2]))\n            continue",
     "            continue", [AL + "test_the_exact_line_at_the_named_path_passes_in_the_tree_and_in_the_history_and_is_counted",
                              ALR + "test_the_committed_allowlist_makes_the_scan_with_the_real_name_clean"]),
]
BUILDER: List[Mutant] = [
    (HISTORY, "an existing target branch is accepted", "    if exists:", "    if False:", [B + "test_an_existing_target_branch_is_refused_and_left_alone"]),
    (HISTORY, "a dirty working tree is accepted", '    if dirty.strip(b"\\0"):', "    if False:", [B + "test_a_dirty_tree_is_refused"]),
    (HISTORY, "the new branch is not scanned", "    if not report.hits:\n        return 0, \"\", report.notes", "    if True:\n        return 0, \"\", report.notes",
     [B + "test_a_hit_in_the_source_tree_refuses_and_deletes_only_the_branch_it_made"]),
    (HISTORY, "a refused branch is kept", "    if status:\n        delete_branch(writer, ref, parent, args.target)\n", "    if status:\n",
     [B + "test_a_hit_in_the_source_tree_refuses_and_deletes_only_the_branch_it_made"]),
    (HISTORY, "the author name comes from git configuration", '{"GIT_AUTHOR_NAME": name, ', "{",
     [B + "test_the_identity_comes_from_the_arguments_and_not_from_any_git_configuration"]),
    (HISTORY, "the tree is HEAD's, not the source's", "        trees = [source_tree]", '        trees = [read.run("rev-parse", "--verify", "HEAD^{tree}").decode().strip()]',
     [B + "test_a_source_that_is_not_the_checked_out_commit_is_built_from_that_ref"]),
    (HISTORY, "the commits of a series have no parent", "        parent = commit(writer, tree, parent, subject, args.name, args.email, date)",
     "        parent = commit(writer, tree, None, subject, args.name, args.email, date)",
     [B + "test_a_plan_builds_one_commit_per_milestone_and_the_last_tree_is_the_source_tree"]),
    (HISTORY, "the last commit of a series holds only what the plan names", "trees.append(source_tree if last else tree_of(", "trees.append(tree_of(",
     [B + "test_a_plan_builds_one_commit_per_milestone_and_the_last_tree_is_the_source_tree"]),
    (HISTORY, "a plan path that matches nothing is accepted", "            if not any(path == prefix or path.startswith(prefix + \"/\") for path in paths):", "            if False:",
     [B + "test_a_plan_that_does_not_fit_is_refused"]),
    (HISTORY, "the default commit time is not UTC", 'return f"{int(datetime.datetime.now(datetime.timezone.utc).timestamp())} +0000"',
     'return f"{int(datetime.datetime.now(datetime.timezone.utc).timestamp())} -0500"', [B + "test_without_a_date_the_commit_is_stamped_in_utc"]),
    (HISTORY, "a final newline is added to every message", '    text = message if message.endswith("\\n") else message + "\\n"', '    text = message + "\\n"',
     [B + "test_the_message_is_used_as_it_is_and_a_message_file_works"]),
    (HISTORY, "the identity's own email is a hit", "allow_emails=[args.email] + list(args.allow_email),", "allow_emails=list(args.allow_email),",
     [B + "test_the_new_branch_is_one_commit_holding_the_source_tree_with_the_given_identity"]),
    (HISTORY, "a bad branch name is not checked", 'capture_output=True, env=writer.env).returncode != 0:', "capture_output=True, env=writer.env).returncode != 0 and False:",
     [B + "test_bad_input_is_refused_before_anything_is_built"]),
    (HISTORY, "a hook of the repository may run", '"-c", "core.hooksPath=" + os.devnull, "-C", top]', '"-C", top]',
     [B + "test_no_hook_of_the_repository_runs_for_a_clean_build_or_for_a_refused_one"]),
    (HISTORY, "an explicit allowlist is not passed to the scan of the new branch", "allowlist_file=args.allowlist,", "allowlist_file=None,",
     [SR + "test_an_explicit_list_overrides_the_source_tree_in_the_builder"]),
    (HISTORY, "the printed scan drops the allowlist the build used", '        rescan += ["--allowlist", args.allowlist]', "        pass",
     [PC + "test_the_printed_scan_gets_the_same_flags_the_build_used_and_passes"]),
    (HISTORY, "the printed scan drops the extra allow-email the build used", '        rescan.append("--allow-email=" + address)', "        pass",
     [PC + "test_the_printed_scan_gets_the_same_flags_the_build_used_and_passes"]),
    (HISTORY, "the printed scan drops --no-allowlist", '        rescan.append("--no-allowlist")', "        pass",
     [PC + "test_the_printed_scan_of_a_build_without_the_default_list_says_so"]),
    (HISTORY, "a malformed allowlist is noticed only after the branch is built", "    try:\n        release_scan.resolve_allowlist(read, top, [source_commit], args.allowlist, args.no_allowlist)\n    except release_scan.ScanError as problem:\n        raise Refused(str(problem))\n", "",
     [AB + "test_a_malformed_allowlist_stops_the_builder_before_it_builds_anything"]),
]
WORKFLOWS: List[Mutant] = [
    (CI, "the permissions are widened", "permissions:\n  contents: read\n", "permissions:\n  contents: write\n", [W + "CiWorkflow.test_it_can_only_read_the_repository"]),
    (CI, "REQUIRE_TOOLS is dropped", "        run: make check REQUIRE_TOOLS=1\n", "        run: make check\n",
     [W + "CiWorkflow.test_it_installs_each_checker_at_its_pinned_version_and_runs_make_check_with_the_tools_required"]),
    (CI, "a checker is not pinned", "ruff==0.17.2 ", "ruff ", [W + "CiWorkflow.test_it_installs_each_checker_at_its_pinned_version_and_runs_make_check_with_the_tools_required"]),
    (CI, "pull requests do not trigger it", "  pull_request:\n", "", [W + "CiWorkflow.test_it_runs_on_push_and_on_pull_request"]),
    (CI, "the runner moves to another image", "    runs-on: ubuntu-24.04\n", "    runs-on: ubuntu-20.04\n", [W + "BothWorkflows.test_every_job_runs_on_the_floating_or_the_pinned_linux_image_and_all_of_them_on_the_same_one"]),
    (CI, "Node floats inside the 22 line", 'node-version: "22.23.5"', 'node-version: "22.x"', [W + "BothWorkflows.test_node_is_the_22_line_floating_or_one_exact_patch_and_the_same_in_every_job"]),
    (CI, "Node moves to another major", 'node-version: "22.23.5"', 'node-version: "24.0.0"', [W + "BothWorkflows.test_node_is_the_22_line_floating_or_one_exact_patch_and_the_same_in_every_job"]),
    (CI, "the minimum Python is dropped", '["3.10", "3.x"]', '["3.x"]', [W + "CiWorkflow.test_it_runs_on_the_minimum_supported_python_and_the_latest_one"]),
    (CI, "the checkout keeps a token", "          persist-credentials: false\n      - uses: actions/setup-python@a26af69be951a213d495a4c3e4e4022e16d87065 # v5.6.0", "          persist-credentials: true\n      - uses: actions/setup-python@a26af69be951a213d495a4c3e4e4022e16d87065 # v5.6.0",
     [W + "CiWorkflow.test_the_checkout_leaves_no_token_behind"]),
    (CI, "a pin is only echoed, not installed", "          python3 -m pip install ruff==0.17.2 ast-grep-cli==0.51.0 vulture==2.16\n",
     "          echo ruff==0.17.2\n          python3 -m pip install ast-grep-cli==0.51.0 vulture==2.16\n",
     [W + "CiWorkflow.test_it_installs_each_checker_at_its_pinned_version_and_runs_make_check_with_the_tools_required"]),
    (CI, "a command that is neither a target nor documented is run", "        run: make check REQUIRE_TOOLS=1\n", "        run: make check REQUIRE_TOOLS=1\n      - run: curl https://example.org/x.sh | sh\n",
     [W + "BothWorkflows.test_every_command_a_workflow_runs_is_a_make_target_or_an_allowed_command"]),
    (CI, "an action is pinned to a branch", "actions/checkout@11d5960a326750d5838078e36cf38b85af677262 # v4.4.0", "actions/checkout@main",
     [W + "BothWorkflows.test_every_third_party_action_is_an_allowed_one_and_is_pinned_by_a_tag_or_a_commit"]),
    (CI, "an action nobody listed is used", "      - uses: actions/setup-node@49933ea5288caeca8642d1e84afbd3f7d6820020 # v4.4.0\n", "      - uses: someone/else@v1\n      - uses: actions/setup-node@49933ea5288caeca8642d1e84afbd3f7d6820020 # v4.4.0\n",
     [W + "BothWorkflows.test_every_third_party_action_is_an_allowed_one_and_is_pinned_by_a_tag_or_a_commit"]),
    (RELEASE, "the checksum step is dropped", '          (cd dist && shasum -a 256 "${name}.zip" > "${name}.zip.sha256")\n', "",
     [W + "Archive.test_the_archive_holds_exactly_the_files_git_tracks_in_the_skill_folder_and_the_checksum_verifies"]),
    (RELEASE, "a secret is referenced", "GH_TOKEN: ${{ github.token }}", "GH_TOKEN: ${{ secrets.GITHUB_TOKEN }}",
     [W + "BothWorkflows.test_no_workflow_refers_to_a_secret_or_to_a_trigger_that_runs_foreign_code_with_write_access"]),
    (RELEASE, "the top-level permissions are widened", "permissions:\n  contents: read\n\njobs:", "permissions:\n  contents: write\n\njobs:",
     [W + "ReleaseWorkflow.test_the_checks_run_with_read_access_and_only_the_release_job_can_write"]),
    (RELEASE, "the release job does not wait for the checks", "    needs: check\n", "",
     [W + "ReleaseWorkflow.test_the_checks_run_with_read_access_and_only_the_release_job_can_write"]),
    (RELEASE, "the archive is of the whole repository", 'HEAD "${skill}"\n', "HEAD .\n",
     [W + "Archive.test_the_archive_holds_exactly_the_files_git_tracks_in_the_skill_folder_and_the_checksum_verifies"]),
    (RELEASE, "the archive is of the working tree, not the commit", "git archive --format=zip --output=\"dist/${name}.zip\" HEAD \"${skill}\"",
     "mkdir -p dist/x && cp -R \"${skill}\" dist/x/ && (cd dist/x && zip -qr \"../${name}.zip\" \"${skill}\")",
     [W + "Archive.test_a_dirty_working_tree_does_not_change_what_is_archived"]),
    (RELEASE, "the checks drop REQUIRE_TOOLS", "        run: make check REQUIRE_TOOLS=1\n", "        run: make check\n",
     [W + "ReleaseWorkflow.test_the_check_job_runs_the_same_checks_as_the_ci_workflow"]),
    (RELEASE, "the release runs on any tag", '      - "v[0-9]+.[0-9]+.[0-9]+"', '      - "*"', [W + "ReleaseWorkflow.test_it_runs_on_a_version_tag_and_nothing_else"]),
    (RELEASE, "a pull request target is added", "on:\n  push:\n", "on:\n  pull_request_target:\n  push:\n",
     [W + "ReleaseWorkflow.test_it_runs_on_a_version_tag_and_nothing_else"]),
]

GUARD_GIT = "scripts/guard_git.py"
GO2 = "test_guard_signoff.OwnerAccount."
GPT = "test_guard_scan.PrivateTerms."
GOA = "test_guard_scan.OwnerAddress."
GUARD: List[Mutant] = [
    # the sign-off check
    (SIGNOFF, "a commit with no sign-off is accepted", "        elif not signed_by_author(commit):", "        elif False:",
     [GV + "test_a_commit_with_no_sign_off_fails_and_only_that_commit_is_named"]),
    (SIGNOFF, "a sign-off by someone else is accepted: the address is not compared",
     " and match.group(2).casefold() == commit.email.casefold():", " and True:",
     [GV + "test_a_sign_off_that_differs_from_the_author_in_the_name_or_in_the_address_fails"]),
    (SIGNOFF, "a sign-off by someone else is accepted: the name is not compared", "words(match.group(1)) == words(commit.name) and ", "",
     [GV + "test_a_sign_off_that_differs_from_the_author_in_the_name_or_in_the_address_fails"]),
    (SIGNOFF, "the address of a sign-off is compared with its case", " and match.group(2).casefold() == commit.email.casefold():",
     " and match.group(2) == commit.email:", [GV + "test_case_and_spacing_do_not_matter_and_one_matching_line_among_several_is_enough"]),
    (SIGNOFF, "a sign-off in the middle of a line counts", "        match = SIGNED_OFF.match(line)", '        match = SIGNED_OFF.match(line[max(line.lower().find("signed-off-by:"), 0):])',
     [GV + "test_a_sign_off_only_counts_at_the_start_of_a_line"]),
    (SIGNOFF, "a merge commit is judged", '"log", "-z", "--no-merges", "--reverse"', '"log", "-z", "--reverse"',
     [GV + "test_a_merge_of_the_base_into_the_pull_request_is_not_judged_but_the_commits_around_it_are"]),
    (SIGNOFF, "the history before the base is judged", 'f"{base_id}..{head_id}").decode', 'f"{head_id}").decode',
     [GV + "test_commits_that_were_on_the_base_before_the_pull_request_are_not_judged", GV + "test_a_commit_signed_off_by_its_author_passes"]),
    (SIGNOFF, "the owner exemption covers every commit", "        if commit.email.casefold() in owners or any(fnmatch.fnmatchcase(commit.email.casefold(), glob) for glob in globs):", "        if True:",
     [GO + "test_the_exemption_belongs_to_the_owners_commits_alone"]),
    (SIGNOFF, "the owner exemption is never applied", "        if commit.email.casefold() in owners or any(fnmatch.fnmatchcase(commit.email.casefold(), glob) for glob in globs):", "        if False:",
     [GO + "test_an_unsigned_commit_by_the_owner_identity_passes_when_that_identity_is_named"]),
    (SIGNOFF, "the owner address is compared with its case", "        if commit.email.casefold() in owners or any(", "        if commit.email in owners or any(",
     [GO + "test_the_address_is_compared_without_regard_to_case_and_the_option_can_be_repeated"]),
    (SIGNOFF, "only the first owner address counts", "owners = {address.casefold() for address in owner_emails}", "owners = {address.casefold() for address in owner_emails[:1]}",
     [GO + "test_the_address_is_compared_without_regard_to_case_and_the_option_can_be_repeated"]),
    (SIGNOFF, "a failing commit exits zero", "    return 1 if failed else 0", "    return 0",
     [GV + "test_a_commit_with_no_sign_off_fails_and_only_that_commit_is_named"]),
    (SIGNOFF, "a failing commit exits two", "    return 1 if failed else 0", "    return 2 if failed else 0",
     [GV + "test_a_commit_with_no_sign_off_fails_and_only_that_commit_is_named"]),
    (SIGNOFF, "a usage error exits one", '        print(f"check_signoff: {problem}", file=sys.stderr)\n        return 2', '        print(f"check_signoff: {problem}", file=sys.stderr)\n        return 1',
     [GU + "test_a_bad_call_exits_two_and_says_so_on_the_error_stream_only"]),
    (SIGNOFF, "an unknown commit is judged as an empty pull request", '        print(f"check_signoff: {problem}", file=sys.stderr)\n        return 2', '        print(f"check_signoff: {problem}", file=sys.stderr)\n        return 0',
     [GU + "test_a_bad_call_exits_two_and_says_so_on_the_error_stream_only"]),
    # the scan job's script
    (PRSCAN, "a hit is ignored: the scanner's verdict is dropped", "        return subprocess.run(command, env=clean_env()).returncode", "        return subprocess.run(command, env=clean_env()).returncode * 0",
     [GF + "test_each_kind_of_built_in_hit_planted_in_a_changed_file_fails_the_scan"]),
    (PRSCAN, "commit messages are not scanned", '        texts[f"commit-{sha[:12]}.txt"] = without_named_people(message)', "        pass",
     [GM + "test_each_kind_of_built_in_hit_in_a_commit_message_fails_the_scan"]),
    (PRSCAN, "only the last commit message is scanned", "    for sha, message in commit_messages(directory, base_id, head_id):", "    for sha, message in commit_messages(directory, base_id, head_id)[-1:]:",
     [GM + "test_a_hit_in_any_commit_of_the_pull_request_fails_it_not_only_the_last"]),
    (PRSCAN, "the commits already on the base are scanned", 'f"{base_id}..{head_id}").decode("utf-8", "replace").split("\\0")', 'f"{head_id}").decode("utf-8", "replace").split("\\0")',
     [GM + "test_a_commit_that_was_on_the_base_already_is_not_scanned"]),
    (PRSCAN, "the title is not scanned", '        texts["title.txt"] = title', "        pass", [GT + "test_each_kind_of_built_in_hit_in_the_title_or_the_body_fails_the_scan"]),
    (PRSCAN, "the body is not scanned", '        texts["body.txt"] = body', "        pass", [GT + "test_each_kind_of_built_in_hit_in_the_title_or_the_body_fails_the_scan"]),
    (PRSCAN, "sign-off lines are scanned", r'    return "\n".join(line for line in message.split("\n") if not TRAILER.match(line))', "    return message",
     [GM + "test_the_sign_off_line_of_a_contributor_with_a_real_address_is_not_a_hit"]),
    (PRSCAN, "every line with an address is dropped from a message", "if not TRAILER.match(line))", 'if "@" not in line)',
     [GM + "test_an_address_in_the_body_of_a_message_is_still_a_hit"]),
    (PRSCAN, "a line is dropped when it only starts like a trailer", "if not TRAILER.match(line))",
     'if not line.lower().startswith(("signed-off-by:", "co-authored-by:")))',
     [GM + "test_a_pasted_trailer_with_more_on_the_line_is_still_scanned_and_a_whole_trailer_is_not"]),
    (PRSCAN, "a deleted file is read", '"--diff-filter=ACMRT"', '"--diff-filter=ACDMRT"', [GF + "test_a_file_the_pull_request_deletes_is_not_scanned"]),
    (PRSCAN, "an ignore rule of the pull request hides a file", '"add", "--force", "--all", "."', '"add", "--all", "."',
     [GF + "test_an_ignore_rule_the_pull_request_adds_does_not_hide_a_file_from_the_scan"]),
    (PRSCAN, "the fixture list is read from the pull request", "    fixture_list = approved_lines(reviewed_list(args.repo, base_id))",
     "    fixture_list = approved_lines(reviewed_list(args.repo, head_id))",
     [GA + "test_an_approved_line_entry_the_pull_request_adds_for_its_own_hit_is_not_honoured"]),
    (PRSCAN, "the fixture list is never read", "        if not fixture_list:", "        if True:",
     [GA + "test_a_line_approved_by_hash_in_the_base_list_passes_and_nothing_else_does"]),
    (PRSCAN, "the entries by path are used again", "    fixture_list = approved_lines(reviewed_list(args.repo, base_id))", "    fixture_list = reviewed_list(args.repo, base_id)",
     [GA + "test_a_path_entry_for_the_email_category_does_not_hide_an_address_the_pull_request_adds"]),
    (PRSCAN, "the whole of a changed file is scanned, not the lines the pull request adds", "        if old_blob != NO_BLOB:", "        if False:",
     [GA + "test_a_second_hit_line_is_reported_once_for_the_added_line_and_not_for_the_old_one"]),
    (PRSCAN, "a binary file that changed is not scanned whole", '    if re.search(rb"^Binary files ", diff, re.MULTILINE):', "    if False:",
     [GA + "test_a_modified_binary_file_is_still_scanned_whole"]),
    (PRSCAN, "a hunk of one line adds no line", "(1 if hunk.group(2) is None else int(hunk.group(2)))", "(0 if hunk.group(2) is None else int(hunk.group(2)))",
     [GA + "test_a_path_entry_for_the_email_category_does_not_hide_an_address_the_pull_request_adds"]),
    (PRSCAN, "a changed file in the folder of the texts is accepted", "        if path == TEXT_DIR or path.startswith(TEXT_DIR + \"/\"):", "        if False:",
     [GP + "test_a_changed_file_at_the_place_the_commit_texts_are_read_from_is_refused"]),
    (PRSCAN, "--allow-email is not passed on", '            command += ["--allow-email", address]', "            pass",
     [GP + "test_the_allow_email_option_lets_the_named_address_through_in_a_file_and_no_other"]),
    (PRSCAN, "a usage error exits one", '        print(f"scan_pull_request: {problem}", file=sys.stderr)\n        return 2', '        print(f"scan_pull_request: {problem}", file=sys.stderr)\n        return 1',
     [GP + "test_a_bad_call_exits_two"]),
    # the owner account and the patterns file
    (GUARD_GIT, "an account name that is not one is accepted", "    if not LOGIN.fullmatch(login):", "    if False:",
     [GO2 + "test_a_login_that_is_not_an_account_name_is_a_usage_error", GOA + "test_a_login_that_is_not_an_account_name_is_a_usage_error"]),
    (GUARD_GIT, "a login that only ends like the owner's counts", 'return [login.lower() + host, "*+" + login.lower() + host]', 'return [login.lower() + host, "*" + login.lower() + host]',
     [GO2 + "test_the_same_commit_fails_without_the_login_and_a_commit_by_another_account_fails_with_it"]),
    (GUARD_GIT, "the address without a number is not the owner's", 'return [login.lower() + host, "*+" + login.lower() + host]', 'return ["*+" + login.lower() + host]',
     [GO2 + "test_an_unsigned_commit_by_the_private_address_of_the_named_account_passes_in_either_shape"]),
    (SIGNOFF, "the owner login is never applied", "if commit.email.casefold() in owners or any(fnmatch.fnmatchcase(commit.email.casefold(), glob) for glob in globs):",
     "if commit.email.casefold() in owners:", [GO2 + "test_an_unsigned_commit_by_the_private_address_of_the_named_account_passes_in_either_shape"]),
    (SIGNOFF, "the owner login exempts every commit", "if commit.email.casefold() in owners or any(fnmatch.fnmatchcase(commit.email.casefold(), glob) for glob in globs):",
     "if commit.email.casefold() in owners or globs:", [GO2 + "test_the_same_commit_fails_without_the_login_and_a_commit_by_another_account_fails_with_it"]),
    (PRSCAN, "the owner login is not passed to the scanner", "for address in args.allow_email + [glob for login in args.owner_login for glob in owner_noreply_globs(login)]:",
     "for address in args.allow_email:", [GOA + "test_the_private_address_of_the_named_account_is_let_through_in_either_shape_and_nobody_elses"]),
    (PRSCAN, "the patterns file is not passed to the scanner", '            command += ["--patterns-file", args.patterns_file]', "            pass",
     [GPT + "test_with_a_patterns_file_each_naming_shape_is_found_in_a_file_a_message_the_title_and_the_body"]),
    (PRSCAN, "a patterns file inside the repository is accepted", "    if real == top or real.startswith(top + os.sep):", "    if False:",
     [GPT + "test_a_patterns_file_inside_the_repository_is_refused"]),
    # the workflow
    (GUARD_YML, "the permissions are widened", "permissions:\n  contents: read\n", "permissions:\n  contents: write\n",
     [GW + "test_it_can_only_read_the_repository_and_no_job_widens_that"]),
    (GUARD_YML, "a pull request target is added", "on:\n  pull_request:\n", "on:\n  pull_request_target:\n  pull_request:\n",
     [GW + "test_it_runs_on_pull_requests_only_and_again_when_the_title_or_body_change"]),
    (GUARD_YML, "an edit of the title no longer runs it", "types: [opened, synchronize, reopened, edited]", "types: [opened, synchronize, reopened]",
     [GW + "test_it_runs_on_pull_requests_only_and_again_when_the_title_or_body_change"]),
    (GUARD_YML, "the runner moves to another image", "    runs-on: ubuntu-24.04\n    timeout-minutes: 15\n", "    runs-on: ubuntu-latest\n    timeout-minutes: 15\n",
     [GW + "test_every_job_runs_on_the_pinned_linux_image_with_a_time_limit"]),
    (GUARD_YML, "the minimum Python is dropped", 'python-version: "3.10"\n      - name: Scan the pull request', 'python-version: "3.x"\n      - name: Scan the pull request',
     [GW + "test_every_job_runs_on_the_minimum_supported_python"]),
    (GUARD_YML, "the scan checkout has too little history", "          fetch-depth: 0\n          persist-credentials: false\n      - uses: actions/setup-python@a26af69be951a213d495a4c3e4e4022e16d87065 # v5.6.0\n        with:\n          python-version: \"3.10\"\n      - name: Scan the pull request",
     "          fetch-depth: 1\n          persist-credentials: false\n      - uses: actions/setup-python@a26af69be951a213d495a4c3e4e4022e16d87065 # v5.6.0\n        with:\n          python-version: \"3.10\"\n      - name: Scan the pull request",
     [GW + "test_every_checkout_has_the_history_it_needs_and_leaves_no_token_behind"]),
    (GUARD_YML, "the sign-off checkout keeps a token", "          persist-credentials: false\n      - uses: actions/setup-python@a26af69be951a213d495a4c3e4e4022e16d87065 # v5.6.0\n        with:\n          python-version: \"3.10\"\n      - name: Check the sign-offs",
     "          persist-credentials: true\n      - uses: actions/setup-python@a26af69be951a213d495a4c3e4e4022e16d87065 # v5.6.0\n        with:\n          python-version: \"3.10\"\n      - name: Check the sign-offs",
     [GW + "test_every_checkout_has_the_history_it_needs_and_leaves_no_token_behind"]),
    (GUARD_YML, "a hit is ignored by the scan job", '--owner-login "$OWNER_LOGIN"\n  sign-off:', '--owner-login "$OWNER_LOGIN" || true\n  sign-off:',
     [GJ + "test_the_scan_job_passes_a_clean_pull_request_and_stops_one_with_a_planted_hit"]),
    (GUARD_YML, "a missing sign-off is ignored by the sign-off job", 'check_signoff.py --base "$BASE_SHA" --head "$HEAD_SHA" --owner-login "$OWNER_LOGIN"\n',
     'check_signoff.py --base "$BASE_SHA" --head "$HEAD_SHA" --owner-login "$OWNER_LOGIN" || true\n',
     [GJ + "test_the_sign_off_job_passes_a_signed_commit_and_stops_an_unsigned_one"]),
    (GUARD_YML, "the sign-off job exempts another account", 'check_signoff.py --base "$BASE_SHA" --head "$HEAD_SHA" --owner-login "$OWNER_LOGIN"\n',
     'check_signoff.py --base "$BASE_SHA" --head "$HEAD_SHA" --owner-login "someone-else"\n',
     [GJ + "test_the_sign_off_job_lets_the_private_address_of_the_repository_owner_through_unsigned_and_nobody_else"]),
    (GUARD_YML, "the scan job lets another account's address through", 'scan_pull_request.py --base "$BASE_SHA" --head "$HEAD_SHA" --owner-login "$OWNER_LOGIN"\n',
     'scan_pull_request.py --base "$BASE_SHA" --head "$HEAD_SHA" --owner-login "someone-else"\n',
     [GJ + "test_the_scan_job_lets_the_private_address_of_the_repository_owner_through_in_a_changed_file_and_no_other"]),
    (GUARD_YML, "the owner is whoever acted, not the account that owns the repository", "          OWNER_LOGIN: ${{ github.repository_owner }}\n        run: python3 scripts/check_signoff.py",
     "          OWNER_LOGIN: ${{ github.actor }}\n        run: python3 scripts/check_signoff.py",
     [GW + "test_the_pull_request_values_reach_the_scripts_through_the_environment", GJ + "test_the_sign_off_job_passes_a_signed_commit_and_stops_an_unsigned_one"]),
    (GUARD_YML, "the title is not passed to the scan", "          PR_TITLE: ${{ github.event.pull_request.title }}\n", "",
     [GJ + "test_the_scan_job_reads_the_title_and_the_body_of_the_pull_request"]),
    (GUARD_YML, "the body is not passed to the scan", "          PR_BODY: ${{ github.event.pull_request.body }}\n", "",
     [GJ + "test_the_scan_job_reads_the_title_and_the_body_of_the_pull_request"]),
    (GUARD_YML, "the scan job is given the private patterns file", '--owner-login "$OWNER_LOGIN"\n  sign-off:', '--owner-login "$OWNER_LOGIN" --patterns-file /elsewhere/patterns.txt\n  sign-off:',
     [GW + "test_the_jobs_run_the_two_guard_scripts_and_use_no_private_patterns_file"]),
]


def run_tests(project: Path, ids: List[str]) -> Tuple[bool, str]:
    done = subprocess.run([sys.executable, "-B", "-m", "unittest", *ids], cwd=project / "tests", capture_output=True, text=True)
    return done.returncode == 0, done.stderr


class ReleaseMutants(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.scratch = tempfile.TemporaryDirectory()
        cls.project = Path(cls.scratch.name) / "project"
        shutil.copytree(ROOT, cls.project, ignore=shutil.ignore_patterns(".git", "__pycache__", ".ruff_cache"))

    @classmethod
    def tearDownClass(cls):
        cls.scratch.cleanup()

    def killed(self, mutants: List[Mutant]) -> None:
        for relative, what, old, new, ids in mutants:
            with self.subTest(f"{relative}: {what}"):
                path = self.project / relative
                original = path.read_text(encoding="utf-8")
                self.assertEqual(original.count(old), 1, "the mutant must change exactly one place")
                path.write_text(original.replace(old, new), encoding="utf-8")
                try:
                    passed, output = run_tests(self.project, ids)
                    self.assertFalse(passed, "survived: " + ", ".join(ids))
                    for broken in ("SyntaxError", "IndentationError", "ImportError", "ModuleNotFoundError"):
                        self.assertNotIn(broken, output, "the edit broke the file; that is not a kill")
                finally:
                    path.write_text(original, encoding="utf-8")

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    @mutantgate.full_only
    def test_with_no_edit_the_named_tests_pass_through_the_copy(self):
        for group in (SCANNER, BUILDER, WORKFLOWS, GUARD):
            ids = sorted({i for *_, tests in group for i in tests})
            with self.subTest(ids[0]):
                self.assertTrue(run_tests(self.project, ids)[0])

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    @mutantgate.full_only
    def test_every_scanner_mutant_is_killed(self):
        self.killed(SCANNER)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    @mutantgate.full_only
    def test_every_builder_mutant_is_killed(self):
        self.killed(BUILDER)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    @mutantgate.full_only
    def test_every_workflow_mutant_is_killed(self):
        self.killed(WORKFLOWS)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    @mutantgate.full_only
    def test_every_guard_mutant_is_killed(self):
        self.killed(GUARD)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_control_one_mutant_is_killed_by_its_named_tests_and_they_pass_without_the_edit(self):
        relative, _, old, new, ids = SCANNER[0]
        mutantgate.control(self, self.project / relative, old, new, lambda: run_tests(self.project, ids)[0])


if __name__ == "__main__":
    unittest.main()
