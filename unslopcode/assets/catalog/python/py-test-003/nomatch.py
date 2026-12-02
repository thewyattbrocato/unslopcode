import unittest

import pytest


def boom():
    raise ValueError("bad")


def test_specific():
    with pytest.raises(ValueError, match="bad"):
        boom()
    with pytest.raises(KeyError):
        {}["missing"]
    with pytest.raises(ZeroDivisionError):
        1 / 0


class Case(unittest.TestCase):
    def test_specific(self):
        with self.assertRaises(ValueError):
            boom()
        with self.assertRaisesRegex(ValueError, "bad"):
            boom()
