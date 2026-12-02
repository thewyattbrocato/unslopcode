"""Keep the slow in-test mutant runs out of the default check, and give each harness one cheap control that stays in.

A mutant harness (`test_*mutants*.py`) plants a few hundred one-place edits in throwaway copies of the project and runs
tests against each copy. That is what `make mutants` is for. In the default run (`make check`) only the harness's control
runs: one planted edit that its named test must notice, and the same test passing with no edit. A harness that stopped
working (an edit that no longer applies, a runner that always says "pass") fails that control at once.

`make mutants` sets RUN_MUTANTS=1; any value other than "" or "0" turns the slow tests on.
"""
# Assisted-by: Claude Code (agent worker), approved by the project owner
import contextlib
import os
import unittest
from pathlib import Path
from typing import Callable, Iterator

FULL = os.environ.get("RUN_MUTANTS", "") not in ("", "0")
SKIP_REASON = "slow: the full mutant run is `make mutants`"

full_only = unittest.skipUnless(FULL, SKIP_REASON)


@contextlib.contextmanager
def planted(path: Path, old: str, new: str) -> Iterator[None]:
    """Replace `old` (which must occur exactly once) by `new` in the file, and put the file back afterwards."""
    original = path.read_text(encoding="utf-8")
    if original.count(old) != 1:
        raise AssertionError("the mutant must change exactly one place")
    path.write_text(original.replace(old, new), encoding="utf-8")
    try:
        yield
    finally:
        path.write_text(original, encoding="utf-8")


def control(case: unittest.TestCase, path: Path, old: str, new: str, passes: Callable[[], bool]) -> None:
    """`passes()` runs the tests named for one mutant and says whether they pass; they must pass, then fail with the edit."""
    case.assertTrue(passes(), "the named tests must pass in the copy before any edit")
    with planted(path, old, new):
        case.assertFalse(passes(), "survived: the harness did not notice a planted edit")
