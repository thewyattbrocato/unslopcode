"""The audit that the export tests rely on catches what a patched `socket` function cannot.

A network call that sits in a try/except, goes by a lookup function nobody patched, reaches `_socket` directly or
runs through a program must all end the process. A benign script must run to the end and be seen renaming a file.
These are the controls: they prove the audit looks, so a pass of a test that uses it means something.
"""
# Assisted-by: Claude Code (agent worker), approved by the project owner
import tempfile
import unittest
from pathlib import Path

import auditrun

PROBES = {
    "a name lookup inside try/except": "import socket\ntry:\n    socket.gethostbyname('example.invalid')\nexcept Exception:\n    pass\n",
    "getaddrinfo inside try/except": "import socket\ntry:\n    socket.getaddrinfo('example.invalid', 80)\nexcept Exception:\n    pass\n",
    "urllib inside try/except": "import urllib.request\ntry:\n    urllib.request.urlopen('http://example.invalid/')\nexcept BaseException:\n    pass\n",
    "a socket made through the C module": "import _socket\ntry:\n    _socket.socket()\nexcept Exception:\n    pass\n",
    "a connect inside try/except": "import socket\ntry:\n    socket.create_connection(('127.0.0.1', 9), 0.1)\nexcept Exception:\n    pass\n",
    "a program that talks to the network": "import subprocess\ntry:\n    subprocess.run(['curl', '--max-time', '1', 'http://example.invalid/'])\nexcept Exception:\n    pass\n",
    "a shell command": "import os\nos.system('true')\n",
    "a program started with exec": "import os\ntry:\n    os.execv('/bin/true', ['true'])\nexcept Exception:\n    pass\n",
}


class TheAuditSeesWhatAPatchCannot(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)

    def probe(self, source):
        script = self.folder / "probe.py"
        script.write_text(source)
        return auditrun.run(script, cwd=self.folder)

    def test_each_hidden_network_or_program_call_ends_the_process_with_the_audit_status(self):
        for what, source in PROBES.items():
            with self.subTest(what):
                done = self.probe(source).process
                self.assertEqual(done.returncode, auditrun.EXIT_ON_FORBIDDEN, done.stderr)
                self.assertIn(b"AUDIT-FORBIDDEN", done.stderr)

    def test_a_script_that_only_writes_a_file_runs_to_the_end_and_its_rename_is_logged(self):
        target = self.folder / "out.txt"
        source = (
            "import os, tempfile\n"
            f"fd, name = tempfile.mkstemp(dir={str(self.folder)!r})\n"
            "os.write(fd, b'x')\nos.close(fd)\n"
            f"os.replace(name, {str(target)!r})\n"
        )
        done = self.probe(source)
        self.assertEqual(done.process.returncode, 0, done.process.stderr)
        self.assertEqual(target.read_bytes(), b"x")
        renames = [args for event, args in done.events if event == "os.rename"]
        self.assertEqual(len(renames), 1)
        self.assertEqual(renames[0][1], str(target))
        self.assertEqual(Path(renames[0][0]).parent, self.folder)

    def test_a_named_program_may_start_and_every_other_program_and_every_socket_still_ends_the_process(self):
        true = "import subprocess\nsubprocess.run(['true'])\nprint('ran')\n"
        script = self.folder / "probe.py"
        script.write_text(true)
        allowed = auditrun.run(script, cwd=self.folder, allow_programs=("true",))
        self.assertEqual((allowed.process.returncode, allowed.process.stdout), (0, b"ran\n"))
        other = auditrun.run(script, cwd=self.folder, allow_programs=("git",))
        self.assertEqual(other.process.returncode, auditrun.EXIT_ON_FORBIDDEN)
        for what, source in PROBES.items():
            with self.subTest(what):
                script.write_text(source)
                done = auditrun.run(script, cwd=self.folder, allow_programs=("true", "git", "ruff")).process
                self.assertEqual(done.returncode, auditrun.EXIT_ON_FORBIDDEN, done.stderr)


if __name__ == "__main__":
    unittest.main()
