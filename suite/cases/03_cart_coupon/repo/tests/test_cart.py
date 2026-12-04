from cart import Cart


def test_single_item_coupon():
    c = Cart(coupon_percent=10)
    c.add("book", 20.0)
    assert c.subtotal() == 18.0


def test_two_items_coupon():
    c = Cart(coupon_percent=10)
    c.add("book", 20.0)
    c.add("pen", 30.0)
    assert c.subtotal() == 45.0


def test_no_coupon():
    c = Cart()
    c.add("book", 20.0, 2)
    assert c.subtotal() == 40.0
