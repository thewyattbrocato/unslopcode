import unittest
from unittest import mock

import pytest

from inventory import parse_line, serve, sync


@pytest.fixture
def test_inventory_file(tmp_path):
    return tmp_path / "inventory.txt"


def test_parse_line_value():
    assert parse_line("apples=3") == ("apples", 3)


def test_parse_line_rejects_missing_count():
    with pytest.raises(ValueError):
        parse_line("apples=")


def test_sync_calls_store():
    store = mock.Mock()
    sync(store)
    store.save.assert_called_once_with()


def check_round_trip(text):
    assert "=".join(map(str, parse_line(text))) == text


def test_round_trip():
    check_round_trip("apples=3")


def test_handler_registration():
    routes = {}

    def test():
        return "ok"

    serve(routes, test)
    assert routes["/test"] is test


class ParseLineTest(unittest.TestCase):
    def test_spaces(self):
        self.assertEqual(parse_line(" apples = 3 "), ("apples", 3))
