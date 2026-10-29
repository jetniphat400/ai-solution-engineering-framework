# Warehouse requisitions

Small stdlib-only service for a warehouse: stock items, and requisitions that
people raise to take stock out. Python 3.12, `sqlite3`, `http.server`.

- `warehouse/db.py` - schema and connection helper
- `warehouse/inventory.py` - stock queries and adjustments
- `warehouse/requisitions.py` - create / read / approve requisitions
- `warehouse/server.py` - `App.handle(method, target, headers, body)` and a thin `serve()`

Run the tests from this directory:

    python -m unittest discover -s tests
