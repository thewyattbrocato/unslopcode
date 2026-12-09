"""Properties the code relies on without saying so, run over generated inputs or over every input of a small domain.

Each class names the rule it checks. They use the standard library only (a fixed seed, so a failure repeats);
the last class runs the same rules through Hypothesis when it is installed and skips when it is not.
"""
from __future__ import annotations

import ast
import fnmatch
import importlib.util
import itertools
import json
import random
import tempfile
import unittest
from pathlib import Path

from helpers import ROOT  # noqa: E402  (puts the skill's scripts on the path)

import detect  # noqa: E402
import miniyaml  # noqa: E402
from checkrun import script_of  # noqa: E402

SEED = 20260
KEY_CHARS = "abcXYZ_-019"
TEXT_CHARS = list('ab "\\\n:-#[]{}019\u00a0\u2028\x85\x0c\x7f\u00e9\U0001f600') + ["\t", "\r"]


def key(rng):
    return rng.choice("abcXYZ") + "".join(rng.choice(KEY_CHARS) for _ in range(rng.randrange(4)))


def scalar(rng):
    kind = rng.randrange(5)
    if kind == 0:
        return None
    if kind == 1:
        return rng.random() < 0.5
    if kind == 2:
        return rng.choice([0, 1, -1, 10**30, -(10**30), rng.randrange(-5, 5)])
    return "".join(rng.choice(TEXT_CHARS) for _ in range(rng.randrange(6))) if kind == 3 else rng.choice(
        ["yes", "no", "null", "true", "On", "n", "Y", "plain", "a.b/c@d", ""])


def value(rng, depth):
    kind = rng.randrange(3) if depth else 0
    if kind == 0:
        return scalar(rng)
    if kind == 1:
        return {key(rng): value(rng, depth - 1) for _ in range(rng.randrange(4))}
    return [value(rng, depth - 1) if rng.random() < 0.5 else scalar(rng) for _ in range(rng.randrange(4))]


def no_nested_list(item):
    """The subset has no sequence inside a sequence, so such a generated document is not one to dump."""
    if isinstance(item, list):
        return all(not isinstance(entry, list) and no_nested_list(entry) for entry in item)
    return all(no_nested_list(entry) for entry in item.values()) if isinstance(item, dict) else True


class MiniyamlRoundTrip(unittest.TestCase):
    """loads(dumps(x)) == x, and dumps is canonical: dumping what was loaded gives the same text."""

    def test_a_dumped_document_loads_back_equal_and_dumps_the_same_text(self):
        rng, checked = random.Random(SEED), 0
        for _ in range(3000):
            document = value(rng, 3)
            if not isinstance(document, (dict, list)) or not document or not no_nested_list(document):
                continue
            text = miniyaml.dumps(document)
            with self.subTest(document=document):
                self.assertEqual(miniyaml.loads(text), document)
                self.assertEqual(miniyaml.dumps(miniyaml.loads(text)), text)
            checked += 1
        self.assertGreater(checked, 500)

    def test_loads_of_arbitrary_text_raises_only_yamlerror_and_what_it_accepts_is_stable(self):
        rng, accepted = random.Random(SEED + 1), 0
        pieces = ["a", "b", ":", ": ", "- ", "  ", "\n", '"', '"x"', "[]", "{}", "null", "true", "12", "#", "\t", " ", "-"]
        for _ in range(6000):
            text = "".join(rng.choice(pieces) for _ in range(rng.randrange(1, 14)))
            try:
                loaded = miniyaml.loads(text)
            except miniyaml.YamlError:
                continue
            accepted += 1
            if isinstance(loaded, (dict, list)) and loaded:
                self.assertEqual(miniyaml.loads(miniyaml.dumps(loaded)), loaded, text)
        self.assertGreater(accepted, 10)


