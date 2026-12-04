"""Job definitions."""
from scheduler.core import next_run


class DailyJob:
    def __init__(self, name, hour, minute=0):
        self.name = name
        self.hour = hour
        self.minute = minute
        self.last_run = None

    def next_after(self, now):
        return next_run(now, self.hour, self.minute)

    def is_due(self, now):
        """Due once `now` has reached the scheduled time of today and it has not run since."""
        scheduled = now.replace(hour=self.hour, minute=self.minute, second=0, microsecond=0)
        if now < scheduled:
            return False
        return self.last_run is None or self.last_run < scheduled

    def mark_run(self, now):
        self.last_run = now
