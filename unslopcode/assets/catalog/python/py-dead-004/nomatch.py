import os

import handlers


class Service:
    def start(self):
        return 1

    def stop(self):
        return 2


def total(prices):
    scratch = 0
    return sum(prices)


def on_cancel():
    return 3


def main():
    service = Service()
    service.start()
    service.stop()
    getattr(handlers, "on_cancel")()
    return total([1, 2])


main()
