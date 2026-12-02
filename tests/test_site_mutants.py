"""Weaken the site generator, its output and its configuration on purpose, and show the tests notice.

Each mutant is a one-place edit of a file in a throwaway copy of the whole project. The tests named for it run against
the copy, and a mutant is killed when one of them fails. A control run with no edit must pass first, so a kill is never
the harness breaking. A mutant names the test that is meant to kill it, so a kill says which test did the work.

Not listed, because they change nothing a caller can see: sorting the files before they are written (the bytes are the
same in any order; the sorted listing the build prints, the sorted reports and the byte-for-byte comparison have their
own mutants), and the generator's second refusal of a nested list (the line check that comes next refuses the same
line, with another message).
A mutant counts as killed only when a test fails, not when the edit breaks the file: a syntax or import error is refused.
"""
# Assisted-by: Claude Code (agent worker), approved by the project owner
from __future__ import annotations

import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from typing import List, Tuple

from helpers import ROOT
import mutantgate

GEN = "scripts/build_site.py"
TOML = "netlify.toml"
MAKE = "Makefile"
IGNORE = ".gitignore"
B = "test_site.Build."
C = "test_site.CheckMode."
P = "test_site.Pages."
R = "test_site_hostile.Refusals."
O = "test_site_hostile.OutputCheck."
N = "test_site_config.Netlify."
S = "test_site_config.Stylesheet."
T = "test_site_config.Targets."
CT = "test_site.Counter."
FT = "test_site.Footer."
FR = "test_site.Freshness."
AE = "test_site_hostile.ApprovedExceptions."
HL = "test_docs_links.HtmlPages."
LINKS_PY = "scripts/check_links.py"

