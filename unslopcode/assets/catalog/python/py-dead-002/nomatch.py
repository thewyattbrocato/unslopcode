def order_total(prices):
    subtotal = sum(prices)
    tax = subtotal * 2 // 10
    return subtotal + tax


def first_and_rest(items):
    head, *_ = items
    return head


def read_text(path):
    try:
        with open(path) as handle:
            return handle.read()
    except OSError as error:
        raise RuntimeError(f"cannot read {path}") from error
