"""inventory's `instruction_health` stays quiet about what it cannot judge.

Each case names something that does not exist in the repository and that the report must still not flag, next to a control
that it must flag, so a report that finds nothing at all fails the case.
"""
# Assisted-by: Claude Code (agent worker), approved by the project owner
import json
import os
import subprocess
import sys
import unittest

from gitrepo import RepoCase
from helpers import SCRIPTS
from healthkit import MISSING_PATH, UNKNOWN_COMMAND, health, items, sample_files

CONTROL = "Control: `legacy/` and `make deploy-prod`.\n"


class NotFlagged(RepoCase):
    def lines(self, text, extra=None):
        """The report for AGENTS.md holding `text` after the control line (line 1)."""
        return health(self.repo(sample_files({"AGENTS.md": CONTROL + text, **(extra or {})})))

    def assertOnlyTheControl(self, report):
        self.assertEqual(
            sorted((i["line"], i["check"]) for i in items(report)), [(1, MISSING_PATH), (1, UNKNOWN_COMMAND)], items(report))

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_glob_is_not_a_path(self):
        self.assertOnlyTheControl(self.lines("`src/**/*.py` `tests/*.py` `docs/[a-c]*.md` `lib/{a,b}/x.py` `pkg/?ar/x`\n[all](docs/*.md)\n"))

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_placeholder_is_not_a_path(self):
        text = "`<path>/file.py` `path/to/file.py` `{name}/x.py` `$HOME/x` `your-project/src/` `my_app/main.py` `foo/bar.py` `<dir>/` `.../x`\n"
        self.assertOnlyTheControl(self.lines(text))

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_url_is_not_a_path(self):
        text = ("`https://acme.dev/docs/x` `http://localhost:3000/api/users` `//cdn.acme.dev/a.js` `ftp://h/p`\n"
                "[site](https://acme.dev/guide/start) [mail](mailto:someone) [anchor](#usage) [site2](//acme.dev/a/b)\n")
        self.assertOnlyTheControl(self.lines(text))

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_an_absolute_path_outside_the_repository_and_a_home_path_are_not_flagged(self):
        text = "`/usr/local/bin/tool` `/etc/hosts` `~/.config/tool/x.toml` `/opt/data/in/x.csv` [a](/var/log/x/y.log)\n"
        self.assertOnlyTheControl(self.lines(text))

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_path_that_climbs_out_of_the_repository_is_not_flagged(self):
        self.assertOnlyTheControl(self.lines("`../outside/notes.md` [up](../../elsewhere/a.md)\n"))

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_fenced_block_labelled_as_an_example_is_never_read(self):
        text = (
            "```sh example\nmake nothing\nnpm run nothing\n```\n"
            "```text Example\n$ make nothing\n```\n"
            "```bash sample\nmake nothing\n```\n"
            "Here is a sample command line:\n```sh\nmake nothing\n```\n"
        )
        self.assertOnlyTheControl(self.lines(text))

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_fenced_block_that_is_not_labelled_is_read_for_commands_but_never_for_paths(self):
        text = "```sh\nmake nothing\ncat legacy/old.txt\n```\n"
        report = self.lines(text)
        self.assertEqual(sorted((i["line"], i["check"]) for i in items(report)),
                         [(1, MISSING_PATH), (1, UNKNOWN_COMMAND), (3, UNKNOWN_COMMAND)])

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_commands_in_other_fence_languages_and_in_plain_prose_are_not_commands(self):
        text = "```python\nmake nothing\n```\n```yaml\nrun: make nothing\n```\nYou might type make nothing or npm run nothing in prose.\n"
        self.assertOnlyTheControl(self.lines(text))

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_line_that_says_for_example_is_an_example(self):
        text = "For example, `docs/new-page.md` and `make nothing`.\nTools such as `make nothing`, e.g. `scratch/a.py`.\n"
        self.assertOnlyTheControl(self.lines(text))

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_folders_that_exist_only_after_a_build_or_an_install_are_not_flagged(self):
        text = "`node_modules/.bin/tsc` `dist/bundle.js` `build/out/` `.venv/bin/python` `coverage/index.html` `target/release/app` `__pycache__/x`\n"
        self.assertOnlyTheControl(self.lines(text))

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_sensitive_path_is_never_judged(self):
        self.assertOnlyTheControl(self.lines("`config/.env.production` `deploy/server.pem` `.aws/credentials`\n"))

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_bare_name_in_code_and_a_word_pair_with_a_slash_are_not_paths(self):
        text = "`utils.py` `config.json` `Node.js` `os.path` `and/or` `read/write` `yes/no` `input/output` `client/server`\n"
        self.assertOnlyTheControl(self.lines(text))

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_branch_name_prefix_is_not_a_path(self):
        self.assertOnlyTheControl(self.lines("Name branches `feat/`, `fix/login` and `chore/deps`; a domain like `github.com/org/repo` is not one either.\n"))

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_git_ref_is_not_a_path(self):
        self.assertOnlyTheControl(self.lines("Rebase on `origin/main`, fetch `upstream/develop`, see `refs/heads/main` and `remotes/origin/dev`.\n"))

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_mime_type_is_not_a_path(self):
        self.assertOnlyTheControl(self.lines("Send `application/json`, `text/html`, `image/png`, `audio/ogg`, `video/mp4`, `font/woff2` or `multipart/form-data`.\n"))

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_folder_that_shares_a_ref_name_is_not_judged_but_a_missing_other_folder_still_is(self):
        report = self.lines("Look in `origin/notes.md` and `elsewhere/notes.md`.\n", {"origin/notes.md": "n\n"})
        flagged = [(i["line"], i["check"]) for i in items(report) if i["line"] == 2]
        self.assertEqual(flagged, [(2, MISSING_PATH)], items(report))
        self.assertIn("elsewhere/notes.md", [i["reason"] for i in items(report) if i["line"] == 2][0])

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_an_option_a_variable_and_a_key_value_are_not_paths(self):
        self.assertOnlyTheControl(self.lines("`--out/dir` `KEY=docs/x` `a:b/c` `C:/work/x` `@scope/pkg` `@/components/a` `50%/x`\n"))

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_placeholders_in_commands_are_not_targets(self):
        text = "`make <target>` `make [target]` `make $TARGET` `npm run <script>` `npm run {name}` `make *` `just <recipe>` `make <target> nothing` `make test $EXTRA nothing`\n"
        self.assertOnlyTheControl(self.lines(text))

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_path_inside_an_html_comment_is_not_read_as_prose(self):
        self.assertOnlyTheControl(self.lines("<!-- `scratch/gone.md` -->\n"))


