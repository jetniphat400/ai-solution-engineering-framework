import unittest

from warehouse import pricing

BOLT = {"price": 2.50, "category": "general"}
ACID = {"price": 12.00, "category": "hazmat"}


class PricingTests(unittest.TestCase):
    def test_retail_small_order(self):
        self.assertEqual(
            pricing.price_line(BOLT, 10, {"type": "retail", "country": "TH"}),
            {"subtotal": 25.0, "discount": 0.0, "tax": 1.75, "total": 26.75},
        )

    def test_partner_bulk(self):
        r = pricing.price_line(BOLT, 100, {"type": "partner", "country": "SG"})
        self.assertEqual(r["discount"], 37.5)

    def test_hazmat_handling_fee(self):
        r = pricing.price_line(ACID, 2, {"type": "retail", "country": "MY"})
        self.assertEqual(r["total"], 27.22)

    def test_invoice_line_count(self):
        r = pricing.invoice([(BOLT, 10), (ACID, 1)], {"type": "staff", "country": "TH"})
        self.assertEqual(r["line_count"], 2)


if __name__ == "__main__":
    unittest.main()
