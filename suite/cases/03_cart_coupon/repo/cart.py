"""Shopping cart."""
from pricing import add_tax, apply_coupon


class Cart:
    def __init__(self, coupon_percent=0):
        self.items = []  # (name, unit_price, quantity)
        self.coupon_percent = coupon_percent

    def add(self, name, unit_price, quantity=1):
        self.items.append((name, unit_price, quantity))

    def subtotal(self):
        """Sum of all lines with the coupon applied."""
        total = 0.0
        for _name, price, quantity in self.items:
            total += price * quantity
            total = apply_coupon(total, self.coupon_percent)
        return round(total, 2)

    def total(self, tax_rate=0.0):
        """Subtotal (after coupon) plus tax."""
        return add_tax(self.subtotal(), tax_rate)