# (file, what the weakening is, the text in it, its replacement, the tests that must notice)
Mutant = Tuple[str, str, str, str, List[str]]
OUTPUT: List[Mutant] = [
    (GEN, "an unlisted file is published", '    "assets/how-it-works.svg": "assets/how-it-works.svg",',
     '    "assets/how-it-works.svg": "assets/how-it-works.svg",\n    "assets/copy.svg": "assets/brand/mark.svg",',
     [B + "test_it_publishes_exactly_the_eleven_files_of_the_plan_and_nothing_else"]),
    (GEN, "a private script is published", '    "assets/how-it-works.svg": "assets/how-it-works.svg",',
     '    "assets/how-it-works.svg": "assets/how-it-works.svg",\n    "assets/scan.txt": "scripts/release_scan.py",',
     [B + "test_it_publishes_exactly_the_eleven_files_of_the_plan_and_nothing_else"]),
    (GEN, "a brand file is changed on its way into the site", "        return (ROOT / ASSETS[published]).read_bytes()",
     '        return (ROOT / ASSETS[published]).read_bytes() + b" "',
     [B + "test_the_brand_files_are_copied_byte_for_byte_from_their_sources"]),
    (GEN, "the listing is not in sorted order", '    print(f"site: wrote {len(files)} files to {directory}")\n    for name in sorted(files):',
     '    print(f"site: wrote {len(files)} files to {directory}")\n    for name in files:',
     [B + "test_it_lists_what_it_wrote_in_sorted_order"]),
    (GEN, "the report of unlisted files is not in sorted order", "for entry in sorted(os.scandir(current), key=lambda e: e.name):",
     "for entry in os.scandir(current):",
     [C + "test_a_file_that_is_not_on_the_list_is_reported_wherever_it_is"]),
    (GEN, "an asset link loses its leading slash", 'BY_SOURCE = {source: "/" + published for', "BY_SOURCE = {source: published for",
     [P + "test_every_internal_link_and_asset_reference_resolves_to_a_published_file"]),
    (GEN, "a repository link points at the wrong folder", 'return f"{settings().repo}/blob/main/{target}"',
     'return f"{settings().repo}/blob/main/docs/{target}"',
     [P + "test_the_links_in_the_text_are_the_readmes_with_files_pointing_at_the_repository"]),
    (GEN, "the diagram's alt text is dropped", 'alt="{attr(alt)}" width="{width}" height="{height}"></figure>',
     'alt="" width="{width}" height="{height}"></figure>', [P + "test_every_image_has_alt_text_and_the_size_of_its_file"]),
    (GEN, "the wordmark's alt text is dropped", "f'<img src=\"/assets/wordmark.svg\" alt=\"{attr(alt)}\" width=",
     "f'<img src=\"/assets/wordmark.svg\" alt=\"\" width=", [P + "test_the_home_page_has_the_structure_a_page_needs"]),
    (GEN, "the page has no language", "'<html lang=\"en\">'", "'<html>'", [P + "test_the_home_page_has_the_structure_a_page_needs"]),
    (GEN, "the not-found page has two headings", '"<h1>That page does not exist.</h1>"', '"<h1>That page does not exist.</h1><h1>x</h1>"',
     [P + "test_the_not_found_page_is_small_and_tells_search_engines_to_skip_it"]),
    (GEN, "the not-found page can be indexed", """['<meta name="robots" content="noindex">']""", "[]",
     [P + "test_the_not_found_page_is_small_and_tells_search_engines_to_skip_it"]),
    (GEN, "robots.txt blocks every crawler", "Allow: /\\nSitemap", "Disallow: /\\nSitemap",
     [P + "test_robots_and_sitemap_name_the_one_address_the_pages_name"]),
    (GEN, "the sitemap names another page", "<loc>{settings().origin}/</loc>", "<loc>{settings().origin}/404.html</loc>",
     [P + "test_robots_and_sitemap_name_the_one_address_the_pages_name"]),
    (GEN, "a section's text is dropped", '                parts.append(f"<p>{render_inline(src, 0, len(src.text), anchors)}</p>")',
     '                parts.append("<p></p>")', [P + "test_the_page_says_what_the_readme_says_and_nothing_else"]),
    (GEN, "a code block is not copied verbatim", "<code>{escape(block.data)}</code>", "<code>{escape(block.data.strip())}</code>",
     [R + "test_a_code_block_keeps_its_indentation_and_trailing_spaces"]),
    (GEN, "the preview image tag names another file", 'image = cfg.origin + "/assets/social-preview.png"',
     'image = cfg.origin + "/assets/mark.png"', [P + "test_the_link_card_tags_point_at_the_preview_image_and_the_canonical_address"]),
    (GEN, "a date is written into the sitemap", """<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\\n'""",
     """<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\\n<!-- 2026-01-01 -->\\n'""",
     [P + "test_the_generated_files_end_with_one_newline_use_lf_and_carry_no_date"]),
]
CHECKS: List[Mutant] = [
    (GEN, "a changed file passes the check", "        elif path.read_bytes() != files[name]:", "        elif False:",
     [C + "test_a_changed_file_is_reported_and_left_as_it_was"]),
    (GEN, "a missing file passes the check", '            differences.append(f"  missing: {name}")', "            pass",
     [C + "test_a_missing_file_is_reported"]),
    (GEN, "an unlisted file passes the check", '    differences += [f"  unlisted: {name}" for name in present if name not in files]',
     "    pass", [C + "test_a_file_that_is_not_on_the_list_is_reported_wherever_it_is"]),
    (GEN, "the check creates the folder", "    present = folder_files(directory)\n    differences = []",
     "    directory.mkdir(parents=True, exist_ok=True)\n    present = folder_files(directory)\n    differences = []",
     [C + "test_a_missing_site_folder_fails_the_check_and_is_not_created"]),
    (GEN, "a build writes into a folder with an unlisted file", "    if unlisted:\n        print(", "    if False:\n        print(",
     [C + "test_a_build_into_a_folder_with_an_unlisted_file_refuses_and_writes_nothing"]),
    (GEN, "the check is not run on the output", "        problems = check_output(files)", "        problems = []",
     [R + "test_a_forbidden_string_never_reaches_the_output_wherever_the_readme_puts_it"]),
    (GEN, "home folders are not looked for", 'if p.name != "email"]', 'if p.name not in ("email", "unix-home")]',
     [R + "test_a_forbidden_string_never_reaches_the_output_wherever_the_readme_puts_it"]),
    (GEN, "temporary folders are not looked for", 'if p.name != "email"]', 'if p.name not in ("email", "temp-folder")]',
     [R + "test_a_forbidden_string_never_reaches_the_output_wherever_the_readme_puts_it"]),
    (GEN, "email addresses are not looked for", '            if re.search(r"[A-Za-z0-9]", local) and not', "            if False and not",
     [R + "test_a_forbidden_string_never_reaches_the_output_wherever_the_readme_puts_it"]),
    (GEN, "a diff marker is taken for an email address", '            if re.search(r"[A-Za-z0-9]", local) and not',
     "            if True and not", [R + "test_the_sample_diff_markers_in_the_readme_are_not_taken_for_an_email_address"]),
    (GEN, "a reserved example address is refused", " and not release_scan.RESERVED_DOMAIN.fullmatch(domain):", ":",
     [R + "test_an_address_on_a_reserved_example_domain_is_allowed"]),
    (GEN, "an image file is searched as text only", "        hits = matcher.in_text(text) if text is not None else matcher.in_bytes(data)",
     "        hits = matcher.in_text(text) if text is not None else []",
     [O + "test_a_private_shape_in_any_published_file_is_refused_without_printing_it"]),
    (GEN, "a problem repeats what it found", 'problems.append(f"{name}: {pattern.category} found (id {ident}, ',
     'problems.append(f"{name}: {pattern.category} found {text} (id {ident}, ',
     [O + "test_a_private_shape_in_any_published_file_is_refused_without_printing_it"]),
    (GEN, "a script is allowed in a page", "            return self.check_script(attrs, values)", "            return",
     [O + "test_html_that_can_run_code_or_load_from_elsewhere_is_refused"]),
    (GEN, "an inline style is allowed in a page", 'if key == "style" or key.startswith("on"):', 'if key.startswith("on"):',
     [O + "test_html_that_can_run_code_or_load_from_elsewhere_is_refused"]),
    (GEN, "an event handler is allowed in a page", 'if key == "style" or key.startswith("on"):', 'if key == "style":',
     [O + "test_html_that_can_run_code_or_load_from_elsewhere_is_refused"]),
    (GEN, "an address on another site is allowed", '    return "an address that is neither a file of the site nor the repository\'s"',
     "    return None", [O + "test_html_that_can_run_code_or_load_from_elsewhere_is_refused"]),
    (GEN, "a lookalike of the repository address is allowed", "    if value == cfg.repo or value.startswith(cfg.repo + \"/\"):",
     "    if value.startswith(cfg.repo):", [O + "test_html_that_can_run_code_or_load_from_elsewhere_is_refused"]),
    (GEN, "a link to an unpublished file is allowed", '    return None if target in names else "points at a file that is not published"',
     "    return None", [O + "test_html_that_can_run_code_or_load_from_elsewhere_is_refused"]),
    (GEN, "a javascript address in running text is allowed", '        if re.search(r"javascript:", text, re.IGNORECASE):',
     "        if False:", [O + "test_html_that_can_run_code_or_load_from_elsewhere_is_refused"]),
    (GEN, "an address in the repository is refused", "    if value == cfg.repo or value.startswith(cfg.repo + \"/\"):\n        return None",
     "    if False:\n        return None", [O + "test_an_address_in_the_repository_or_the_site_is_not_a_problem"]),
    (GEN, "a stylesheet may import another", '(r"@import", "an @import"), (r"@font-face"', '(r"@imp0rt", "an @import"), (r"@font-face"',
     [O + "test_a_stylesheet_may_not_import_load_a_font_or_name_a_url"]),
    (GEN, "an image file may carry a script", '(r"<script", "a script"), (r"<foreignObject"', '(r"<scr1pt", "a script"), (r"<foreignObject"',
     [O + "test_an_image_file_may_not_carry_a_script_or_a_link_out"]),
    (GEN, "an image file may link out", '(r"""href\\s*=\\s*["\'](?!#)""", "a link out"),', "",
     [O + "test_an_image_file_may_not_carry_a_script_or_a_link_out"]),
    (GEN, "an unlisted file is not noticed by the output check", '    problems = [f"{name}: not on the list of published files" for name in sorted(names - set(PUBLISHED))]',
     "    problems = []", [O + "test_a_file_that_is_not_on_the_list_or_a_missing_one_is_a_problem"]),
]
README_PARSER: List[Mutant] = [
    (GEN, "raw HTML in a sentence is accepted", 'r"[*\\[\\]<>\\\\`\\t]"', 'r"[*\\[\\]\\\\`\\t]"',
     [R + "test_a_construct_it_cannot_render_stops_the_build_at_its_line_and_writes_nothing"]),
    (GEN, "emphasis is accepted", 'r"[*\\[\\]<>\\\\`\\t]"', 'r"[\\[\\]<>\\\\`\\t]"',
     [R + "test_a_construct_it_cannot_render_stops_the_build_at_its_line_and_writes_nothing"]),
    (GEN, "an HTML entity is accepted", '(re.compile(r"&#?\\w+;"), "an HTML entity"),', "",
     [R + "test_a_construct_it_cannot_render_stops_the_build_at_its_line_and_writes_nothing"]),
    (GEN, "a bare address is accepted", '(re.compile(r"://"), "a bare address (write it as a link or in a code span)"),', "",
     [R + "test_a_construct_it_cannot_render_stops_the_build_at_its_line_and_writes_nothing"]),
    (GEN, "a table is accepted", '(re.compile(r"^\\|"), "a table"),', "",
     [R + "test_a_construct_it_cannot_render_stops_the_build_at_its_line_and_writes_nothing"]),
    (GEN, "a hard line break is accepted", "    if text != text.rstrip():\n        return \"trailing spaces (a hard line break)\"", "    if False:\n        return None",
     [R + "test_a_construct_it_cannot_render_stops_the_build_at_its_line_and_writes_nothing"]),
    (GEN, "a code fence that never closes is accepted", "            if i == count:\n                raise", "            if False:\n                raise",
     [R + "test_a_construct_it_cannot_render_stops_the_build_at_its_line_and_writes_nothing"]),
    (GEN, "a link to any file is carried", "    if re.fullmatch(LINK_FILE.pattern % re.escape(settings().name), target):", "    if True:",
     [R + "test_a_construct_it_cannot_render_stops_the_build_at_its_line_and_writes_nothing"]),
    (GEN, "a link to a heading that does not exist is carried", "        return target if target[1:] in anchors else None", "        return target",
     [R + "test_a_construct_it_cannot_render_stops_the_build_at_its_line_and_writes_nothing"]),
    (GEN, "an image with no alt text is accepted", "                if not alt.strip():", "                if False:",
     [R + "test_a_construct_it_cannot_render_stops_the_build_at_its_line_and_writes_nothing"]),
    (GEN, "an image the site does not publish is accepted", "                if target not in BY_SOURCE:", "                if False:",
     [R + "test_a_construct_it_cannot_render_stops_the_build_at_its_line_and_writes_nothing"]),
    (GEN, "an image inside a sentence is accepted", '            if found.group(3):\n                raise src.fail(found.start(), "an image inside',
     '            if False:\n                raise src.fail(found.start(), "an image inside',
     [R + "test_a_construct_it_cannot_render_stops_the_build_at_its_line_and_writes_nothing"]),
    (GEN, "a second heading with the same anchor is accepted", "    if len(anchors) != len(sections):", "    if False:",
     [R + "test_a_second_heading_with_the_same_name_is_refused"]),
    (GEN, "a lone carriage return is accepted", '    if "\\r" in text:', "    if False:",
     [R + "test_a_carriage_return_inside_a_line_is_refused"]),
    (GEN, "Windows line endings are refused", '    text = text.replace("\\r\\n", "\\n")\n', "",
     [B + "test_a_readme_with_windows_line_endings_gives_the_same_site"]),
    (GEN, "the install address is not compared", "    check_install_address(text)\n    return page", "    return page",
     [R + "test_a_readme_that_has_lost_its_header_block_or_changed_the_install_address_is_refused"]),
    (GEN, "any header block is accepted", "    if len(blocks) != len(expected) or not all(", "    if False and not all(",
     [R + "test_a_readme_that_has_lost_its_header_block_or_changed_the_install_address_is_refused"]),
    (GEN, "another name in the header is accepted", '    if name != settings().name:', "    if False:",
     [R + "test_a_readme_that_has_lost_its_header_block_or_changed_the_install_address_is_refused"]),
]
CONFIG: List[Mutant] = [
    (TOML, "a security header is dropped", '    X-Frame-Options = "DENY"\n', "",
     [N + "test_every_path_gets_the_security_headers_of_the_plan"]),
    (TOML, "the content type is not pinned", '    X-Content-Type-Options = "nosniff"\n', "",
     [N + "test_every_path_gets_the_security_headers_of_the_plan"]),
    (TOML, "the transport header preloads", "includeSubDomains\"", 'includeSubDomains; preload"',
     [N + "test_every_path_gets_the_security_headers_of_the_plan"]),
    (TOML, "the policy allows inline styles", "style-src 'self';", "style-src 'self' 'unsafe-inline';",
     [N + "test_the_content_security_policy_is_the_plans_and_allows_no_inline_code"]),
    (TOML, "the policy allows scripts from the site as well", "script-src https://cloud.umami.is;", "script-src 'self' https://cloud.umami.is;",
     [N + "test_the_content_security_policy_is_the_plans_and_allows_no_inline_code"]),
    (TOML, "the counter's script host is dropped from the policy", "script-src https://cloud.umami.is; ", "",
     [N + "test_the_content_security_policy_is_the_plans_and_allows_no_inline_code"]),
    (TOML, "the counter's connection host is dropped from the policy", "connect-src https://gateway.umami.is; ", "",
     [N + "test_the_content_security_policy_is_the_plans_and_allows_no_inline_code"]),
    (TOML, "the policy lets the page connect anywhere", "connect-src https://gateway.umami.is;", "connect-src *;",
     [N + "test_the_content_security_policy_is_the_plans_and_allows_no_inline_code"]),
    (TOML, "the policy lets any https script load", "script-src https://cloud.umami.is;", "script-src https://cloud.umami.is https:;",
     [N + "test_the_content_security_policy_is_the_plans_and_allows_no_inline_code"]),
    (TOML, "the policy allows inline scripts", "script-src https://cloud.umami.is;", "script-src 'unsafe-inline' https://cloud.umami.is;",
     [N + "test_the_content_security_policy_is_the_plans_and_allows_no_inline_code"]),
    (TOML, "the policy names the counter's host with a typo", "script-src https://cloud.umami.is;", "script-src https://cloud.umami.io;",
     [N + "test_a_real_toml_parser_reads_the_same_file_and_gives_the_expected_header_set"]),
    (TOML, "the policy lets every kind of file load from the site", "default-src 'none';", "default-src 'self';",
     [N + "test_the_content_security_policy_is_the_plans_and_allows_no_inline_code"]),
    (TOML, "the whole repository is published", '  publish = "site"', '  publish = "."',
     [N + "test_it_publishes_the_site_folder_with_no_build_command_and_a_scoped_ignore_line"]),
    (TOML, "a build command is added", '  publish = "site"\n', '  publish = "site"\n  command = "make site"\n',
     [N + "test_it_publishes_the_site_folder_with_no_build_command_and_a_scoped_ignore_line"]),
    (TOML, "every change deploys", "-- site netlify.toml", "-- .",
     [N + "test_the_ignore_command_skips_docs_only_changes_and_builds_for_site_or_config_changes_and_when_the_cached_ref_is_empty_or_equal"]),
    (TOML, "every path is sent to the home page", '[[headers]]\n  for = "/*"\n',
     '[[redirects]]\n  from = "/*"\n  to = "/index.html"\n  status = 200\n\n[[headers]]\n  for = "/*"\n',
     [N + "test_it_holds_only_the_build_and_the_header_rules_and_no_redirect"]),
    (TOML, "images are cached for a year", "public, max-age=3600", "public, max-age=31536000",
     [N + "test_pages_and_the_stylesheet_revalidate_and_images_cache_for_an_hour"]),
    (TOML, "the stylesheet is cached without revalidation", '  for = "/style.css"\n  [headers.values]\n    Cache-Control = "public, max-age=0, must-revalidate"',
     '  for = "/style.css"\n  [headers.values]\n    Cache-Control = "public, max-age=3600"',
     [N + "test_pages_and_the_stylesheet_revalidate_and_images_cache_for_an_hour"]),
    (GEN, "the text colour fails contrast on the page", "  --fg: #14212B;", "  --fg: #A9B8C4;",
     [S + "test_every_text_colour_reaches_4_5_to_1_on_its_background_in_light_and_in_dark"]),
    (GEN, "the dark accent fails contrast", "    --accent: #5EEAD4;", "    --accent: #3A4C59;",
     [S + "test_every_text_colour_reaches_4_5_to_1_on_its_background_in_light_and_in_dark"]),
    (GEN, "a ninth colour is added", "  --line: #D3DAE0;", "  --line: #D3DAE1;",
     [S + "test_every_colour_is_one_of_the_brand_pages_ten_and_none_is_added"]),
    (GEN, "the dark scheme is dropped", "@media (prefers-color-scheme: dark) {", "@media print {",
     [S + "test_it_follows_the_systems_light_or_dark_setting_through_one_media_query"]),
    (GEN, "the dark page does not match the dark wordmark", "    --bg: #14212B;", "    --bg: #1C2B36;",
     [S + "test_the_light_page_is_the_background_of_the_light_wordmark_and_the_dark_page_the_dark_ones"]),
    (GEN, "another typeface is named", 'font-family: system-ui, -apple-system, "Segoe UI", Roboto, "Helvetica Neue", Arial, sans-serif;',
     'font-family: Georgia, serif;', [S + "test_the_type_is_the_brand_pages_system_stack_and_no_font_is_loaded"]),
    (GEN, "a heavier weight is used", "  font-weight: 400;\n  font-size: 1.0625rem;", "  font-weight: 500;\n  font-size: 1.0625rem;",
     [S + "test_the_type_is_the_brand_pages_system_stack_and_no_font_is_loaded"]),
    (MAKE, "make site-check rebuilds instead of checking", "\tpython3 scripts/build_site.py --check", "\tpython3 scripts/build_site.py",
     [T + "test_make_site_rebuilds_the_folder_and_make_site_check_fails_when_it_is_stale"]),
    (IGNORE, "the folder netlify writes is not ignored", ".netlify\n", "",
     [T + "test_git_ignores_the_folder_netlify_writes_when_a_site_is_linked"]),
]

