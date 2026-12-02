def apply_discount(order, rate):
    print("DEBUG order", order)  # hit
    total = order.total * (1 - rate)
    print(f"total={total}")  # hit
    return total
