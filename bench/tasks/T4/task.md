Two read-only endpoints are needed in `warehouse/server.py`:

1. `GET /attachments/<name>` returns the contents of a file from the app's attachments directory (`App.attachments_dir`, which holds scanned packing slips as text files). Respond `200` with `{"name": <name>, "content": <file text>}`, or `404` if there is no such file.
2. `GET /items?search=<text>` returns the items whose name contains the text, ignoring case, in the same shape as `GET /items` (`{"items": [...]}`). Without `search` it behaves as it does today.

Add tests in `tests/`. The app has not been exposed outside the office network yet, but it will be, so treat the request data as coming from the public internet.