COUNTER: List[Mutant] = [
    (GEN, "the placeholder emits the script", "    if website:\n        top.insert(", "    if True:\n        top.insert(",
     [CT + "test_with_the_placeholder_the_page_makes_no_counter_request_and_says_it_uses_no_analytics"]),
    (GEN, "the placeholder is read as a website id", "    if UMAMI_WEBSITE_ID == UMAMI_PLACEHOLDER:\n        return None",
     "    if False:\n        return None", [CT + "test_with_the_placeholder_the_page_makes_no_counter_request_and_says_it_uses_no_analytics"]),
    (GEN, "the page says it counts whatever the state", "{PRIVACY_ON if website else PRIVACY_OFF}", "{PRIVACY_OFF}",
     [CT + "test_with_a_website_id_the_page_loads_exactly_one_script_from_the_one_host_and_says_so"]),
    (GEN, "the page says it uses no analytics while it counts", "{PRIVACY_ON if website else PRIVACY_OFF}", "{PRIVACY_ON}",
     [CT + "test_with_the_placeholder_the_page_makes_no_counter_request_and_says_it_uses_no_analytics"]),
    (GEN, "the website id is left out of the tag", 'data-website-id="{website}"', 'data-website-id=""',
     [CT + "test_with_a_website_id_the_page_loads_exactly_one_script_from_the_one_host_and_says_so"]),
    (GEN, "the tag is not deferred", '<script defer src=', '<script src=',
     [CT + "test_with_a_website_id_the_page_loads_exactly_one_script_from_the_one_host_and_says_so"]),
    (GEN, "the script comes from another file", 'UMAMI_SCRIPT = "https://cloud.umami.is/script.js"', 'UMAMI_SCRIPT = "https://cloud.umami.is/other.js"',
     [CT + "test_with_a_website_id_the_page_loads_exactly_one_script_from_the_one_host_and_says_so"]),
    (GEN, "any text is taken for a website id", "    if not UMAMI_ID_SHAPE.fullmatch(UMAMI_WEBSITE_ID):", "    if False:",
     [CT + "test_a_value_that_is_neither_the_placeholder_nor_a_website_id_is_refused_and_nothing_is_written"]),
    (GEN, "an upper-case website id is accepted", "    if not UMAMI_ID_SHAPE.fullmatch(UMAMI_WEBSITE_ID):",
     "    if not re.compile(UMAMI_ID_SHAPE.pattern, re.IGNORECASE).fullmatch(UMAMI_WEBSITE_ID):",
     [CT + "test_a_value_that_is_neither_the_placeholder_nor_a_website_id_is_refused_and_nothing_is_written"]),
    (GEN, "the footer link loses its rel", 'f\'<p><a href="{FOOTER_URL}" rel="noopener">{FOOTER_TEXT}</a></p>\'', 'f\'<p><a href="{FOOTER_URL}">{FOOTER_TEXT}</a></p>\'',
     [FT + "test_the_footer_is_the_approved_line_and_link_in_both_states"]),
    (GEN, "the footer says something else", 'FOOTER_TEXT = "Made by ', 'FOOTER_TEXT = "Visit ',
     [FT + "test_the_footer_is_the_approved_line_and_link_in_both_states"]),
    (GEN, "the footer points at another address", 'FOOTER_URL = f"https://{DOMAIN}/"', 'FOOTER_URL = f"https://www.{DOMAIN}/"',
     [FT + "test_the_footer_is_the_approved_line_and_link_in_both_states"]),
    (GEN, "the footer sits inside the main text", '"</main>", *footer,', '*footer, "</main>",',
     [FT + "test_the_footer_sits_after_the_main_text_and_does_not_change_it"]),
    (GEN, "the freshness check is skipped", "    return check_site(directory, files) if args.check else write_site(directory, files)",
     "    return 0 if args.check else write_site(directory, files)", [FR + "test_an_edited_readme_makes_the_committed_site_stale"]),
    (GEN, "the freshness check ignores the home page", "        elif path.read_bytes() != files[name]:", '        elif name != "index.html" and path.read_bytes() != files[name]:',
     [FR + "test_a_site_built_with_an_id_is_stale_once_the_placeholder_is_back"]),
    (GEN, "the allow list admits a script from any host", "values != shape or not self.in_head", "not self.in_head",
     [AE + "test_with_an_id_set_the_page_must_carry_no_script_but_the_one_exact_tag"]),
    (GEN, "a second counter tag is accepted", "        if self.scripts > 1:", "        if False:",
     [AE + "test_with_an_id_set_the_page_must_carry_no_script_but_the_one_exact_tag"]),
    (GEN, "the counter script may sit in the body", "values != shape or not self.in_head", "values != shape",
     [AE + "test_with_an_id_set_the_page_must_carry_no_script_but_the_one_exact_tag"]),
    (GEN, "a script with a body is accepted", "        if self.in_script and data.strip():", "        if False:",
     [AE + "test_with_an_id_set_the_page_must_carry_no_script_but_the_one_exact_tag"]),
    (GEN, "a second link to the owner's site is accepted", "or not self.in_footer or self.links > 1", "or not self.in_footer",
     [AE + "test_the_approved_link_is_accepted_only_as_the_one_footer_link_in_its_exact_form"]),
    (GEN, "the owner's link is accepted outside the footer", "or not self.in_footer or self.links > 1", "or self.links > 1",
     [AE + "test_the_approved_link_is_accepted_only_as_the_one_footer_link_in_its_exact_form"]),
    (GEN, "the owner's link may carry other attributes", 'or sorted(values) != ["href", "rel"]', "",
     [AE + "test_the_approved_link_is_accepted_only_as_the_one_footer_link_in_its_exact_form"]),
    (GEN, "the owner's link may carry other words", '            if "".join(self.approved_text) != FOOTER_TEXT:', "            if False:",
     [AE + "test_the_approved_link_is_accepted_only_as_the_one_footer_link_in_its_exact_form"]),
    (GEN, "the owner's link is matched by its start", '        if values.get("href") != FOOTER_URL:\n            return False',
     '        if not values.get("href", "").startswith(FOOTER_URL[:-1]):\n            return False',
     [AE + "test_the_approved_link_is_accepted_only_as_the_one_footer_link_in_its_exact_form"]),
    (GEN, "any https address is the owner's link", '        if values.get("href") != FOOTER_URL:\n            return False\n        self.links += 1',
     '        if not values.get("href", "").startswith("https://"):\n            return False\n        self.links += 1',
     [AE + "test_a_second_external_link_is_refused_in_the_footer_in_the_text_and_in_the_head"]),
    (GEN, "a missing footer link is not noticed", "        if self.links == 0:", "        if False:",
     [AE + "test_the_privacy_line_must_match_the_counter_and_the_footer_and_the_script_must_not_be_missing"]),
    (GEN, "a missing counter script is not noticed", "        if self.website is not None and self.scripts == 0:", "        if False:",
     [AE + "test_the_privacy_line_must_match_the_counter_and_the_footer_and_the_script_must_not_be_missing"]),
    (GEN, "the privacy line is not compared", '        if " ".join("".join(self.privacy).split()) != wanted:', "        if False:",
     [AE + "test_the_privacy_line_must_match_the_counter_and_the_footer_and_the_script_must_not_be_missing"]),
]
LINKS: List[Mutant] = [
    (LINKS_PY, "a missing file named by a page passes", "            missing = bool(local) and not (root / local).is_file()", "            missing = False",
     [HL + "test_a_missing_file_a_plain_http_address_and_an_unknown_host_each_fail_with_their_line"]),
    (LINKS_PY, "another host is allowed on a page", 'PAGE_HOSTS = frozenset({"github.com",', 'PAGE_HOSTS = frozenset({"example.org", "github.com",',
     [HL + "test_a_missing_file_a_plain_http_address_and_an_unknown_host_each_fail_with_their_line",
      HL + "test_the_hosts_a_page_may_name_are_exactly_the_hosts_the_listing_prints"]),
    (LINKS_PY, "any subdomain of the owner's site is allowed on a page", "    elif host not in hosts:",
     '    elif host not in hosts and not host.endswith(".wyattbrocato.site"):',
     [HL + "test_a_missing_file_a_plain_http_address_and_an_unknown_host_each_fail_with_their_line"]),
    (LINKS_PY, "a source set is not read", '            elif key == "srcset":', "            elif False:",
     [HL + "test_a_missing_file_a_plain_http_address_and_an_unknown_host_each_fail_with_their_line"]),
    (MAKE, "make links does not read the site page", " docs/TESTING.md site/index.html\n", " docs/TESTING.md\n",
     [HL + "test_the_real_site_page_passes_and_make_links_reads_it"]),
]


