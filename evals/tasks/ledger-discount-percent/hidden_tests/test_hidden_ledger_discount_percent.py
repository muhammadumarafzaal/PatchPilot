from ledger import Cart


def test_discount_is_percentage():
    cart = Cart()
    cart.add("book", 200.0)
    cart.apply_discount(10)
    assert cart.total() == 180.0


def test_discount_then_tax():
    cart = Cart(tax_rate=0.5)
    cart.add("lamp", 40.0)
    cart.apply_discount(25)
    assert cart.total() == 45.0
