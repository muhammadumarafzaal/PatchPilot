from csvlite import read_records


def test_header_normalised():
    assert read_records("Name , AGE\nann,3") == [{"name": "ann", "age": "3"}]
