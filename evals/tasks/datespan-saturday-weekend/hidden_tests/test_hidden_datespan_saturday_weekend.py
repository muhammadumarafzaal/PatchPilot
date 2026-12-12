from datetime import date

from datespan import is_weekend, next_business_day


def test_saturday_is_weekend():
    assert is_weekend(date(2024, 3, 9))


def test_friday_next_business_day_is_monday():
    assert next_business_day(date(2024, 3, 8)) == date(2024, 3, 11)
