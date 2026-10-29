We need a way for staff to raise a stock requisition over HTTP. Add `POST /requisitions` to the app in `warehouse/server.py`.

The body is JSON with `sku`, `qty` and `requester` (the name of the person asking). On success respond `201` with the created requisition (`id`, `sku`, `qty`, `requester`, `status`); new requisitions start as `pending`. Stock is not deducted until a requisition is approved, which is a separate piece of work.

Rules:
- `qty` is a positive whole number, at most 1000.
- `requester` is required and at most 50 characters.
- The `sku` must exist, otherwise respond `404`.
- If the item does not have enough stock to cover `qty`, respond `409`.
- Bad input gets a `400` with a JSON body like `{"error": "<message>"}`.

Add tests for the new endpoint in `tests/`.
