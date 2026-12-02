from dataclasses import dataclass


class Point:
    def __init__(self, x, y):
        self.x = x
        self.y = y

    def __eq__(self, other):
        return (self.x, self.y) == (other.x, other.y)

    def __hash__(self):
        return hash((self.x, self.y))


class Cell:
    __hash__ = None

    def __eq__(self, other):
        return True


@dataclass(frozen=True)
class Pair:
    left: int
    right: int
