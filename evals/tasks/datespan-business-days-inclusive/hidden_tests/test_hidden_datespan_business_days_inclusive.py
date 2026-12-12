from datetime import date

from datespan import business_days


def test_business_days_inclusive():
    assert business_days(date(2024, 3, 4), date(2024, 3, 4)) == 1
    assert business_days(date(2024, 3, 4), date(2024, 3, 8)) == 5
    assert business_days(date(2024, 3, 6), date(2024, 3, 8)) == 3


def test_business_days_reversed():
    assert business_days(date(2024, 3, 8), date(2024, 3, 4)) == 0
