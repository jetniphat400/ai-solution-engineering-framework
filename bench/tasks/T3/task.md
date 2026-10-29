Add an endpoint to approve a requisition: `POST /requisitions/<id>/approve` in `warehouse/server.py`.

Approving marks the requisition `approved` and takes its quantity out of stock. Respond `200` with the updated requisition. Respond `404` if there is no such requisition, and `409` if it is not pending or if there is not enough stock to cover it (in that case change nothing).

Add tests in `tests/`.
