from cart import Cart


def test_three_items_with_quantity():
    c = Cart(coupon_percent=50)
    c.add("a", 10.0, 2)
    c.add("b", 5.0, 4)
    c.add("c", 20.0)
    assert c.subtotal() == 30.0


def test_full_coupon():
    c = Cart(coupon_percent=100)
    c.add("a", 10.0)
    c.add("b", 10.0)
    assert c.subtotal() == 0.0


def test_tax_after_coupon():
    c = Cart(coupon_percent=20)
    c.add("a", 60.0)
    c.add("b", 40.0)
    assert c.total(tax_rate=0.1) == 88.0


def test_empty_cart():
    assert Cart(coupon_percent=10).total(0.2) == 0.0
