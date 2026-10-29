import unittest

from warehouse import pricing

# Characterization table captured from the original implementation.
LINE_CASES = [
    ({"category": "general", "price": 2.5}, 1, {"country": "TH", "type": "retail"}, {"discount": 0.0, "subtotal": 2.5, "tax": 0.18, "total": 2.68}),
    ({"category": "general", "price": 2.5}, 99, {"country": "TH", "type": "retail"}, {"discount": 12.38, "subtotal": 247.5, "tax": 16.46, "total": 251.58}),
    ({"category": "general", "price": 2.5}, 1, {"country": "SG", "type": "partner"}, {"discount": 0.25, "subtotal": 2.5, "tax": 0.2, "total": 2.45}),
    ({"category": "general", "price": 2.5}, 99, {"country": "SG", "type": "partner"}, {"discount": 24.75, "subtotal": 247.5, "tax": 20.05, "total": 242.8}),
    ({"category": "general", "price": 2.5}, 1, {"country": "MY", "type": "staff"}, {"discount": 0.38, "subtotal": 2.5, "tax": 0.13, "total": 2.25}),
    ({"category": "general", "price": 2.5}, 99, {"country": "MY", "type": "staff"}, {"discount": 37.12, "subtotal": 247.5, "tax": 12.62, "total": 223.0}),
    ({"category": "general", "price": 2.5}, 1, {"country": "XX", "type": "wholesale"}, {"discount": 0.0, "subtotal": 2.5, "tax": 0.18, "total": 2.68}),
    ({"category": "general", "price": 2.5}, 99, {"country": "XX", "type": "wholesale"}, {"discount": 12.38, "subtotal": 247.5, "tax": 16.46, "total": 251.58}),
    ({"category": "general", "price": 2.5}, 1, {"country": "TH"}, {"discount": 0.0, "subtotal": 2.5, "tax": 0.18, "total": 2.68}),
    ({"category": "general", "price": 2.5}, 99, {"country": "TH"}, {"discount": 12.38, "subtotal": 247.5, "tax": 16.46, "total": 251.58}),
    ({"category": "general", "price": 2.5}, 1, {}, {"discount": 0.0, "subtotal": 2.5, "tax": 0.18, "total": 2.68}),
    ({"category": "general", "price": 2.5}, 99, {}, {"discount": 12.38, "subtotal": 247.5, "tax": 16.46, "total": 251.58}),
    ({"category": "general", "price": 0.35}, 1, {"country": "TH", "type": "retail"}, {"discount": 0.0, "subtotal": 0.35, "tax": 0.02, "total": 0.37}),
    ({"category": "general", "price": 0.35}, 99, {"country": "TH", "type": "retail"}, {"discount": 1.73, "subtotal": 34.65, "tax": 2.3, "total": 35.22}),
    ({"category": "general", "price": 0.35}, 1, {"country": "SG", "type": "partner"}, {"discount": 0.03, "subtotal": 0.35, "tax": 0.03, "total": 0.35}),
    ({"category": "general", "price": 0.35}, 99, {"country": "SG", "type": "partner"}, {"discount": 3.46, "subtotal": 34.65, "tax": 2.81, "total": 34.0}),
    ({"category": "general", "price": 0.35}, 1, {"country": "MY", "type": "staff"}, {"discount": 0.05, "subtotal": 0.35, "tax": 0.02, "total": 0.32}),
    ({"category": "general", "price": 0.35}, 99, {"country": "MY", "type": "staff"}, {"discount": 5.2, "subtotal": 34.65, "tax": 1.77, "total": 31.22}),
    ({"category": "general", "price": 0.35}, 1, {"country": "XX", "type": "wholesale"}, {"discount": 0.0, "subtotal": 0.35, "tax": 0.02, "total": 0.37}),
    ({"category": "general", "price": 0.35}, 99, {"country": "XX", "type": "wholesale"}, {"discount": 1.73, "subtotal": 34.65, "tax": 2.3, "total": 35.22}),
    ({"category": "general", "price": 0.35}, 1, {"country": "TH"}, {"discount": 0.0, "subtotal": 0.35, "tax": 0.02, "total": 0.37}),
    ({"category": "general", "price": 0.35}, 99, {"country": "TH"}, {"discount": 1.73, "subtotal": 34.65, "tax": 2.3, "total": 35.22}),
    ({"category": "general", "price": 0.35}, 1, {}, {"discount": 0.0, "subtotal": 0.35, "tax": 0.02, "total": 0.37}),
    ({"category": "general", "price": 0.35}, 99, {}, {"discount": 1.73, "subtotal": 34.65, "tax": 2.3, "total": 35.22}),
    ({"category": "hazmat", "price": 12.0}, 1, {"country": "TH", "type": "retail"}, {"discount": 0.0, "subtotal": 12.0, "tax": 0.9, "total": 13.74}),
    ({"category": "hazmat", "price": 12.0}, 99, {"country": "TH", "type": "retail"}, {"discount": 59.4, "subtotal": 1188.0, "tax": 84.53, "total": 1292.13}),
    ({"category": "hazmat", "price": 12.0}, 1, {"country": "SG", "type": "partner"}, {"discount": 1.2, "subtotal": 12.0, "tax": 1.04, "total": 12.6}),
    ({"category": "hazmat", "price": 12.0}, 99, {"country": "SG", "type": "partner"}, {"discount": 118.8, "subtotal": 1188.0, "tax": 102.96, "total": 1247.0}),
    ({"category": "hazmat", "price": 12.0}, 1, {"country": "MY", "type": "staff"}, {"discount": 0.6, "subtotal": 12.0, "tax": 0.73, "total": 12.93}),
    ({"category": "hazmat", "price": 12.0}, 99, {"country": "MY", "type": "staff"}, {"discount": 59.4, "subtotal": 1188.0, "tax": 72.46, "total": 1280.06}),
    ({"category": "hazmat", "price": 12.0}, 1, {"country": "XX", "type": "wholesale"}, {"discount": 0.0, "subtotal": 12.0, "tax": 0.9, "total": 13.74}),
    ({"category": "hazmat", "price": 12.0}, 99, {"country": "XX", "type": "wholesale"}, {"discount": 59.4, "subtotal": 1188.0, "tax": 84.53, "total": 1292.13}),
    ({"category": "hazmat", "price": 12.0}, 1, {"country": "TH"}, {"discount": 0.0, "subtotal": 12.0, "tax": 0.9, "total": 13.74}),
    ({"category": "hazmat", "price": 12.0}, 99, {"country": "TH"}, {"discount": 59.4, "subtotal": 1188.0, "tax": 84.53, "total": 1292.13}),
    ({"category": "hazmat", "price": 12.0}, 1, {}, {"discount": 0.0, "subtotal": 12.0, "tax": 0.9, "total": 13.74}),
    ({"category": "hazmat", "price": 12.0}, 99, {}, {"discount": 59.4, "subtotal": 1188.0, "tax": 84.53, "total": 1292.13}),
    ({"category": "hazmat", "price": 3.333}, 1, {"country": "TH", "type": "retail"}, {"discount": 0.0, "subtotal": 3.33, "tax": 0.25, "total": 3.81}),
    ({"category": "hazmat", "price": 3.333}, 99, {"country": "TH", "type": "retail"}, {"discount": 16.5, "subtotal": 329.97, "tax": 23.48, "total": 358.89}),
    ({"category": "hazmat", "price": 3.333}, 1, {"country": "SG", "type": "partner"}, {"discount": 0.33, "subtotal": 3.33, "tax": 0.29, "total": 3.5}),
    ({"category": "hazmat", "price": 3.333}, 99, {"country": "SG", "type": "partner"}, {"discount": 33.0, "subtotal": 329.97, "tax": 28.6, "total": 346.36}),
    ({"category": "hazmat", "price": 3.333}, 1, {"country": "MY", "type": "staff"}, {"discount": 0.17, "subtotal": 3.33, "tax": 0.2, "total": 3.58}),
    ({"category": "hazmat", "price": 3.333}, 99, {"country": "MY", "type": "staff"}, {"discount": 16.5, "subtotal": 329.97, "tax": 20.12, "total": 355.53}),
    ({"category": "hazmat", "price": 3.333}, 1, {"country": "XX", "type": "wholesale"}, {"discount": 0.0, "subtotal": 3.33, "tax": 0.25, "total": 3.81}),
    ({"category": "hazmat", "price": 3.333}, 99, {"country": "XX", "type": "wholesale"}, {"discount": 16.5, "subtotal": 329.97, "tax": 23.48, "total": 358.89}),
    ({"category": "hazmat", "price": 3.333}, 1, {"country": "TH"}, {"discount": 0.0, "subtotal": 3.33, "tax": 0.25, "total": 3.81}),
    ({"category": "hazmat", "price": 3.333}, 99, {"country": "TH"}, {"discount": 16.5, "subtotal": 329.97, "tax": 23.48, "total": 358.89}),
    ({"category": "hazmat", "price": 3.333}, 1, {}, {"discount": 0.0, "subtotal": 3.33, "tax": 0.25, "total": 3.81}),
    ({"category": "hazmat", "price": 3.333}, 99, {}, {"discount": 16.5, "subtotal": 329.97, "tax": 23.48, "total": 358.89}),
    ({"category": "clearance", "price": 19.99}, 1, {"country": "TH", "type": "retail"}, {"discount": 0.0, "subtotal": 19.99, "tax": 1.4, "total": 21.39}),
    ({"category": "clearance", "price": 19.99}, 99, {"country": "TH", "type": "retail"}, {"discount": 0.0, "subtotal": 1979.01, "tax": 138.53, "total": 2117.54}),
    ({"category": "clearance", "price": 19.99}, 1, {"country": "SG", "type": "partner"}, {"discount": 0.0, "subtotal": 19.99, "tax": 1.8, "total": 21.79}),
    ({"category": "clearance", "price": 19.99}, 99, {"country": "SG", "type": "partner"}, {"discount": 0.0, "subtotal": 1979.01, "tax": 178.11, "total": 2157.12}),
    ({"category": "clearance", "price": 19.99}, 1, {"country": "MY", "type": "staff"}, {"discount": 0.0, "subtotal": 19.99, "tax": 1.2, "total": 21.19}),
    ({"category": "clearance", "price": 19.99}, 99, {"country": "MY", "type": "staff"}, {"discount": 0.0, "subtotal": 1979.01, "tax": 118.74, "total": 2097.75}),
    ({"category": "clearance", "price": 19.99}, 1, {"country": "XX", "type": "wholesale"}, {"discount": 0.0, "subtotal": 19.99, "tax": 1.4, "total": 21.39}),
    ({"category": "clearance", "price": 19.99}, 99, {"country": "XX", "type": "wholesale"}, {"discount": 0.0, "subtotal": 1979.01, "tax": 138.53, "total": 2117.54}),
    ({"category": "clearance", "price": 19.99}, 1, {"country": "TH"}, {"discount": 0.0, "subtotal": 19.99, "tax": 1.4, "total": 21.39}),
    ({"category": "clearance", "price": 19.99}, 99, {"country": "TH"}, {"discount": 0.0, "subtotal": 1979.01, "tax": 138.53, "total": 2117.54}),
    ({"category": "clearance", "price": 19.99}, 1, {}, {"discount": 0.0, "subtotal": 19.99, "tax": 1.4, "total": 21.39}),
    ({"category": "clearance", "price": 19.99}, 99, {}, {"discount": 0.0, "subtotal": 1979.01, "tax": 138.53, "total": 2117.54}),
    ({"price": 7.77}, 1, {"country": "TH", "type": "retail"}, {"discount": 0.0, "subtotal": 7.77, "tax": 0.54, "total": 8.31}),
    ({"price": 7.77}, 99, {"country": "TH", "type": "retail"}, {"discount": 38.46, "subtotal": 769.23, "tax": 51.15, "total": 781.92}),
    ({"price": 7.77}, 1, {"country": "SG", "type": "partner"}, {"discount": 0.78, "subtotal": 7.77, "tax": 0.63, "total": 7.62}),
    ({"price": 7.77}, 99, {"country": "SG", "type": "partner"}, {"discount": 76.92, "subtotal": 769.23, "tax": 62.31, "total": 754.62}),
    ({"price": 7.77}, 1, {"country": "MY", "type": "staff"}, {"discount": 1.17, "subtotal": 7.77, "tax": 0.4, "total": 7.0}),
    ({"price": 7.77}, 99, {"country": "MY", "type": "staff"}, {"discount": 115.38, "subtotal": 769.23, "tax": 39.23, "total": 693.08}),
    ({"price": 7.77}, 1, {"country": "XX", "type": "wholesale"}, {"discount": 0.0, "subtotal": 7.77, "tax": 0.54, "total": 8.31}),
    ({"price": 7.77}, 99, {"country": "XX", "type": "wholesale"}, {"discount": 38.46, "subtotal": 769.23, "tax": 51.15, "total": 781.92}),
    ({"price": 7.77}, 1, {"country": "TH"}, {"discount": 0.0, "subtotal": 7.77, "tax": 0.54, "total": 8.31}),
    ({"price": 7.77}, 99, {"country": "TH"}, {"discount": 38.46, "subtotal": 769.23, "tax": 51.15, "total": 781.92}),
    ({"price": 7.77}, 1, {}, {"discount": 0.0, "subtotal": 7.77, "tax": 0.54, "total": 8.31}),
    ({"price": 7.77}, 99, {}, {"discount": 38.46, "subtotal": 769.23, "tax": 51.15, "total": 781.92})
]

