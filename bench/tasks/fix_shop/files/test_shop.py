from shop import Cart


def test_subtotal():
    cart = Cart()
    cart.add("pen", 1.50, 2)
    assert cart.subtotal() == 3.0