class VeryLongLines(RepoCase):
    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_line_of_thousands_of_characters_does_not_stall_the_report(self):
        # not a fence (it starts with a letter), and past the length the report reads
        text = CONTROL + "x" + "`" * 5000 + "\n" + "y" + "[a](b" * 1000 + "\n"
        root = self.repo(sample_files({"AGENTS.md": text}))
        done = subprocess.run([sys.executable, "-B", str(SCRIPTS / "inventory.py"), root], capture_output=True, text=True, timeout=30)
        self.assertEqual(done.returncode, 0, done.stderr)
        report = json.loads(done.stdout)["instruction_health"]
        self.assertEqual(sorted((i["line"], i["check"]) for i in items(report)), [(1, MISSING_PATH), (1, UNKNOWN_COMMAND)])


class InsideTheRepository(RepoCase):
    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_an_absolute_path_under_the_repository_root_is_checked(self):
        files = sample_files()
        root = self.repo(files)
        real = os.path.realpath(root)
        # One path per line: a line over 500 characters is not read, and two absolute paths on one line would pass that
        # length once the temporary folder's own path is long. The flagged path is on line 1 and the existing one on line 2.
        agents = f"`{real}/src/app/gone.py`\n`{real}/src/app/main.py`\n"
        with open(os.path.join(root, "AGENTS.md"), "w", encoding="utf-8") as handle:
            handle.write(agents)
        subprocess.run(["git", "-C", root, "add", "-A"], check=True)
        report = health(root)
        self.assertEqual([(i["line"], i["check"]) for i in items(report)], [(1, MISSING_PATH)])
        self.assertIn("gone.py", items(report)[0]["reason"])


if __name__ == "__main__":
    unittest.main()
