"""Clock abstraction so tests can control time."""
from datetime import datetime


class Clock:
    def now(self):
        return datetime.now()


class FakeClock:
    def __init__(self, start):
        self._now = start

    def now(self):
        return self._now

    def set(self, value):
        self._now = value
