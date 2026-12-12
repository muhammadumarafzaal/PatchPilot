from datetime import date, timedelta


def is_weekend(day: date) -> bool:
    """True for Saturday and Sunday."""
    return day.weekday() >= 6


def next_business_day(day: date) -> date:
    """The first weekday strictly after `day`."""
    day += timedelta(days=1)
    while is_weekend(day):
        day += timedelta(days=1)
    return day


def business_days(start: date, end: date) -> int:
    """Count weekdays from start to end, both inclusive. Returns 0 if end < start."""
    if end < start:
        return 0
    count = 0
    day = start
    while day < end:
        if not is_weekend(day):
            count += 1
        day += timedelta(days=1)
    return count
