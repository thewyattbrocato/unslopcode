import datetime
from datetime import datetime as dt


def stamps(ts):
    created = datetime.datetime.now()  # hit
    legacy = datetime.datetime.utcnow()  # hit
    local = datetime.datetime.fromtimestamp(ts)  # hit
    old = datetime.datetime.utcfromtimestamp(ts)  # hit
    fixed = datetime.datetime(2026, 1, 1)  # hit
    short = dt.now()  # hit
    unset = datetime.datetime.now(tz=None)  # hit
    return created, legacy, local, old, fixed, short, unset
