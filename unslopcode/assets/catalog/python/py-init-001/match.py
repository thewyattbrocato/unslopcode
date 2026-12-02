"""Subclasses whose __init__ never runs the __init__ of a class defined in this file."""
from typing import overload


class Account:
    def __init__(self, owner):
        self.owner = owner
        self.balance = 0


class Savings(Account):
    def __init__(self, owner, rate):  # hit
        self.rate = rate


class Student(Savings):
    def __init__(self, owner, rate, school):  # hit
        self.school = school


class Ledger:
    def __init__(self):
        self.rows = []


class Audit(Ledger):
    def __init__(self, auditor):  # hit
        self.auditor = auditor
        self.reset()

    def reset(self):
        self.seen = set()


class Mid(Account):
    pass


class Leaf(Mid):
    def __init__(self, owner, tags):  # hit
        self.tags = tags


class Reader:
    def __init__(self, path):
        """Remember where to read from."""
        self.path = path


class Csv(Reader):
    def __init__(self, path, delimiter):  # hit
        self.delimiter = delimiter


class Marker:
    pass


class Joint(Marker, Account):
    def __init__(self, first, second):  # hit
        self.second = second


class Shape:
    @overload
    def __init__(self, size: int) -> None: ...

    @overload
    def __init__(self, size: str) -> None: ...

    def __init__(self, size):
        self.size = size


class Square(Shape):
    def __init__(self, size):  # hit
        self.name = "square"
