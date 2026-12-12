from ledger import format_money


def test_format_thousands():
    assert format_money(1234.5) == "$1,234.50"


def test_format_negative():
    assert format_money(-5) == "-$5.00"
