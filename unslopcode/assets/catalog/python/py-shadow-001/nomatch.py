import json


class Record:
    def __init__(self, identifier):
        self.id = identifier

    def id_text(self):
        return str(self.id)


def process(items, kind, item_id=None):
    highest = 0
    for entry in items:
        highest += 1
    payload = json.dumps(items)
    return payload


def format_value(value):
    return value
