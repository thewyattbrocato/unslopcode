from inventory.sync import parse_feed


def test_parse_feed_skips_bad_lines():
    assert parse_feed("a1, 3\nbroken\nb2, x\nc3, 5") == [("a1", 3), ("c3", 5)]
