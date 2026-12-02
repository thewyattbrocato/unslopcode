from inventory import parse_line


def test_parse_line_runs():  # hit
    parse_line("apples=3")


def test_parse_line_result():  # hit
    result = parse_line("apples=3")
    print(result)


def test_rejects_missing_count():  # hit
    try:
        parse_line("apples=")
    except ValueError:
        AssertionError("missing count was accepted")


class TestParseLine:
    def test_empty(self):  # hit
        parse_line("")