class GlobSuffixSearch(unittest.TestCase):
    """detect._segment_can_end_with(glob, suffix) says whether some name the glob matches ends with the suffix.

    Checked against every name of up to 7 letters over {a, b, c} (a third letter, standing for any other character)
    for every glob of up to 4 characters over {a, b, *, ?} and every suffix of up to 3 letters over {a, b}: 5100 cases."""

    def test_it_agrees_with_listing_every_name_in_the_domain(self):
        def strings(alphabet, longest):
            for size in range(longest + 1):
                for chosen in itertools.product(alphabet, repeat=size):
                    yield "".join(chosen)

        names = list(strings("abc", 7))
        cases = 0
        for glob in strings("ab*?", 4):
            for suffix in strings("ab", 3):
                if not glob:
                    continue
                wanted = any(name.endswith(suffix) and fnmatch.fnmatchcase(name, glob) for name in names)
                self.assertEqual(detect._segment_can_end_with(glob, suffix), wanted, (glob, suffix))
                cases += 1
        self.assertEqual(cases, 5100)


def load(check):
    path = script_of(check)
    spec = importlib.util.spec_from_file_location("inv_" + check.replace("-", "_"), path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class ReadingShortcutsKeepTheFindings(unittest.TestCase):
    """The checks skip the walk of a file that cannot have a finding (no second `except`; no `__init__`).
    Each file's result must be the one the full walk gives, on every Python file of this repository."""

    def files(self):
        return sorted(path for path in ROOT.rglob("*.py") if ".git" not in path.parts and "__pycache__" not in path.parts)

    def test_py_err_005_and_py_init_001_give_the_full_walk_result_on_every_file(self):
        class Options:
            max = 15

        for check in ("py-err-005", "py-init-001"):
            module = load(check)
            for path in self.files():
                with self.subTest(check=check, path=str(path.relative_to(ROOT))):
                    source = path.read_bytes()
                    self.assertEqual(module.check_file(str(path), Options), module.find(ast.parse(source), Options))

    def test_a_fullwidth_spelling_of_init_is_still_the_constructor(self):
        # Python normalises identifiers (NFKC), so `__` followed by the fullwidth letters of init and `__` is `__init__`.
        text = ("class A:\n    def __\uff49\uff4e\uff49\uff54__(self):\n        self.x = 1\n\n\n"
                "class B(A):\n    def __\uff49\uff4e\uff49\uff54__(self):\n        self.y = 2\n")
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "m.py"
            path.write_text(text, encoding="utf-8")
            found = load("py-init-001").check_file(str(path), None)
        self.assertEqual([line for line, _ in found], [7])

    def test_one_except_keyword_can_never_be_a_finding(self):
        module = load("py-err-005")
        self.assertEqual(module.find(ast.parse("try:\n    pass\nexcept Exception:\n    pass\n"), None), [])


try:
    import hypothesis
    from hypothesis import given, settings, strategies as st
    from hypothesis.configuration import set_hypothesis_home_dir

    set_hypothesis_home_dir(tempfile.mkdtemp(prefix="hypothesis-"))  # its cache must not land in the repository
except ImportError:  # pragma: no cover
    hypothesis = None


@unittest.skipIf(hypothesis is None, "hypothesis is not installed")
class MiniyamlWithHypothesis(unittest.TestCase):
    def test_round_trip(self):
        keys = st.from_regex(r"[A-Za-z][A-Za-z0-9_-]{0,6}", fullmatch=True)
        scalars = st.one_of(st.none(), st.booleans(), st.integers(), st.text(max_size=12))
        items = st.one_of(scalars, st.dictionaries(keys, scalars, max_size=3))
        documents = st.one_of(st.dictionaries(keys, st.one_of(scalars, st.lists(items, max_size=3)), min_size=1, max_size=4),
                              st.lists(items, min_size=1, max_size=4))

        @settings(max_examples=500, deadline=None, database=None)
        @given(documents)
        def check(document):
            text = miniyaml.dumps(document)
            self.assertEqual(miniyaml.loads(text), document)
            self.assertEqual(miniyaml.dumps(miniyaml.loads(text)), text)

        check()


if __name__ == "__main__":
    unittest.main()
