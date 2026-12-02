"""The files around the generator: netlify.toml, the stylesheet's colours, the make targets and the ignore line.

The expected values are written out here from the plan, not read from the files they check.
"""
# Assisted-by: Claude Code (agent worker), approved by the project owner
from __future__ import annotations

import os
import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from helpers import ROOT
from releasekit import clean_env
from sitekit import NETLIFY, SITE, css_blocks, fresh_site, read_toml, run_build
from test_brand_contrast import palette, ratio

CSP = {
    "default-src": ["'none'"], "img-src": ["'self'"], "style-src": ["'self'"], "base-uri": ["'none'"],
    "form-action": ["'none'"], "frame-ancestors": ["'none'"], "object-src": ["'none'"],
    "script-src": ["https://cloud.umami.is"], "connect-src": ["https://gateway.umami.is"],
    "upgrade-insecure-requests": [],
}
SECURITY = {
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "Referrer-Policy": "strict-origin-when-cross-origin",
    "Permissions-Policy": "camera=(), microphone=(), geolocation=(), payment=()",
    "Cross-Origin-Opener-Policy": "same-origin",
    "Strict-Transport-Security": "max-age=31536000; includeSubDomains",
}
REVALIDATE = "public, max-age=0, must-revalidate"
CACHE = {"/*.html": REVALIDATE, "/style.css": REVALIDATE, "/assets/*": "public, max-age=3600"}


def csp_of(headers: dict) -> dict:
    directives = {}
    for part in headers["Content-Security-Policy"].split(";"):
        words = part.split()
        if words:
            directives[words[0]] = words[1:]
    return directives


