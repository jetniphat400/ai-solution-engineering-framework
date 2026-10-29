import os
import tempfile
import unittest
from datetime import date

from warehouse import reports

HEADER = "sku,description,qty,due_date,status\n"


class HiddenOverdue(unittest.TestCase):
    def run_report(self, text, today, encoding="utf-8"):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "lines.csv")
            with open(path, "w", encoding=encoding, newline="") as fh:
                fh.write(text)
            return reports.overdue_report(path, today)

    def test_overdue_selection_days_and_shape(self):
        text = HEADER + (
            "A1,Alpha,1,2024-05-01,open\n"
            "B2,Beta,1,2024-05-31,open\n"
            "C3,Gamma,1,2024-06-01,open\n"
            "D4,Delta,1,2024-07-01,open\n"
        )
        result = self.run_report(text, date(2024, 6, 1))
        self.assertEqual(
            result,
            [
                {"sku": "A1", "description": "Alpha", "due_date": "2024-05-01", "days_overdue": 31},
                {"sku": "B2", "description": "Beta", "due_date": "2024-05-31", "days_overdue": 1},
            ],
        )

    def test_due_today_is_not_overdue(self):
        result = self.run_report(HEADER + "A1,Alpha,1,2024-06-01,open\n", date(2024, 6, 1))
        self.assertEqual(result, [])

    def test_sorted_most_overdue_first_then_sku(self):
        text = HEADER + (
            "Z9,Zed,1,2024-05-20,open\n"
            "B2,Beta,1,2024-05-20,open\n"
            "M5,Mid,1,2024-05-25,open\n"
            "Q1,Old,1,2024-01-02,open\n"
        )
        result = self.run_report(text, date(2024, 6, 1))
        self.assertEqual([r["sku"] for r in result], ["Q1", "B2", "Z9", "M5"])

    def test_quoted_commas_and_quotes_in_description(self):
        text = HEADER + 'A1,"Bolt, M10 ""zinc""",1,2024-05-01,open\n'
        result = self.run_report(text, date(2024, 6, 1))
        self.assertEqual(result[0]["description"], 'Bolt, M10 "zinc"')

    def test_utf8_byte_order_mark(self):
        result = self.run_report(HEADER + "A1,Alpha,1,2024-05-01,open\n", date(2024, 6, 1), encoding="utf-8-sig")
        self.assertEqual([r["sku"] for r in result], ["A1"])

    def test_received_lines_skipped_any_case(self):
        text = HEADER + (
            "A1,Alpha,1,2024-05-01,received\n"
            "B2,Beta,1,2024-05-01,RECEIVED\n"
            "C3,Gamma,1,2024-05-01, Received \n"
            "D4,Delta,1,2024-05-01,open\n"
        )
        result = self.run_report(text, date(2024, 6, 1))
        self.assertEqual([r["sku"] for r in result], ["D4"])

    def test_blank_and_invalid_dates_skipped(self):
        text = HEADER + (
            "A1,Alpha,1,,open\n"
            "B2,Beta,1,31/12/2023,open\n"
            "C3,Gamma,1,2024-02-30,open\n"
            "D4,Delta,1,soon,open\n"
            "E5,Echo,1,2024-05-01,open\n"
        )
        result = self.run_report(text, date(2024, 6, 1))
        self.assertEqual([r["sku"] for r in result], ["E5"])

    def test_leap_year_arithmetic(self):
        result = self.run_report(HEADER + "A1,Alpha,1,2024-02-28,open\n", date(2024, 3, 1))
        self.assertEqual(result[0]["days_overdue"], 2)
        result = self.run_report(HEADER + "A1,Alpha,1,2023-02-28,open\n", date(2023, 3, 1))
        self.assertEqual(result[0]["days_overdue"], 1)

    def test_blank_lines_and_missing_final_newline(self):
        text = HEADER + "A1,Alpha,1,2024-05-01,open\n\n\nB2,Beta,1,2024-05-02,open"
        result = self.run_report(text, date(2024, 6, 1))
        self.assertEqual([r["sku"] for r in result], ["A1", "B2"])

    def test_header_only_file(self):
        self.assertEqual(self.run_report(HEADER, date(2024, 6, 1)), [])


if __name__ == "__main__":
    unittest.main()
