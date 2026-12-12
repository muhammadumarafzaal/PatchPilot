from textkit import slugify


def test_slugify_collapses_separators():
    assert slugify("Hello, World!") == "hello-world"
    assert slugify("a -- b") == "a-b"
    assert slugify("x  y", sep="_") == "x_y"
