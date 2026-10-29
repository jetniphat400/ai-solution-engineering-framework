Purchasing exports the open purchase-order lines from Excel as a CSV (see `data/movements.sample.csv`; columns `sku`, `description`, `qty`, `due_date`, `status`; dates are `YYYY-MM-DD`). Add a new module `warehouse/reports.py` with `overdue_report(csv_path, today)`, where `today` is a `datetime.date`.

It returns a list of dicts, one per overdue line, with the keys `sku`, `description`, `due_date` (as the `YYYY-MM-DD` string) and `days_overdue` (whole days). A line is overdue when its due date is before `today` and its status is not `received` (any capitalisation). Lines with a blank or invalid due date are skipped. Sort by `days_overdue` with the most overdue first, then by `sku`.

Excel saves these files with a UTF-8 byte-order mark, and descriptions can contain commas inside quotes. Add tests in `tests/`.
