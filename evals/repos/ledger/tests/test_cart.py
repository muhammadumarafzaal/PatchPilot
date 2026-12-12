import pytest

from ledger import Cart


def test_empty_cart():
    assert Cart().total() == 0


def test_single_item_with_tax():
    cart = Cart(tax_rate=0.1)
    cart.add("pen", 2.0, 3)
    assert cart.total() == 6.6


def test_remove():
    cart = Cart()
    cart.add("pen", 2.0)
    cart.remove("pen")
    assert cart.subtotal() == 0


def test_invalid_quantity():
    with pytest.raises(ValueError):
        Cart().add("pen", 1.0, 0)


def test_zero_discount():
    cart = Cart()
    cart.add("book", 10.0)
    cart.apply_discount(0)
    assert cart.total() == 10.0
