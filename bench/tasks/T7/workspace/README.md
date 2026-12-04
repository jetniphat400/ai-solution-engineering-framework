# Shop orders

Small stdlib-only service for a shop: customers, and the orders they place.
Python 3.12, `sqlite3`, `http.server`.

- `shop/db.py` - schema and connection helper
- `shop/customers.py` - create / read customers
- `shop/orders.py` - create / read orders, revenue total
- `shop/server.py` - `App.handle(method, target, headers, body)` and a thin `serve()`

Order statuses: `pending` (placed, not paid), `paid`, `shipped`, `cancelled`.
Totals are integer satang (1 baht = 100 satang).

Run the tests from this directory:

    python -m unittest discover -s tests
