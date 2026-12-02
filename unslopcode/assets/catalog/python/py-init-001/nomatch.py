"""Subclasses that run the parent __init__, or whose parent this check cannot see into."""
from dataclasses import dataclass
from typing import overload

from elsewhere import Base


class Account:
    def __init__(self, owner):
        self.owner = owner
        self.balance = 0


class Savings(Account):
    def __init__(self, owner, rate):
        super().__init__(owner)
        self.rate = rate


class Checking(Account):
    def __init__(self, owner, fee):
        Account.__init__(self, owner)
        self.fee = fee


class Joint(Account):
    def __init__(self, owner, other):
        super(Joint, self).__init__(owner)
        self.other = other


class Maybe(Account):
    def __init__(self, owner, skip):
        if not skip:
            super().__init__(owner)


class Inherits(Account):
    pass


class Abstract:
    def __init__(self):
        """Nothing to set up."""


class Concrete(Abstract):
    def __init__(self, size):
        self.size = size


class NoInit:
    kind = "plain"


class Child(NoInit):
    def __init__(self, size):
        self.size = size


class External(Base):
    def __init__(self, size):
        self.size = size


@dataclass
class Point:
    x: int = 0


class Spot(Point):
    def __init__(self, x, label):
        self.x = x
        self.label = label


class Twice:
    def __init__(self):
        self.one = 1


class Twice:
    def __init__(self):
        self.two = 2


class Reuses(Twice):
    def __init__(self):
        self.three = 3


class Bound(Account):
    def __init__(self, owner):
        setup = super().__init__
        setup(owner)


class Cycle(Loop):
    def __init__(self):
        self.x = 1


class Loop(Cycle):
    pass


class Sized(Account):
    @overload
    def __init__(self, owner: int) -> None: ...

    @overload
    def __init__(self, owner: str) -> None: ...

    def __init__(self, owner):
        super().__init__(owner)
        self.size = 1


class Template:
    def __init__(self):
        raise NotImplementedError("subclasses set themselves up")


class Implementation(Template):
    def __init__(self):
        self.ready = True


class Redefined(Account):
    def __init__(self, owner):
        self.owner = owner

    def __init__(self, owner):
        super().__init__(owner)


class StubsOnly(Account):
    @overload
    def __init__(self, owner: int) -> None: ...

    @overload
    def __init__(self, owner: str) -> None: ...
