from csvlite import parse_line, read_records


def test_simple():
    assert parse_line("a,b,c") == ["a", "b", "c"]


def test_quoted_delimiter():
    assert parse_line('x,"y,z"') == ["x", "y,z"]


def test_empty_fields():
    assert parse_line("a,,c") == ["a", "", "c"]


def test_records():
    assert read_records("name,age\nann,3\n\nbo,4\n") == [
        {"name": "ann", "age": "3"},
        {"name": "bo", "age": "4"},
    ]
