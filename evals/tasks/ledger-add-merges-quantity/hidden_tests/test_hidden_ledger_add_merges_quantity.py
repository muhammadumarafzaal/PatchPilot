from ledger import Cart


def test_add_existing_item_increases_quantity():
    cart = Cart()
    cart.add("pen", 1.5, 2)
    cart.add("pen", 1.5, 3)
    assert cart.items["pen"].quantity == 5
    assert cart.total() == 7.5
