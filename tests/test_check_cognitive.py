"""py-cplx-003: cognitive complexity of a function, over 15."""
# Assisted-by: Claude Code (agent worker), approved by the project owner
import re
import sys
import tempfile
import unittest
from pathlib import Path

from checkrun import CATALOG, findings, lines, marked, run, script_of

SCRIPT = script_of("py-cplx-003")
FIXTURES = CATALOG / "python" / "py-cplx-003"
SCORE = re.compile(r"cognitive complexity (\d+)")


def annotated(path):
    """{line: score} from the `# cc=N` comments, which were worked out by hand."""
    found = {}
    for number, text in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        match = re.search(r"# cc=(\d+)", text)
        if match:
            found[number] = int(match.group(1))
    return found


def scores(path, *args):
    """{line: score} of every function the script reports for `path`."""
    return {line: int(SCORE.search(message).group(1)) for _, line, message in findings(SCRIPT, *args, str(path))}


class CognitiveFixtures(unittest.TestCase):
    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_reports_exactly_the_hand_marked_functions_with_their_scores(self):
        match = FIXTURES / "match.py"
        self.assertEqual(lines(SCRIPT, match), marked(match))
        self.assertEqual(scores(match), annotated(match))
        self.assertEqual(len(marked(match)), 3)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_reports_nothing_in_the_clean_file_and_a_score_of_15_is_not_over(self):
        clean = FIXTURES / "nomatch.py"
        self.assertEqual(lines(SCRIPT, clean), [])
        self.assertEqual(scores(clean, "--max=-1"), annotated(clean))
        self.assertEqual(max(annotated(clean).values()), 15)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_every_construct_scores_what_the_published_rules_say(self):
        path = FIXTURES / "scores.py"
        expected = annotated(path)
        self.assertGreaterEqual(len(expected), 24)
        self.assertEqual(scores(path, "--max=-1"), expected)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_the_limit_is_an_option_and_the_comparison_is_strict(self):
        path = FIXTURES / "nomatch.py"
        self.assertEqual(sorted(scores(path, "--max=14").values()), [15])
        self.assertEqual(scores(path, "--max=15"), {})

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    @unittest.skipIf(sys.version_info < (3, 10), "match statements need Python 3.10")
    def test_a_match_statement_counts_once_and_nests_its_cases(self):
        source = ("def f(x, y):\n    match x:\n        case 1:\n            if y:\n                return 1\n"
                  "        case 2:\n            return 2\n    return 0\n")
        with tempfile.TemporaryDirectory() as scratch:
            path = Path(scratch) / "m.py"
            path.write_text(source, encoding="utf-8")
            self.assertEqual(scores(path, "--max=-1"), {1: 3})  # match +1, the if inside a case +1 +1 nesting


class CognitiveNewerSyntax(unittest.TestCase):
    """Constructs of Python 3.10 and 3.11, scored by hand from the published rules."""

    def score(self, source):
        with tempfile.TemporaryDirectory() as scratch:
            path = Path(scratch) / "m.py"
            path.write_text(source, encoding="utf-8")
            return scores(path, "--max=-1")

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    @unittest.skipIf(sys.version_info < (3, 10), "match statements need Python 3.10")
    def test_a_case_guard_counts_its_boolean_operators(self):
        # match +1; the guard `a and b` +1 (a flat operator run)
        self.assertEqual(self.score("def f(x, a, b):\n    match x:\n        case 1 if a and b:\n            pass\n"), {1: 2})

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    @unittest.skipIf(sys.version_info < (3, 10), "match statements need Python 3.10")
    def test_the_subject_of_a_match_counts_its_boolean_operators(self):
        # match +1; `a and b` +1
        self.assertEqual(self.score("def f(a, b):\n    match a and b:\n        case 1:\n            pass\n"), {1: 2})

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    @unittest.skipIf(sys.version_info < (3, 11), "except* needs Python 3.11")
    def test_an_except_star_handler_counts_like_an_except_and_nests_its_body(self):
        # except* +1; the if inside it +1 and +1 for being one level deep
        source = "def f(a):\n    try:\n        pass\n    except* ValueError:\n        if a:\n            pass\n"
        self.assertEqual(self.score(source), {1: 3})


class CognitiveNames(unittest.TestCase):
    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_method_is_reported_as_class_dot_method_and_a_nested_class_adds_its_own_name(self):
        source = ("def top(a):\n    if a:\n        return 1\n\n\n"
                  "class Outer:\n    def method(self, a):\n        if a:\n            return 1\n\n"
                  "    class Inner:\n        def deep(self, a):\n            if a:\n                return 1\n")
        with tempfile.TemporaryDirectory() as scratch:
            path = Path(scratch) / "names.py"
            path.write_text(source, encoding="utf-8")
            named = {line: message.split(" has cognitive")[0] for _, line, message in findings(SCRIPT, "--max=-1", str(path))}
        self.assertEqual(named, {1: "top", 7: "Outer.method", 12: "Outer.Inner.deep"})


class CognitivePlanted(unittest.TestCase):
    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_planting_nested_branches_fails_the_check_and_removing_them_passes(self):
        base = "def f(a, b, c, d, e):\n    if a:\n        return 1\n    return 0\n"
        planted = ("def f(a, b, c, d, e):\n    if a:\n        for x in b:\n            if x:\n"
                   "                for y in c:\n                    if y:\n                        for z in d:\n"
                   "                            if z:\n                                return e\n    return 0\n")
        with tempfile.TemporaryDirectory() as scratch:
            target = Path(scratch) / "service.py"
            target.write_text(base, encoding="utf-8")
            self.assertEqual(run(SCRIPT, cwd=scratch).returncode, 0)
            target.write_text(planted, encoding="utf-8")
            done = run(SCRIPT, cwd=scratch)
            self.assertEqual(done.returncode, 1, done.stdout)
            self.assertTrue(done.stdout.startswith("service.py:1: py-cplx-003: f has cognitive complexity 28"), done.stdout)
            target.write_text(base, encoding="utf-8")
            self.assertEqual(run(SCRIPT, cwd=scratch).returncode, 0)


if __name__ == "__main__":
    unittest.main()
