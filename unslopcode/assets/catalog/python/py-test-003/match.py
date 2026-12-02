import unittest

import pytest


def boom():
    raise ValueError("bad")


def test_broad():
    with pytest.raises(Exception):  # hit
        boom()
    with pytest.raises(BaseException):  # hit
        boom()


def test_no_message():
    with pytest.raises(ValueError):  # hit
        boom()
    with pytest.raises(OSError):  # hit
        boom()


def test_extra_statements():
    with pytest.raises(ValueError, match="bad"):  # hit
        value = 1
        boom()


class Case(unittest.TestCase):
    def test_blind(self):
        self.assertRaises(Exception, boom)  # hit
        with self.assertRaises(Exception):  # hit
            boom()