class Netlify(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.config = read_toml(NETLIFY.read_text(encoding="utf-8"))
        cls.headers = {block["for"]: block["values"] for block in cls.config["headers"]}

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_it_publishes_the_site_folder_with_no_build_command_and_a_scoped_ignore_line(self):
        build = self.config["build"]
        self.assertEqual(build["publish"], "site")
        self.assertEqual(set(build), {"publish", "ignore"})

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_the_ignore_command_skips_docs_only_changes_and_builds_for_site_or_config_changes_and_when_the_cached_ref_is_empty_or_equal(self):
        if shutil.which("git") is None:
            self.skipTest("git is not installed")
        command = self.config["build"]["ignore"]
        with tempfile.TemporaryDirectory() as scratch:
            repo = Path(scratch) / "repo"
            env = clean_env()

            def git(*args):
                return subprocess.run(["git", "-C", str(repo), *args], env=env, capture_output=True, text=True, check=True).stdout.strip()

            def commit(path, text):
                target = repo / path
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_text(text, encoding="utf-8")
                git("add", "-A")
                git("commit", "-q", "-m", f"change {path}")
                return git("rev-parse", "HEAD")

            repo.mkdir()
            git("init", "-q")
            commit("site/index.html", "one\n")
            commit("netlify.toml", "one\n")
            commit("docs/a.md", "one\n")

            def exit_code(old, new):
                return subprocess.run(["sh", "-c", command], cwd=repo, env=clean_env(CACHED_COMMIT_REF=old, COMMIT_REF=new)).returncode

            base = git("rev-parse", "HEAD")
            commit("docs/a.md", "two\n")
            tests = commit("tests/t.py", "two\n")
            self.assertEqual(exit_code(base, tests), 0, "docs and tests alone must skip the build")
            page = commit("site/index.html", "two\n")
            self.assertEqual(exit_code(tests, page), 1, "a change under site/ must build")
            config = commit("netlify.toml", "two\n")
            self.assertEqual(exit_code(page, config), 1, "a change to netlify.toml must build")
            # The first build of a linked repository has no cache: Netlify then sets the cached ref equal to the current one,
            # and a line that read "no difference" there would skip the very first deploy.
            self.assertEqual(exit_code(config, config), 1, "equal refs are a first build with no cache and must build")
            self.assertEqual(exit_code(tests, tests), 1, "equal refs must build even when the commit touched only tests")
            self.assertEqual(exit_code(base, base), 1, "equal refs must build even when the commit touched only docs")
            self.assertEqual(exit_code("", tests), 1, "an empty cached ref is a first build and must build even when the commit touched only tests")
            self.assertEqual(exit_code("", page), 1, "an empty cached ref must build when the commit touched site/")

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_it_holds_only_the_build_and_the_header_rules_and_no_redirect(self):
        self.assertEqual(set(self.config), {"$schema", "build", "headers"})
        self.assertEqual(self.config["$schema"], "https://open-api.netlify.com/netlify.schema.json")
        self.assertEqual(sorted(self.headers), sorted(["/*", *CACHE]))

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_every_path_gets_the_security_headers_of_the_plan(self):
        values = self.headers["/*"]
        for name, wanted in SECURITY.items():
            with self.subTest(name):
                self.assertEqual(values.get(name), wanted)
        self.assertEqual(set(values), {"Content-Security-Policy", *SECURITY})
        self.assertNotIn("preload", values["Strict-Transport-Security"])

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_the_content_security_policy_is_the_plans_and_allows_no_inline_code(self):
        directives = csp_of(self.headers["/*"])
        self.assertEqual(directives, CSP)
        for name in ("script-src", "style-src"):
            effective = directives.get(name, directives["default-src"])
            self.assertFalse({"'unsafe-inline'", "'unsafe-eval'", "data:", "blob:", "*", "http:", "https:"} & set(effective))
            self.assertLessEqual(set(effective), {"'none'", "'self'", "https://cloud.umami.is"})
        self.assertEqual(directives["default-src"], ["'none'"])
        # the counter is the one thing allowed to load or connect: one script host and one connection host, by name
        self.assertEqual(directives["script-src"], ["https://cloud.umami.is"])
        self.assertEqual(directives["connect-src"], ["https://gateway.umami.is"])
        hosts = {word for words in directives.values() for word in words if word.startswith(("http:", "https:", "//", "*"))}
        self.assertEqual(hosts, {"https://cloud.umami.is", "https://gateway.umami.is"})

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_real_toml_parser_reads_the_same_file_and_gives_the_expected_header_set(self):
        try:
            import tomllib
        except ImportError:
            self.skipTest("tomllib needs Python 3.11 or later; CI also runs 3.10")
        parsed = tomllib.loads(NETLIFY.read_text(encoding="utf-8"))
        self.assertEqual(parsed, self.config, "the small reader in sitekit must agree with a real parser")
        by_path = {block["for"]: block["values"] for block in parsed["headers"]}
        self.assertEqual(set(by_path), {"/*", *CACHE})
        values = dict(by_path["/*"])
        self.assertEqual(csp_of(values), CSP)
        del values["Content-Security-Policy"]
        self.assertEqual(values, SECURITY)
        for path, wanted in CACHE.items():
            self.assertEqual(by_path[path], {"Cache-Control": wanted})
        self.assertEqual(parsed["build"]["publish"], "site")
        self.assertNotIn("command", parsed["build"])

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_pages_and_the_stylesheet_revalidate_and_images_cache_for_an_hour(self):
        for path, wanted in CACHE.items():
            with self.subTest(path):
                self.assertEqual(self.headers[path], {"Cache-Control": wanted})

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_the_reader_refuses_what_it_does_not_know(self):
        with self.assertRaises(ValueError):
            read_toml('[[redirects]]\n  from = "/a"\n  status = 200\n')
        with self.assertRaises(ValueError):
            read_toml("[build]\n  publish = 3\n")


class Stylesheet(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.text = (fresh_site() / "style.css").read_text(encoding="utf-8")
        cls.rules = css_blocks(cls.text)
        cls.palette = set(palette().values())

    def variables(self, dark: bool) -> dict:
        found = {}
        for media, selector, declarations in self.rules:
            if selector == ":root" and (media is not None) == dark:
                found.update({name: value for name, value in declarations.items() if name.startswith("--")})
        return found

    def resolve(self, value: str, dark: bool) -> str:
        scope = {**self.variables(False), **(self.variables(True) if dark else {})}
        return re.sub(r"var\((--[\w-]+)\)", lambda m: scope[m.group(1)], value).strip()

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_it_follows_the_systems_light_or_dark_setting_through_one_media_query(self):
        medias = {media for media, _, _ in self.rules if media}
        self.assertEqual(medias, {"@media (prefers-color-scheme: dark)"})
        self.assertEqual(set(self.variables(False)), set(self.variables(True)))
        self.assertIn("light dark", [d.get("color-scheme") for m, s, d in self.rules if s == ":root"])

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_every_colour_is_one_of_the_brand_pages_ten_and_none_is_added(self):
        hexes = {value.upper() for value in re.findall(r"#[0-9A-Fa-f]{3,8}\b", self.text)}
        self.assertTrue(hexes)
        self.assertLessEqual(hexes, self.palette)
        self.assertNotRegex(self.text, r"\b(rgb|rgba|hsl|hsla|color-mix|oklch)\(")
        for dark in (False, True):
            for media, selector, declarations in self.rules:
                for prop in ("color", "background", "background-color", "border-color"):
                    if prop in declarations and not declarations[prop].startswith(("transparent", "inherit", "currentcolor")):
                        self.assertIn(self.resolve(declarations[prop], dark).upper(), self.palette, (selector, prop))

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_every_text_colour_reaches_4_5_to_1_on_its_background_in_light_and_in_dark(self):
        checked = 0
        for dark in (False, True):
            body = next(d for m, s, d in self.rules if s == "body")
            for media, selector, declarations in self.rules:
                if "color" not in declarations or selector == ":root":
                    continue
                background = declarations.get("background") or declarations.get("background-color") or body["background"]
                foreground = self.resolve(declarations["color"], dark)
                paper = self.resolve(background, dark)
                with self.subTest(selector=selector, dark=dark):
                    self.assertGreaterEqual(ratio(foreground, paper), 4.5, (foreground, paper))
                checked += 1
        self.assertGreaterEqual(checked, 6)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_the_light_page_is_the_background_of_the_light_wordmark_and_the_dark_page_the_dark_ones(self):
        body = next(d for m, s, d in self.rules if s == "body")
        for name, dark in (("wordmark.svg", False), ("wordmark-dark.svg", True)):
            fill = re.search(r'<rect width="\d+" height="\d+" fill="(#[0-9A-F]{6})"', (ROOT / "assets/brand" / name).read_text()).group(1)
            self.assertEqual(self.resolve(body["background"], dark).upper(), fill)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_the_type_is_the_brand_pages_system_stack_and_no_font_is_loaded(self):
        stack = 'system-ui, -apple-system, "Segoe UI", Roboto, "Helvetica Neue", Arial, sans-serif'
        self.assertEqual([d["font-family"] for m, s, d in self.rules if s == "body"], [stack])
        for weight in re.findall(r"font-weight:\s*(\w+)", self.text):
            self.assertIn(weight, {"400", "700"})
        self.assertNotRegex(self.text, r"@font-face|@import|url\(")


class Targets(unittest.TestCase):
    def make(self, *args, directory=ROOT):
        return subprocess.run(["make", "-C", str(directory), *args], capture_output=True, text=True,
                              env={"PATH": os.environ["PATH"], "PYTHONDONTWRITEBYTECODE": "1"})

    @classmethod
    def setUpClass(cls):
        if shutil.which("make") is None:
            raise unittest.SkipTest("make is not installed")

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_make_site_rebuilds_the_folder_and_make_site_check_fails_when_it_is_stale(self):
        with tempfile.TemporaryDirectory() as scratch:
            copy = Path(scratch) / "repo"
            shutil.copytree(ROOT, copy, ignore=shutil.ignore_patterns(".git", "__pycache__", ".ruff_cache"))
            index = copy / "site" / "index.html"
            index.write_bytes(index.read_bytes() + b"<!-- stale -->\n")
            stale = self.make("site-check", directory=copy)
            self.assertNotEqual(stale.returncode, 0)
            self.assertIn("index.html", stale.stdout + stale.stderr)
            self.assertEqual(self.make("site", directory=copy).returncode, 0)
            self.assertEqual(self.make("site-check", directory=copy).returncode, 0)
            self.assertEqual(index.read_bytes(), (SITE / "index.html").read_bytes())

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_git_ignores_the_folder_netlify_writes_when_a_site_is_linked(self):
        if shutil.which("git") is None:
            self.skipTest("git is not installed")
        with tempfile.TemporaryDirectory() as scratch:
            repo = Path(scratch) / "repo"
            repo.mkdir()
            shutil.copyfile(ROOT / ".gitignore", repo / ".gitignore")
            env = clean_env()
            self.assertEqual(subprocess.run(["git", "init", "-q", str(repo)], env=env).returncode, 0)

            def ignored(path):
                return subprocess.run(["git", "-C", str(repo), "check-ignore", "-q", path], env=env).returncode

            self.assertEqual(ignored(".netlify/state.json"), 0)
            self.assertEqual(ignored("site/index.html"), 1, "the generated site must be committed, not ignored")


if __name__ == "__main__":
    unittest.main()
