from datespan import format_duration, parse_duration


def test_parse_minutes():
    assert parse_duration("1h30m") == 5400
    assert parse_duration("2m") == 120


def test_roundtrip():
    for s in (59, 61, 3599, 3661, 7322):
        assert parse_duration(format_duration(s)) == s