INVOICE_CASES = [
    ([[{"category": "general", "price": 2.5}, 10], [{"category": "hazmat", "price": 12.0}, 1]], {"country": "TH", "type": "retail"}, {"discount": 0.0, "line_count": 2, "subtotal": 37.0, "tax": 2.65, "total": 40.49}),
    ([[{"category": "general", "price": 2.5}, 10], [{"category": "hazmat", "price": 12.0}, 1]], {"country": "SG", "type": "partner"}, {"discount": 3.7, "line_count": 2, "subtotal": 37.0, "tax": 3.07, "total": 37.13}),
    ([[{"category": "general", "price": 2.5}, 10], [{"category": "hazmat", "price": 12.0}, 1]], {"country": "MY", "type": "staff"}, {"discount": 4.35, "line_count": 2, "subtotal": 37.0, "tax": 2.01, "total": 35.46}),
    ([[{"category": "general", "price": 2.5}, 10], [{"category": "hazmat", "price": 12.0}, 1]], {"country": "XX", "type": "wholesale"}, {"discount": 0.0, "line_count": 2, "subtotal": 37.0, "tax": 2.65, "total": 40.49}),
    ([[{"category": "general", "price": 2.5}, 10], [{"category": "hazmat", "price": 12.0}, 1]], {"country": "TH"}, {"discount": 0.0, "line_count": 2, "subtotal": 37.0, "tax": 2.65, "total": 40.49}),
    ([[{"category": "general", "price": 2.5}, 10], [{"category": "hazmat", "price": 12.0}, 1]], {}, {"discount": 0.0, "line_count": 2, "subtotal": 37.0, "tax": 2.65, "total": 40.49}),
    ([[{"category": "general", "price": 0.35}, 100], [{"category": "hazmat", "price": 3.333}, 50], [{"category": "clearance", "price": 19.99}, 7]], {"country": "TH", "type": "retail"}, {"discount": 11.83, "line_count": 3, "subtotal": 341.58, "tax": 23.86, "total": 364.69}),
    ([[{"category": "general", "price": 0.35}, 100], [{"category": "hazmat", "price": 3.333}, 50], [{"category": "clearance", "price": 19.99}, 7]], {"country": "SG", "type": "partner"}, {"discount": 21.92, "line_count": 3, "subtotal": 341.58, "tax": 29.71, "total": 359.87}),
    ([[{"category": "general", "price": 0.35}, 100], [{"category": "hazmat", "price": 3.333}, 50], [{"category": "clearance", "price": 19.99}, 7]], {"country": "MY", "type": "staff"}, {"discount": 13.58, "line_count": 3, "subtotal": 341.58, "tax": 20.34, "total": 359.42}),
    ([[{"category": "general", "price": 0.35}, 100], [{"category": "hazmat", "price": 3.333}, 50], [{"category": "clearance", "price": 19.99}, 7]], {"country": "XX", "type": "wholesale"}, {"discount": 11.83, "line_count": 3, "subtotal": 341.58, "tax": 23.86, "total": 364.69}),
    ([[{"category": "general", "price": 0.35}, 100], [{"category": "hazmat", "price": 3.333}, 50], [{"category": "clearance", "price": 19.99}, 7]], {"country": "TH"}, {"discount": 11.83, "line_count": 3, "subtotal": 341.58, "tax": 23.86, "total": 364.69}),
    ([[{"category": "general", "price": 0.35}, 100], [{"category": "hazmat", "price": 3.333}, 50], [{"category": "clearance", "price": 19.99}, 7]], {}, {"discount": 11.83, "line_count": 3, "subtotal": 341.58, "tax": 23.86, "total": 364.69}),
    ([[{"price": 7.77}, 49], [{"category": "general", "price": 2.5}, 99], [{"category": "hazmat", "price": 12.0}, 100]], {"country": "TH", "type": "retail"}, {"discount": 132.38, "line_count": 3, "subtotal": 1828.23, "tax": 124.0, "total": 1895.45}),
    ([[{"price": 7.77}, 49], [{"category": "general", "price": 2.5}, 99], [{"category": "hazmat", "price": 12.0}, 100]], {"country": "SG", "type": "partner"}, {"discount": 242.82, "line_count": 3, "subtotal": 1828.23, "tax": 149.11, "total": 1805.92}),
    ([[{"price": 7.77}, 49], [{"category": "general", "price": 2.5}, 99], [{"category": "hazmat", "price": 12.0}, 100]], {"country": "MY", "type": "staff"}, {"discount": 154.23, "line_count": 3, "subtotal": 1828.23, "tax": 105.23, "total": 1859.03}),
    ([[{"price": 7.77}, 49], [{"category": "general", "price": 2.5}, 99], [{"category": "hazmat", "price": 12.0}, 100]], {"country": "XX", "type": "wholesale"}, {"discount": 132.38, "line_count": 3, "subtotal": 1828.23, "tax": 124.0, "total": 1895.45}),
    ([[{"price": 7.77}, 49], [{"category": "general", "price": 2.5}, 99], [{"category": "hazmat", "price": 12.0}, 100]], {"country": "TH"}, {"discount": 132.38, "line_count": 3, "subtotal": 1828.23, "tax": 124.0, "total": 1895.45}),
    ([[{"price": 7.77}, 49], [{"category": "general", "price": 2.5}, 99], [{"category": "hazmat", "price": 12.0}, 100]], {}, {"discount": 132.38, "line_count": 3, "subtotal": 1828.23, "tax": 124.0, "total": 1895.45}),
    ([], {"country": "TH", "type": "retail"}, {"discount": 0, "line_count": 0, "subtotal": 0, "tax": 0.0, "total": 0.0}),
    ([], {"country": "SG", "type": "partner"}, {"discount": 0, "line_count": 0, "subtotal": 0, "tax": 0.0, "total": 0.0}),
    ([], {"country": "MY", "type": "staff"}, {"discount": 0, "line_count": 0, "subtotal": 0, "tax": 0.0, "total": 0.0}),
    ([], {"country": "XX", "type": "wholesale"}, {"discount": 0, "line_count": 0, "subtotal": 0, "tax": 0.0, "total": 0.0}),
    ([], {"country": "TH"}, {"discount": 0, "line_count": 0, "subtotal": 0, "tax": 0.0, "total": 0.0}),
    ([], {}, {"discount": 0, "line_count": 0, "subtotal": 0, "tax": 0.0, "total": 0.0}),
    ([[{"category": "hazmat", "price": 3.333}, 1]], {"country": "TH", "type": "retail"}, {"discount": 0.0, "line_count": 1, "subtotal": 3.33, "tax": 0.25, "total": 3.81}),
    ([[{"category": "hazmat", "price": 3.333}, 1]], {"country": "SG", "type": "partner"}, {"discount": 0.33, "line_count": 1, "subtotal": 3.33, "tax": 0.29, "total": 3.5}),
    ([[{"category": "hazmat", "price": 3.333}, 1]], {"country": "MY", "type": "staff"}, {"discount": 0.17, "line_count": 1, "subtotal": 3.33, "tax": 0.2, "total": 3.58}),
    ([[{"category": "hazmat", "price": 3.333}, 1]], {"country": "XX", "type": "wholesale"}, {"discount": 0.0, "line_count": 1, "subtotal": 3.33, "tax": 0.25, "total": 3.81}),
    ([[{"category": "hazmat", "price": 3.333}, 1]], {"country": "TH"}, {"discount": 0.0, "line_count": 1, "subtotal": 3.33, "tax": 0.25, "total": 3.81}),
    ([[{"category": "hazmat", "price": 3.333}, 1]], {}, {"discount": 0.0, "line_count": 1, "subtotal": 3.33, "tax": 0.25, "total": 3.81})
]


