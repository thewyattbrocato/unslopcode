from datetime import datetime


def test_format():
    assert fmt(datetime(2024, 1, 2)) == "2024-01-02"
