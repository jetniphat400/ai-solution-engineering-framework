import os
import unittest
from datetime import date

from warehouse import reports

SAMPLE = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "data", "movements.sample.csv")


class OverdueSampleTests(unittest.TestCase):
    def test_sample_file(self):
        result = reports.overdue_report(SAMPLE, date(2024, 6, 1))
        self.assertEqual([r["sku"] for r in result], ["BOLT-10", "GLOVE-L"])
        self.assertEqual(result[0]["days_overdue"], 31)


if __name__ == "__main__":
    unittest.main()
