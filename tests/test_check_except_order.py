"""py-err-005: an except handler that an earlier handler of the same try already catches."""
# Assisted-by: Claude Code (agent worker), approved by the project owner
import tempfile
import unittest
from pathlib import Path

import checkrun
from checkrun import CATALOG, execute, lines, marked, run, script_of

SCRIPT = script_of("py-err-005")
FIXTURES = CATALOG / "python" / "py-err-005"
BUILTINS = ["BaseException", "Exception", "ArithmeticError", "ZeroDivisionError", "OverflowError", "LookupError",
            "KeyError", "IndexError", "OSError", "FileNotFoundError", "PermissionError", "TimeoutError", "ValueError",
            "UnicodeError", "UnicodeDecodeError", "TypeError", "RuntimeError", "RecursionError", "NotImplementedError",
            "KeyboardInterrupt", "SystemExit", "AttributeError", "ImportError", "ModuleNotFoundError", "StopIteration"]


class ExceptOrderFixtures(unittest.TestCase):
    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_reports_exactly_the_hand_marked_handlers(self):
        match = FIXTURES / "match.py"
        self.assertEqual(lines(SCRIPT, match), marked(match))
        self.assertEqual(len(marked(match)), 8)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_reports_nothing_in_the_clean_file(self):
        self.assertEqual(lines(SCRIPT, FIXTURES / "nomatch.py"), [])

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_agrees_with_the_interpreter_on_every_pair_of_builtin_handlers(self):
        # Oracle: the running interpreter's own issubclass, not the script's class table.
        import builtins
        source, expected = [], []
        for first in BUILTINS:
            for second in BUILTINS:
                source += ["try:", "    pass", f"except {first}:", "    pass", f"except {second}:", "    pass", ""]
                line = len(source) - 2
                one, two = getattr(builtins, first), getattr(builtins, second)
                if issubclass(two, one) and two is not one:
                    expected.append(line)
        self.assertGreater(len(expected), 20)
        with tempfile.TemporaryDirectory() as scratch:
            path = Path(scratch) / "pairs.py"
            path.write_text("\n".join(source) + "\n", encoding="utf-8")
            self.assertEqual(lines(SCRIPT, path), expected)


class ExceptOrderShadowedNames(unittest.TestCase):
    """A name the file rebinds is not the builtin class. Each source below really runs, and its second handler
    is the one that runs, so a report on it would be a false positive (the interpreter is the oracle)."""

    def silent(self, source, expected_output):
        with tempfile.TemporaryDirectory() as scratch:
            for name, text in source.items():
                (Path(scratch) / name).write_text(text, encoding="utf-8")
            self.assertEqual(execute(Path(scratch), "app.py"), expected_output)
            self.assertEqual(lines(SCRIPT, Path(scratch) / "app.py"), [])

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_star_import_may_rebind_a_builtin_name(self):
        self.silent({"fakeredis.py": "class RedisError(Exception):\n    pass\n\n\nclass ConnectionError(RedisError):\n    pass\n",
                     "app.py": "from fakeredis import *\n\n\ndef run():\n    try:\n        raise ConnectionError('x')\n"
                               "    except OSError:\n        return 'builtin handler'\n    except ConnectionError:\n"
                               "        return 'redis handler'\n\n\nprint(run())\n"}, "redis handler")

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_function_parameter_may_rebind_a_builtin_name(self):
        self.silent({"app.py": "class Other(Exception):\n    pass\n\n\ndef run(LookupError):\n    try:\n"
                               "        raise KeyError('k')\n    except LookupError:\n        return 'first'\n"
                               "    except KeyError:\n        return 'second'\n\n\nprint(run(Other))\n"}, "second")

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_an_assignment_may_rebind_a_builtin_name(self):
        self.silent({"app.py": "class Other(Exception):\n    pass\n\n\nLookupError = Other\n\n\ndef run():\n    try:\n"
                               "        raise KeyError('k')\n    except LookupError:\n        return 'first'\n"
                               "    except KeyError:\n        return 'second'\n\n\nprint(run())\n"}, "second")

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_star_import_still_leaves_classes_defined_in_the_file_decidable(self):
        source = ("from fakeredis import *\n\n\nclass Base(Exception):\n    pass\n\n\nclass Sub(Base):\n    pass\n\n\n"
                  "try:\n    pass\nexcept Base:\n    pass\nexcept Sub:\n    pass\n")
        with tempfile.TemporaryDirectory() as scratch:
            (Path(scratch) / "app.py").write_text(source, encoding="utf-8")
            self.assertEqual(lines(SCRIPT, Path(scratch) / "app.py"), [16])


class ExceptOrderMessages(unittest.TestCase):
    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_the_message_names_the_handler_that_never_runs_and_the_earlier_class_that_catches_it(self):
        source = ("try:\n    pass\nexcept OSError:\n    pass\nexcept FileNotFoundError:\n    pass\n\n"
                  "try:\n    pass\nexcept LookupError:\n    pass\nexcept (KeyError, IndexError):\n    pass\n")
        with tempfile.TemporaryDirectory() as scratch:
            path = Path(scratch) / "order.py"
            path.write_text(source, encoding="utf-8")
            self.assertEqual(
                [(line, message) for _, line, message in checkrun.findings(SCRIPT, str(path))],
                [(5, "except FileNotFoundError can never run: an earlier handler already catches OSError"),
                 (12, "except (KeyError, IndexError) can never run: an earlier handler already catches LookupError")])


class ExceptOrderPlanted(unittest.TestCase):
    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_planting_a_dead_handler_fails_the_check_and_removing_it_passes(self):
        clean = "try:\n    int('1')\nexcept ValueError:\n    pass\nexcept Exception:\n    pass\n"
        planted = "try:\n    int('1')\nexcept Exception:\n    pass\nexcept ValueError:\n    pass\n"
        with tempfile.TemporaryDirectory() as scratch:
            target = Path(scratch) / "service.py"
            target.write_text(clean, encoding="utf-8")
            self.assertEqual(run(SCRIPT, cwd=scratch).returncode, 0)
            target.write_text(planted, encoding="utf-8")
            done = run(SCRIPT, cwd=scratch)
            self.assertEqual(done.returncode, 1, done.stdout)
            self.assertTrue(done.stdout.startswith("service.py:5: py-err-005: "), done.stdout)
            self.assertIn("ValueError", done.stdout)
            target.write_text(clean, encoding="utf-8")
            self.assertEqual(run(SCRIPT, cwd=scratch).returncode, 0)


if __name__ == "__main__":
    unittest.main()
