from dataclasses import dataclass, field


def add_tag(tag, tags=None):
    tags = [] if tags is None else tags
    tags.append(tag)
    return tags


def scale(point, origin=(0, 0)):
    return point[0] - origin[0], point[1] - origin[1]


@dataclass
class Basket:
    items: list = field(default_factory=list)
