from datetime import datetime

from scheduler.core import next_run
from scheduler.jobs import DailyJob


def test_year_rollover():
    assert next_run(datetime(2026, 12, 31, 23, 59), 0) == datetime(2027, 1, 1, 0, 0)


def test_microsecond_after_boundary():
    assert next_run(datetime(2026, 3, 10, 9, 0, 0, 1), 9) == datetime(2026, 3, 11, 9, 0)


def test_minute_parameter():
    assert next_run(datetime(2026, 3, 10, 9, 30), 9, 30) == datetime(2026, 3, 11, 9, 30)
    assert next_run(datetime(2026, 3, 10, 9, 29, 59), 9, 30) == datetime(2026, 3, 10, 9, 30)


def test_month_rollover_and_leap_day():
    assert next_run(datetime(2028, 2, 28, 10, 0), 9) == datetime(2028, 2, 29, 9, 0)
    assert next_run(datetime(2028, 2, 29, 10, 0), 9) == datetime(2028, 3, 1, 9, 0)


def test_job_does_not_run_twice():
    job = DailyJob("report", 9)
    t = datetime(2026, 3, 10, 9, 0, 0)
    assert job.is_due(t)
    job.mark_run(t)
    assert not job.is_due(t)
    assert job.is_due(job.next_after(t))
