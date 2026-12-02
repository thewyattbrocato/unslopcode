"""export.py --write appends its block with one blank line before it, whatever the file ended with."""
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import helpers
import ledger
from samples import ledger as make_ledger, rule


class Append(unittest.TestCase):
    def export_into(self, existing):
        """The AGENTS.md text after `export.py --write` on a repository whose AGENTS.md held `existing` (bytes or None)."""
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        root = Path(scratch.name)
        ledger.save(root / ledger.DEFAULT_FILE, make_ledger(
            rule(id="py-flow-001", tier="instructed", instruction="Prefer early returns.", detection={"method": "script"})))
        if existing is not None:
            (root / "AGENTS.md").write_bytes(existing)
        done = subprocess.run([sys.executable, "-B", str(helpers.SCRIPTS / "export.py"), "--repo", str(root), "--write"],
                              capture_output=True, text=True)
        self.assertEqual(done.returncode, 0, done.stderr)
        return (root / "AGENTS.md").read_bytes()

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_blank_line_separates_the_block_from_the_text_before_it(self):
        block = self.export_into(None).rstrip(b"\n")
        self.assertTrue(block.startswith(b"<!--") and block.endswith(b"-->"))
        cases = {
            "no trailing newline": (b"# Notes", b"# Notes\n\n"),
            "one trailing newline": (b"# Notes\n", b"# Notes\n\n"),
            "a blank line already": (b"# Notes\n\n", b"# Notes\n\n"),
            "two blank lines": (b"# Notes\n\n\n", b"# Notes\n\n\n"),
            "crlf, one newline": (b"# Notes\r\n", b"# Notes\r\n\r\n"),
            "crlf, blank line": (b"# Notes\r\n\r\n", b"# Notes\r\n\r\n"),
            "empty file": (b"", b""),
        }
        for name, (before, expected_prefix) in cases.items():
            with self.subTest(name):
                newline = b"\r\n" if b"\r\n" in before else b"\n"
                self.assertEqual(self.export_into(before), expected_prefix + block.replace(b"\n", newline) + newline)


if __name__ == "__main__":
    unittest.main()
