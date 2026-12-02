def add_tag(tag, tags=[]):  # hit
    tags.append(tag)
    return tags


def merge(update, base={}):  # hit
    base.update(update)
    return base


def visit(node, seen=set()):  # hit
    seen.add(node)
    return seen
