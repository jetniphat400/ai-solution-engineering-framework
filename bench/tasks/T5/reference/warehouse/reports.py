"""Reports built from purchasing exports."""
import csv
from datetime import date


def overdue_report(csv_path, today):
    """Open purchase-order lines whose due date is before today, most overdue first."""
    rows = []
    with open(csv_path, newline="", encoding="utf-8-sig") as fh:
        for row in csv.DictReader(fh):
            if (row.get("status") or "").strip().lower() == "received":
                continue
            try:
                due = date.fromisoformat((row.get("due_date") or "").strip())
            except ValueError:
                continue
            if due < today:
                rows.append(
                    {
                        "sku": row["sku"].strip(),
                        "description": row["description"],
                        "due_date": due.isoformat(),
                        "days_overdue": (today - due).days,
                    }
                )
    rows.sort(key=lambda r: (-r["days_overdue"], r["sku"]))
    return rows
