"""A shopping cart: lines of (sku, unit_price, qty). Money is integer satang."""


class Cart:
    def __init__(self):
        self._lines = []

    def add(self, sku, unit_price, qty=1):
        if not isinstance(unit_price, int) or unit_price < 0:
            raise ValueError("unit_price must be a non-negative integer number of satang")
        if not isinstance(qty, int) or qty < 1:
            raise ValueError("qty must be a positive integer")
        self._lines.append((sku, unit_price, qty))

    def lines(self):
        """The lines as (sku, unit_price, qty) tuples, in the order they were added."""
        return list(self._lines)

    def subtotal(self):
        """Sum of unit_price * qty over all lines, in satang."""
        return sum(price * qty for _, price, qty in self._lines)
