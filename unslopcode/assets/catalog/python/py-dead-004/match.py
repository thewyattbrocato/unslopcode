class Service:
    def start(self):
        return 1

    def stop(self):  # hit
        return 2


def used():
    return 1


def legacy_total(prices):  # hit
    return sum(prices)


class Unused:  # hit
    pass


Service().start()
used()
