import os


def total(prices, tax):
    return sum(prices) * (1 + tax)


def first(items):
    unused_here = len(items)
    for item in items:
        return item
    return None


def stop_early(_signal, handler):
    return handler


def helper():
    return 1


print(total([1, 2], 0.2), first([3]), stop_early(None, print))