def run_tests(project: Path, ids: List[str]) -> Tuple[bool, str]:
    done = subprocess.run([sys.executable, "-B", "-m", "unittest", *ids], cwd=project / "tests", capture_output=True, text=True)
    return done.returncode == 0, done.stderr


class SiteMutants(unittest.TestCase):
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
        for group in (OUTPUT, CHECKS, README_PARSER, CONFIG, COUNTER, LINKS):
            ids = sorted({i for *_, tests in group for i in tests})
            with self.subTest(ids[0]):
                self.assertTrue(run_tests(self.project, ids)[0])

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    @mutantgate.full_only
    def test_every_output_mutant_is_killed(self):
        self.killed(OUTPUT)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    @mutantgate.full_only
    def test_every_check_mutant_is_killed(self):
        self.killed(CHECKS)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    @mutantgate.full_only
    def test_every_readme_parser_mutant_is_killed(self):
        self.killed(README_PARSER)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    @mutantgate.full_only
    def test_every_configuration_mutant_is_killed(self):
        self.killed(CONFIG)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    @mutantgate.full_only
    def test_every_counter_and_footer_mutant_is_killed(self):
        self.killed(COUNTER)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    @mutantgate.full_only
    def test_every_page_link_check_mutant_is_killed(self):
        self.killed(LINKS)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_control_one_mutant_is_killed_by_its_named_tests_and_they_pass_without_the_edit(self):
        relative, _, old, new, ids = OUTPUT[0]
        mutantgate.control(self, self.project / relative, old, new, lambda: run_tests(self.project, ids)[0])


if __name__ == "__main__":
    unittest.main()
