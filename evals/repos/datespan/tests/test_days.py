from datetime import date

from datespan import is_weekend, next_business_day


def test_weekday_is_not_weekend():
    assert not is_weekend(date(2024, 3, 6))  # Wednesday


def test_sunday_is_weekend():
    assert is_weekend(date(2024, 3, 10))


def test_next_business_day_midweek():
    assert next_business_day(date(2024, 3, 5)) == date(2024, 3, 6)
