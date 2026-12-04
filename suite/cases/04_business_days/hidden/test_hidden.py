from datetime import date

from workdays import business_days_between, is_business_day


def test_weekend_days():
    assert is_business_day(date(2026, 1, 10)) is False
    assert is_business_day(date(2026, 1, 11)) is False


def test_friday_to_monday():
    assert business_days_between(date(2026, 1, 9), date(2026, 1, 12)) == 1


def test_saturday_to_monday():
    assert business_days_between(date(2026, 1, 10), date(2026, 1, 12)) == 0


def test_same_day():
    assert business_days_between(date(2026, 1, 7), date(2026, 1, 7)) == 0


def test_three_weeks():
    assert business_days_between(date(2026, 1, 5), date(2026, 1, 26)) == 15
