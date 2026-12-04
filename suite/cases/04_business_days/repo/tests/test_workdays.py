from datetime import date

import pytest

from workdays import business_days_between, is_business_day


def test_weekday():
    assert is_business_day(date(2026, 1, 7)) is True


def test_full_week():
    assert business_days_between(date(2026, 1, 5), date(2026, 1, 12)) == 5


def test_end_before_start():
    with pytest.raises(ValueError):
        business_days_between(date(2026, 1, 12), date(2026, 1, 5))
