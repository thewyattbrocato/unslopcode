"""One construct per function, the cognitive complexity worked out by hand from the published rules.

Each `# cc=N` is the expected score of the function defined on that line.
"""


def straight(a):  # cc=0
    return a


def one_if(a):  # cc=1
    if a:
        return 1
    return 0


def if_else(a):  # cc=2
    if a:
        return 1
    else:
        return 0


def elif_chain(a):  # cc=3
    if a == 1:
        return 1
    elif a == 2:
        return 2
    else:
        return 3


def if_inside_else(a, b):  # cc=4
    if a:
        pass
    else:
        if b:
            pass


def nested_ifs(a, b):  # cc=3
    if a:
        if b:
            return 1
    return 0


def loop_in_if(a, rows):  # cc=6
    if a:
        for row in rows:
            if row:
                return row
    return None


def while_in_for(items):  # cc=3
    for item in items:
        while item:
            item -= 1


def loop_else(items):  # cc=1
    for item in items:
        pass
    else:
        return None


async def async_for(stream):  # cc=3
    async for item in stream:
        if item:
            return item


def boolean_runs(a, b, c, d, e):  # cc=3
    return a and b and c or d or e and a


def one_run(a, b, c):  # cc=1
    return a or b or c


def condition_with_group(a, b, c):  # cc=3
    if a and (b or c):
        return 1
    return 0


def same_operator_in_parentheses(a, b, c):  # cc=2
    if a and (b and c):
        return 1
    return 0


def not_is_free(a, b):  # cc=2
    if not (a and b):
        return 1
    return 0


def ternary(a):  # cc=1
    return 1 if a else 0


def nested_ternary(a, b):  # cc=3
    return 1 if a else (2 if b else 3)


def catches(path):  # cc=4
    try:
        return open(path)
    except FileNotFoundError:
        return None
    except OSError:
        if path:
            return None
    finally:
        pass


def except_in_a_loop(items):  # cc=3
    for item in items:
        try:
            return item
        except ValueError:
            return None


def try_is_free(path):  # cc=0
    try:
        return path
    finally:
        path = None


def with_is_free(path):  # cc=1
    with open(path) as handle:
        if handle:
            return handle.read()


def nested_function(items):  # cc=2
    def inner(item):
        if item:
            return 1
        return 0

    return [inner(i) for i in items]


def lambda_nests(items):  # cc=2
    return sorted(items, key=lambda i: 0 if i else 1)


def comprehension_is_free(rows):  # cc=0
    return [row.name for row in rows if row.ok]


class Box:
    def pick(self, a):  # cc=1
        if a:
            return 1
        return 0


def white_paper_example(a, b, c):  # cc=9
    try:
        if a:
            for i in range(10):
                while b:
                    pass
    except (ValueError, KeyError):
        if c:
            pass


def try_else_and_finally_add_no_nesting(a, b):  # cc=3
    try:
        pass
    except ValueError:
        pass
    else:
        if a:
            pass
    finally:
        if b:
            pass


def while_header_counts(a, b):  # cc=2
    while a and b:
        pass


def for_header_counts(p, q, r):  # cc=2
    for x in (p if q else r):
        pass


def elif_condition_counts(a, b, c):  # cc=4
    if a:
        pass
    elif b and c:
        pass
    else:
        pass