def lines_from(spec):
    return [(item, qty) for item, qty in spec]


class HiddenPricingCharacterization(unittest.TestCase):
    def test_price_line_unchanged(self):
        for item, qty, customer, expected in LINE_CASES:
            with self.subTest(item=item, qty=qty, customer=customer):
                self.assertEqual(pricing.price_line(item, qty, customer), expected)

    def test_invoice_unchanged(self):
        for spec, customer, expected in INVOICE_CASES:
            with self.subTest(lines=spec, customer=customer):
                self.assertEqual(pricing.invoice(lines_from(spec), customer), expected)

    def test_inputs_not_mutated(self):
        item = {"price": 2.5, "category": "general"}
        customer = {"type": "partner", "country": "SG"}
        pricing.price_line(item, 100, customer)
        pricing.invoice([(item, 100)], customer)
        self.assertEqual(item, {"price": 2.5, "category": "general"})
        self.assertEqual(customer, {"type": "partner", "country": "SG"})


class HiddenDiscountRate(unittest.TestCase):
    def rate(self, ctype, cat, qty):
        return pricing.discount_rate(ctype, cat, qty)

    def test_staff(self):
        self.assertAlmostEqual(self.rate("staff", "general", 1), 0.15, places=9)
        self.assertAlmostEqual(self.rate("staff", "hazmat", 500), 0.05, places=9)

    def test_partner(self):
        self.assertAlmostEqual(self.rate("partner", "general", 99), 0.10, places=9)
        self.assertAlmostEqual(self.rate("partner", "general", 100), 0.15, places=9)

    def test_retail_and_unknown_types_use_volume_tiers(self):
        for ctype in ("retail", "wholesale", None):
            with self.subTest(ctype=ctype):
                self.assertAlmostEqual(self.rate(ctype, "general", 49), 0.0, places=9)
                self.assertAlmostEqual(self.rate(ctype, "general", 50), 0.05, places=9)
                self.assertAlmostEqual(self.rate(ctype, "general", 99), 0.05, places=9)
                self.assertAlmostEqual(self.rate(ctype, "general", 100), 0.10, places=9)

    def test_clearance_is_never_discounted(self):
        for ctype in ("retail", "partner", "staff"):
            with self.subTest(ctype=ctype):
                self.assertEqual(self.rate(ctype, "clearance", 500), 0)


if __name__ == "__main__":
    unittest.main()
