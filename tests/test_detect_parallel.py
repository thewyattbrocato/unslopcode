"""detect runs the check scripts of one run at the same time, and says the same thing a one-at-a-time run said.

The scripts meet each other: each leaves a marker file, waits for the other's marker, and records whether it saw
it. Two scripts that never run together cannot both see the other, so the answer does not depend on how fast
the machine is. Each test runs detect as a command on a throwaway repository.
"""
import json
import unittest

from test_detect_status import StatusCase, detect_command

MEETING = """import json, os, sys, time
here = os.path.dirname(os.path.abspath(__file__))
open(os.path.join(here, "{me}.mark"), "w").close()
seen = False
deadline = time.time() + 6
while time.time() < deadline:
    if os.path.exists(os.path.join(here, "{other}.mark")):
        seen = True
        break
    time.sleep(0.02)
open(os.path.join(here, "{me}.saw"), "w").write("yes" if seen else "no")
print(json.dumps({{"findings": [{{"file": os.path.join(sys.argv[-1], "x.py"), "line": {line}}}], "unchecked": []}}))
"""
ENTRY = '- id: {id}\n  severity: {severity}\n  detection:\n    method: script\n    ref: "{ref}"\n'


class SameTime(StatusCase):
    def two_checks(self):
        text = (ENTRY.format(id="py-aaa-001", severity="low", ref="a.py")
                + ENTRY.format(id="py-bbb-001", severity="high", ref="b.py"))
        files = {"a.py": MEETING.format(me="a", other="b", line=3), "b.py": MEETING.format(me="b", other="a", line=7)}
        return self.checks_file(text, files)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_two_check_scripts_are_alive_together(self):
        root = self.repo({"x.py": "x = 1\n"})
        checks = self.two_checks()
        done = detect_command(root, checks)
        self.assertEqual(done.returncode, 1, done.stderr)
        self.assertEqual([(checks.parent / f"{name}.saw").read_text() for name in ("a", "b")], ["yes", "yes"])

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_the_report_lists_every_check_in_rank_order_with_its_own_sites(self):
        root = self.repo({"x.py": "x = 1\n"})
        done = detect_command(root, self.two_checks())
        result = json.loads(done.stdout)
        self.assertEqual([(check["id"], [site["line"] for site in check["sites"]]) for check in result["checks"]],
                         [("py-bbb-001", [7]), ("py-aaa-001", [3])])


if __name__ == "__main__":
    unittest.main()
