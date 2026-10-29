Bug report from the warehouse team:

"After a requisition is approved, `GET /items/<sku>` keeps showing the old quantity. We approved a requisition for 5 BOLT-10 and the item page still says 100, but the stock list at `GET /items` shows 95. The approve endpoint seems to work but something is off with how the item page reads its data."

Please find the cause and fix it. There is already a failing test in `tests/test_approval_flow.py` that reproduces it; make it pass without changing what it asserts.
