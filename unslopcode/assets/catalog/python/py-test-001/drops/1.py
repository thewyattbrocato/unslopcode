def test_total():
    result = total([1, 2])
    check_equal(result, 3)


def check_equal(actual, expected):
    assert actual == expected
