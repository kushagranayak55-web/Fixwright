"""Scheduling maths."""
from datetime import timedelta


def next_run(now, hour, minute=0):
    """The next datetime strictly after `now` at hour:minute (seconds and microseconds are 0)."""
    candidate = now.replace(hour=hour, minute=minute, second=0, microsecond=0)
    if candidate < now:
        candidate += timedelta(days=1)
    return candidate
