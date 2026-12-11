"""Lab 6 – handle the ERP's answers to our order messages (owner: Ami).

Flow:  shop --order message--> RabbitMQ "shop-orders" --> Karavan --> ERP (OData)
       shop <--this answer---- RabbitMQ "shop-order-responses" <--------+

Expected answer (JSON):
    {"correlationId": "<order UUID>", "status": "CONFIRMED", "erpOrderId": 5, "message": ""}
    {"correlationId": "<order UUID>", "status": "FAILED", "erpOrderId": null,
     "message": "Not enough stock for 9780547928227"}

Correlation Identifier: the checkout gives every order a UUID (Order.erp_order_uuid)
and sends it as correlationId. Karavan uses the same UUID as the ERP order ID,
so the answer can always be matched to exactly one shop order.

handle_response() only works with the bytes of one message, so it can be tested
without RabbitMQ. The RabbitMQ part is in the management command
listen_order_responses.
"""
import json
import logging
from uuid import UUID

from django.db import transaction

from .models import Order

logger = logging.getLogger(__name__)

CONFIRMED = "CONFIRMED"
FAILED = "FAILED"


class InvalidResponse(ValueError):
    """The message can't be understood – it goes to the dead letter queue, not back to the queue."""


def parse_response(body):
    """bytes/str -> dict with correlation_id (UUID), status, erp_order_id, message."""
    try:
        data = json.loads(body)
    except (TypeError, ValueError) as error:
        raise InvalidResponse(f"Not valid JSON: {error}") from error
    if not isinstance(data, dict):
        raise InvalidResponse("The message must be a JSON object.")

    try:
        correlation_id = UUID(str(data.get("correlationId", "")))
    except ValueError as error:
        raise InvalidResponse(f"correlationId {data.get('correlationId')!r} is not a valid UUID.") from error

    status = str(data.get("status", "")).upper()
    if status not in (CONFIRMED, FAILED):
        raise InvalidResponse(f"Unknown status {data.get('status')!r} (expected CONFIRMED or FAILED).")

    erp_order_id = data.get("erpOrderId")
    if status == CONFIRMED:
        if type(erp_order_id) is not int or erp_order_id <= 0:
            raise InvalidResponse(f"A confirmed order needs a positive erpOrderId, got {erp_order_id!r}.")
    message = str(data.get("message") or "")[:500]
    return {"correlation_id": correlation_id, "status": status,
            "erp_order_id": erp_order_id, "message": message}


@transaction.atomic
def handle_response(body):
    """Apply one ERP answer to the matching shop order. Returns a short text for the log.

    Raises InvalidResponse for messages that can't be processed. Answers for unknown
    orders or repeated answers (the broker may deliver a message twice) are ignored
    safely, so the listener can acknowledge them.
    """
    response = parse_response(body)
    order = (Order.objects.select_for_update()
             .filter(erp_order_uuid=response["correlation_id"]).first())
    if order is None:
        return f"ignored: no shop order with correlationId {response['correlation_id']}"

    if order.erp_order_id is not None or order.status == Order.Status.FAILED:
        return f"ignored: order #{order.pk} already has an answer (duplicate message)"

    if response["status"] == CONFIRMED:
        order.erp_order_id = response["erp_order_id"]
        order.erp_message = ""
        order.save(update_fields=["erp_order_id", "erp_message"])
        return f"order #{order.pk} confirmed as ERP order #{order.erp_order_id}"

    order.status = Order.Status.FAILED
    order.erp_message = response["message"] or "The ERP rejected the order."
    order.save(update_fields=["status", "erp_message"])
    return f"order #{order.pk} failed: {order.erp_message}"
