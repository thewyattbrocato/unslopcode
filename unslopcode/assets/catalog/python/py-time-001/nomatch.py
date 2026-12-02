import datetime
from datetime import timezone


def stamps(ts):
    created = datetime.datetime.now(timezone.utc)
    local = datetime.datetime.fromtimestamp(ts, tz=timezone.utc)
    fixed = datetime.datetime(2026, 1, 1, tzinfo=timezone.utc)
    today = datetime.date.today()
    delta = datetime.timedelta(days=1)
    return created, local, fixed, today, delta
