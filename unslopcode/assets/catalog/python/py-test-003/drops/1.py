import pytest


def test_bad():
    with pytest.raises(ValueError, match="bad value"):
        parse("x")
