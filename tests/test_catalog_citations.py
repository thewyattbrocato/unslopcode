"""A catalog claim about a tool, checked by running the tool."""
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

import toolskip


class Citations(unittest.TestCase):
    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_ruff_really_misses_what_py_async_002_says_it_misses(self):
        if shutil.which("ruff") is None:
            self.skipTest(toolskip.reason("ruff"))
        code = (
            "import asyncio\\n\\n\\nasync def f():\\n    pass\\n\\n\\n"
            "class C:\\n    async def m(self):\\n"
            "        self.loop.create_task(f())\\n"
            "        asyncio.get_running_loop().create_task(f())\\n"
            "        asyncio.get_event_loop().create_task(f())\\n"
            "        asyncio.new_event_loop().create_task(f())\\n\\n\\n"
            "def g(loop):\\n    loop.create_task(f())\\n"
            "    asyncio.ensure_future(f())  # reported\\n"
        ).replace("\\n", "\n")
        with tempfile.TemporaryDirectory() as scratch:
            path = Path(scratch) / "probe.py"
            path.write_text(code, encoding="utf-8")
            out = subprocess.run(["ruff", "check", "--isolated", "--select", "RUF006", "--output-format", "concise",
                                  str(path)], capture_output=True, text=True)
        reported = [int(line.split(":")[1]) for line in out.stdout.splitlines() if "RUF006" in line]
        last = len(code.splitlines())  # the ensure_future line is the last one
        self.assertEqual(reported, [last], out.stdout)


if __name__ == "__main__":
    unittest.main()
