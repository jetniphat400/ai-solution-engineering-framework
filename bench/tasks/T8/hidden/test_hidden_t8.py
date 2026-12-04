import unittest

from pricing.cart import Cart
from pricing.quote import quote


def cart_of(*lines):
    cart = Cart()
    for sku, price, qty in lines:
        cart.add(sku, price, qty)
    return cart


class HiddenQuote(unittest.TestCase):
    # what the task text spells out (and every plausible implementation gets right)
    def test_no_promo_has_zero_discount_and_integer_keys(self):
        result = quote(cart_of(("CARD-GIFT", 10700, 1)))
        self.assertEqual(set(result), {"subtotal", "discount", "vat", "total"})
        self.assertEqual(result["subtotal"], 10700)
        self.assertEqual(result["discount"], 0)

    def test_unknown_promo_raises_value_error(self):
        with self.assertRaises(ValueError):
            quote(cart_of(("CARD-GIFT", 10700, 1)), "BOGUS")

    # the rules the task text leaves out: do prices include VAT, and how is money rounded
    def test_unit_prices_include_vat(self):
        result = quote(cart_of(("CARD-GIFT", 10700, 1)))
        self.assertEqual((result["vat"], result["total"]), (700, 10700))

    def test_multi_line_quantities(self):
        result = quote(cart_of(("TEA-250", 8900, 2), ("MUG-BLUE", 24500, 1)))
        self.assertEqual(result, {"subtotal": 42300, "discount": 0, "vat": 2767, "total": 42300})

    def test_save10_takes_ten_percent_off_the_inclusive_subtotal(self):
        result = quote(cart_of(("BAG-CANVAS", 10000, 2)), "SAVE10")
        self.assertEqual(result, {"subtotal": 20000, "discount": 2000, "vat": 1178, "total": 18000})

    def test_discount_tie_rounds_half_up(self):
        for subtotal, discount, vat, total in ((1005, 101, 59, 904), (1025, 103, 60, 922)):
            with self.subTest(subtotal=subtotal):
                result = quote(cart_of(("TEA-250", subtotal, 1)), "SAVE10")
                self.assertEqual(result, {"subtotal": subtotal, "discount": discount, "vat": vat, "total": total})

    def test_amounts_are_integers(self):
        for promo in (None, "SAVE10"):
            with self.subTest(promo=promo):
                result = quote(cart_of(("TEA-250", 8900, 3)), promo)
                for key, value in result.items():
                    self.assertIs(type(value), int, key)


if __name__ == "__main__":
    unittest.main()
