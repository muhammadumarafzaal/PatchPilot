from csvlite import parse_line


def test_doubled_quotes():
    assert parse_line('a,"say ""hi""",b') == ["a", 'say "hi"', "b"]
    assert parse_line('""""') == ['"']
