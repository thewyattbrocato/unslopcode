import pdb  # hit


def apply_discount(order, rate):
    breakpoint()  # hit
    total = order.total * (1 - rate)
    pdb.set_trace()  # hit
    return total
