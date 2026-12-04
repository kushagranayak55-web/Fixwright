from datetime import datetime

from scheduler.core import next_run
from scheduler.jobs import DailyJob


def test_before_time_runs_today():
    assert next_run(datetime(2026, 3, 10, 8, 59), 9) == datetime(2026, 3, 10, 9, 0)


def test_exactly_on_time_runs_tomorrow():
    assert next_run(datetime(2026, 3, 10, 9, 0, 0), 9) == datetime(2026, 3, 11, 9, 0)


def test_after_time_runs_tomorrow():
    assert next_run(datetime(2026, 3, 10, 9, 0, 1), 9) == datetime(2026, 3, 11, 9, 0)


def test_job_next_after():
    job = DailyJob("report", 9)
    assert job.next_after(datetime(2026, 3, 10, 9, 0)) == datetime(2026, 3, 11, 9, 0)
