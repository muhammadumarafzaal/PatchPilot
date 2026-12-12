from textkit import truncate


def test_truncate_respects_width():
    assert truncate("abcdefghij", 6) == "abc..."
    assert len(truncate("x" * 50, 10)) == 10


def test_truncate_custom_suffix():
    assert truncate("hello world", 7, suffix="~") == "hello ~"
