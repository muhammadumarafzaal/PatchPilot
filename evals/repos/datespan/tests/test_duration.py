import pytest

from datespan import format_duration, parse_duration


def test_parse_hours_and_seconds():
    assert parse_duration("2h") == 7200
    assert parse_duration("45s") == 45


def test_parse_invalid():
    with pytest.raises(ValueError):
        parse_duration("abc")


def test_format():
    assert format_duration(5400) == "1h30m"
    assert format_duration(0) == "0s"
