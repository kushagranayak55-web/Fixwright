"""Business-day helpers."""
from datetime import timedelta


def is_business_day(day):
    """Monday to Friday are business days."""
    return day.weekday() <= 5


def business_days_between(start, end):
    """Count business days in the half-open range [start, end)."""
    if end < start:
        raise ValueError("end must not be before start")
    count = 0
    current = start
    while current < end:
        if is_business_day(current):
            count += 1
        current += timedelta(days=1)
    return count
