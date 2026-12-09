import datetime
from datetime import date, datetime as dt, timezone


def stamps(value):
    first = date.today()  # hit
    second = datetime.date.today()  # hit
    third = dt.now()  # hit
    return first, second, third, value
