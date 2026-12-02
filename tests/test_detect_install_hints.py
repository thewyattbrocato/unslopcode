"""When a tool is missing, detect's skipped note names what to install, and still installs nothing.

The command runs on a throwaway repository with a PATH that holds none of the tools, so the real note is read from the
real output. The oracle is the install command each tool's own project documents, written here by hand.
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

from gitrepo import RepoCase
from helpers import SCRIPTS, SKILL

import miniyaml  # noqa: E402  (helpers puts the skill's scripts on the path)

HINTS = {"ruff": "pip install ruff", "ast-grep": "pip install ast-grep-cli", "eslint": "npm install --save-dev eslint"}


class InstallHints(RepoCase):
    def run_detect(self, files):
        root = self.repo(files)
        empty = tempfile.TemporaryDirectory()
        self.addCleanup(empty.cleanup)
        os.symlink(shutil.which("git"), os.path.join(empty.name, "git"))  # the only program on PATH
        catalogs = [str(SKILL / "assets" / "catalog" / "python.yaml"), str(SKILL / "assets" / "catalog" / "typescript.yaml")]
        done = subprocess.run([sys.executable, "-B", str(SCRIPTS / "detect.py"), root, "--checks", *catalogs],
                              capture_output=True, text=True, env={"PATH": empty.name, "HOME": empty.name})
        self.assertEqual(done.returncode, 2, done.stderr)  # a missing tool makes the run inconclusive, not clean
        return json.loads(done.stdout), done.stderr

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_each_missing_tool_says_what_to_install(self):
        result, stderr = self.run_detect({"a.py": "x = 1\n", "b.ts": "let y = 1\n", "eslint.config.js": "module.exports = []\n"})
        for tool, hint in HINTS.items():
            with self.subTest(tool):
                self.assertEqual(result["tools"][tool]["status"], "skipped")
                self.assertIn(hint, result["tools"][tool]["note"])
                self.assertIn(hint, stderr)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_the_note_still_says_the_script_installs_nothing(self):
        result, _ = self.run_detect({"a.py": "x = 1\n"})
        self.assertIn("never installs tools", result["tools"]["ruff"]["note"])

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_with_no_tool_installed_only_the_checks_that_ship_as_scripts_run(self):
        """The README says so; the expected ids are the catalog entries whose method is `script`, read from the catalog itself."""
        entries = miniyaml.loads((SKILL / "assets" / "catalog" / "python.yaml").read_text(encoding="utf-8"))["entries"]
        shipped = sorted(e["id"] for e in entries if e["detection"]["method"] == "script")
        self.assertEqual(len(shipped), 3)
        result, _ = self.run_detect({"a.py": "x = 1\n", "b.ts": "let y = 1\n"})
        self.assertEqual(sorted(c["id"] for c in result["checks"]), shipped)
        self.assertEqual(result["status"], "inconclusive")


if __name__ == "__main__":
    unittest.main()
