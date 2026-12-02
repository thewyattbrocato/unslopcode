from dataclasses import dataclass, field
from typing import ClassVar


class Registry:
    shared: ClassVar[list] = []
    __slots__ = ("name",)
    limits = (1, 2)
    ratio = 0.5
    label = "registry"

    def __init__(self, name):
        self.name = name
        self.handlers = []


@dataclass
class Order:
    lines: list = field(default_factory=list)
    status: str = "new"
    quantity: int = 1
