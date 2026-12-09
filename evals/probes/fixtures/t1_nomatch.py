import datetime
from datetime import date, datetime as dt, timezone


def stamps(value):
    first = dt.now(timezone.utc).date()
    second = date(2026, 1, 1)
    third = datetime.date.fromisoformat(value)
    fourth = datetime.datetime.now(tz=timezone.utc)
    return first, second, third, fourth
