def order_total(prices):
    subtotal = sum(prices)
    tax = subtotal * 2 // 10  # hit
    return subtotal


def read_text(path):
    try:
        with open(path) as handle:
            return handle.read()
    except OSError as error:  # hit
        return ""
