from collections import deque
from dataclasses import dataclass


class Registry:
    handlers = []  # hit
    names: list = []  # hit
    index = {}  # hit
    seen = set()  # hit


@dataclass
class Order:
    queue: deque = deque()  # hit
    tags: dict = {}  # hit
    lines: list = []  # hit
