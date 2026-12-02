"""py-init-001: a subclass __init__ that never calls the __init__ of the class it extends in the same file."""
# Assisted-by: Claude Code (agent worker), approved by the project owner
import importlib.util
import inspect
import json
import tempfile
import unittest
from pathlib import Path

from checkrun import CATALOG, execute, findings, lines, marked, run, script_of

SCRIPT = script_of("py-init-001")
FIXTURES = CATALOG / "python" / "py-init-001"


def load_module(path):
    spec = importlib.util.spec_from_file_location("fixture_" + path.parent.name.replace("-", "_"), path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def attributes(cls):
    arguments = [None] * (len(inspect.signature(cls).parameters))
    return set(vars(cls(*arguments)))


class SuperInitFixtures(unittest.TestCase):
    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_reports_exactly_the_hand_marked_constructors(self):
        match = FIXTURES / "match.py"
        self.assertEqual(lines(SCRIPT, match), marked(match))
        self.assertEqual(len(marked(match)), 7)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_reports_nothing_in_the_clean_file(self):
        self.assertEqual(lines(SCRIPT, FIXTURES / "nomatch.py"), [])

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_each_reported_class_really_drops_what_its_parent_sets_up(self):
        # Oracle: run the fixture. The parent that the interpreter's own MRO finds sets attributes the child lacks.
        module = load_module(FIXTURES / "match.py")
        reported = {line for line in marked(FIXTURES / "match.py")}
        found = set()
        for name, cls in vars(module).items():
            init = cls.__dict__.get("__init__") if isinstance(cls, type) else None
            if init is None or cls.__mro__[1] is object:
                continue
            parent = next(base for base in cls.__mro__[1:] if "__init__" in base.__dict__)
            if attributes(parent) - attributes(cls):
                found.add(init.__code__.co_firstlineno)
        self.assertEqual(found, reported)


class SuperInitOverloads(unittest.TestCase):
    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_an_overloaded_constructor_that_calls_the_parent_is_not_reported(self):
        source = ("from typing import overload\n\n\nclass Base:\n    def __init__(self, x):\n        self.x = x\n\n\n"
                  "class Both(Base):\n    @overload\n    def __init__(self, a: int) -> None: ...\n\n    @overload\n"
                  "    def __init__(self, a: str) -> None: ...\n\n    def __init__(self, a):\n"
                  "        super().__init__(a)\n        self.y = 1\n\n\nprint(Both(1).x)\n")
        with tempfile.TemporaryDirectory() as scratch:
            path = Path(scratch) / "overloaded.py"
            path.write_text(source, encoding="utf-8")
            self.assertEqual(execute(Path(scratch), "overloaded.py"), "1")  # the parent's __init__ really ran
            self.assertEqual(lines(SCRIPT, path), [])

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_parent_with_overloaded_constructors_is_still_followed_and_the_def_line_is_the_implementation(self):
        source = ("import typing\n\n\nclass Base:\n    @typing.overload\n    def __init__(self, a: int) -> None: ...\n\n"
                  "    def __init__(self, a):\n        self.x = a\n\n\nclass Child(Base):\n"
                  "    def __init__(self, a):\n        self.y = a\n\n\nprint(Child(1).__dict__)\n")
        with tempfile.TemporaryDirectory() as scratch:
            path = Path(scratch) / "parent.py"
            path.write_text(source, encoding="utf-8")
            self.assertEqual(execute(Path(scratch), "parent.py"), "{'y': 1}")  # x is missing at run time
            self.assertEqual(lines(SCRIPT, path), [13])

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_class_with_only_overload_stubs_has_no_constructor_to_report_in_either_spelling(self):
        for decorator, imports in (("@overload", "from typing import overload"), ("@typing.overload", "import typing")):
            with self.subTest(decorator):
                source = (f"{imports}\n\n\nclass Base:\n    def __init__(self):\n        self.x = 1\n\n\nclass Child(Base):\n"
                          f"    {decorator}\n    def __init__(self, a: int) -> None: ...\n")
                with tempfile.TemporaryDirectory() as scratch:
                    path = Path(scratch) / "stubs.py"
                    path.write_text(source, encoding="utf-8")
                    self.assertEqual(lines(SCRIPT, path), [])


def ladder(levels, root_init=""):
    """Two classes per level, each inheriting both classes of the level above: 2**levels paths to the top."""
    source = f"class A0:\n{root_init or '    pass'}\n\n\nclass B0:\n    pass\n\n\n"
    for level in range(1, levels + 1):
        for name in "AB":
            source += f"class {name}{level}(A{level - 1}, B{level - 1}):\n    pass\n\n\n"
    return source + f"class Last(A{levels}):\n    def __init__(self):\n        self.own = 1\n"


class SuperInitManyPaths(unittest.TestCase):
    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_ladder_of_diamonds_is_searched_in_linear_time_and_reports_nothing_when_no_class_sets_up(self):
        source = ladder(30) + "\n\nprint(Last().__dict__)\n"
        with tempfile.TemporaryDirectory() as scratch:
            path = Path(scratch) / "ladder.py"
            path.write_text(source, encoding="utf-8")
            self.assertEqual(execute(Path(scratch), "ladder.py"), "{'own': 1}")  # nothing above Last sets anything up
            done = run(SCRIPT, "--json", str(path), timeout=10)  # 2**30 paths would not end in 10 seconds
            self.assertEqual(done.returncode, 0, done.stderr)
            self.assertEqual(json.loads(done.stdout)["findings"], [])

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_ladder_whose_top_class_sets_something_up_still_reports_the_subclass_that_drops_it(self):
        init = "    def __init__(self):\n        self.top = 1"
        body = ladder(30, root_init=init)
        source = body + "\n\nprint(sorted(Last().__dict__), A30().__dict__)\n"
        with tempfile.TemporaryDirectory() as scratch:
            path = Path(scratch) / "ladder.py"
            path.write_text(source, encoding="utf-8")
            self.assertEqual(execute(Path(scratch), "ladder.py"), "['own'] {'top': 1}")  # `top` is lost in Last
            done = run(SCRIPT, "--json", str(path), timeout=10)
            self.assertEqual(done.returncode, 1, done.stderr)  # one finding, every path checked
            (found,) = json.loads(done.stdout)["findings"]
            self.assertEqual(found["line"], len(body.splitlines()) - 1)  # the def of Last.__init__
            self.assertIn("Last.__init__ never calls A0.__init__", found["message"])


class SuperInitMessages(unittest.TestCase):
    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_the_message_names_the_class_that_sets_things_up_not_the_one_in_between_or_the_subclass(self):
        source = ("class Base:\n    def __init__(self):\n        self.x = 1\n\n\n"
                  "class Middle(Base):\n    pass\n\n\n"
                  "class Child(Middle):\n    def __init__(self):\n        self.y = 2\n")
        with tempfile.TemporaryDirectory() as scratch:
            path = Path(scratch) / "chain.py"
            path.write_text(source, encoding="utf-8")
            self.assertEqual(
                [(line, message) for _, line, message in findings(SCRIPT, str(path))],
                [(11, "Child.__init__ never calls Base.__init__, so what that sets up is missing")])


class SuperInitPlanted(unittest.TestCase):
    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_dropping_the_super_call_fails_the_check_and_putting_it_back_passes(self):
        good = "class A:\n    def __init__(self):\n        self.x = 1\n\n\nclass B(A):\n    def __init__(self):\n        super().__init__()\n"
        bad = good.replace("        super().__init__()\n", "        self.y = 2\n")
        with tempfile.TemporaryDirectory() as scratch:
            target = Path(scratch) / "models.py"
            target.write_text(good, encoding="utf-8")
            self.assertEqual(run(SCRIPT, cwd=scratch).returncode, 0)
            target.write_text(bad, encoding="utf-8")
            done = run(SCRIPT, cwd=scratch)
            self.assertEqual(done.returncode, 1, done.stdout)
            self.assertTrue(done.stdout.startswith("models.py:7: py-init-001: "), done.stdout)
            target.write_text(good, encoding="utf-8")
            self.assertEqual(run(SCRIPT, cwd=scratch).returncode, 0)


if __name__ == "__main__":
    unittest.main()
