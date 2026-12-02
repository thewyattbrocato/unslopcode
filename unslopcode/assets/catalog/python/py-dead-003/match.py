def total(prices, tax):  # hit
    return sum(prices)


def first(items):
    for item in items:
        return item
        print("never reached")  # hit


print(total([1, 2], 0.2), first([3]))
