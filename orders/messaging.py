"""Lab 6 – send new shop orders to the ERP via RabbitMQ (owner: Nala).

Flow:  shop --this message--> RabbitMQ "shop-orders" --> Karavan --> ERP (OData)
       shop <--answer-------- RabbitMQ "shop-order-responses" (see order_responses.py)

Message (JSON), agreed with the team (see karavan/shop-order-integration/README.md):
    {"correlationId": "<Order.erp_order_uuid>", "customerEmail": "anna@example.com",
     "items": [{"isbn": "9780547928227", "quantity": 2}]}

How to use it in the checkout (Agasi):
    order = Order.objects.create(..., erp_order_uuid=new_correlation_id())   # save FIRST
    ... create the OrderItems ...
    send_order_message(order)          # raises MessagingUnavailable if RabbitMQ is down

Enterprise Integration Patterns:
- Document Message: the message carries the whole order, Karavan needs nothing else from the shop.
- Correlation Identifier: correlationId = the order's UUID; it is also set as the AMQP
  correlation_id/message_id property. The answer is matched by it (order_responses.py).
- Point-to-Point Channel: one durable queue "shop-orders", consumed by one Karavan route.
- Guaranteed Delivery: durable queue + persistent message + publisher confirms, so
  send_order_message() only returns after RabbitMQ has stored the message.
- Retries: connection problems are retried a few times; after that the caller decides
  (MessagingUnavailable), the order is never sent half-way.
"""
import json
import logging
import time
import uuid

import pika
from django.conf import settings

logger = logging.getLogger(__name__)

RETRY_DELAY = 0.5  # seconds, doubled after every failed try


class OrderMessageError(ValueError):
    """The order can't be turned into a valid message (missing UUID, email or ISBN)."""


class MessagingUnavailable(Exception):
    """RabbitMQ could not be reached or did not confirm the message."""


def new_correlation_id():
    """UUID for a new order. Save it on the order (erp_order_uuid) BEFORE sending."""
    return uuid.uuid4()


def build_order_message(order):
    """Order -> dict in the agreed message format. Raises OrderMessageError."""
    if not order.erp_order_uuid:
        raise OrderMessageError(f"Order #{order.pk} has no erp_order_uuid (correlationId).")
    email = (order.customer.email or "").strip()
    if not email:
        raise OrderMessageError(f"Customer {order.customer.username!r} has no email address.")

    items = []
    for item in order.items.select_related("product"):
        isbn = item.product.erp_id if item.product else None
        if not isbn:
            raise OrderMessageError(f"{item.product_name!r} has no ERP product ID (ISBN).")
        items.append({"isbn": isbn, "quantity": item.quantity})
    if not items:
        raise OrderMessageError(f"Order #{order.pk} has no items.")

    return {"correlationId": str(order.erp_order_uuid), "customerEmail": email, "items": items}


def send_order_message(order, retries=None):
    """Publish the order to settings.ORDER_REQUEST_QUEUE. Returns the sent message (dict).

    Raises OrderMessageError (bad order, not retried) or MessagingUnavailable (RabbitMQ).
    """
    message = build_order_message(order)
    body = json.dumps(message).encode("utf-8")
    queue = settings.ORDER_REQUEST_QUEUE
    tries = retries if retries is not None else settings.RABBITMQ_SEND_RETRIES
    delay = RETRY_DELAY

    for attempt in range(1, tries + 1):
        try:
            _publish(queue, body, message["correlationId"])
            logger.info("Order #%s sent to '%s' (correlationId %s)", order.pk, queue, message["correlationId"])
            return message
        except (pika.exceptions.AMQPError, OSError) as error:  # broker down, connection lost, not confirmed
            logger.warning("Sending order #%s failed (try %s/%s): %r", order.pk, attempt, tries, error)
            if attempt == tries:
                raise MessagingUnavailable(f"RabbitMQ is not reachable: {error!r}") from error
            time.sleep(delay)
            delay *= 2


def _publish(queue, body, correlation_id):
    connection = pika.BlockingConnection(pika.URLParameters(settings.RABBITMQ_URL))
    try:
        channel = connection.channel()
        channel.queue_declare(queue=queue, durable=True)  # Karavan's RabbitMQ source does not create it
        channel.confirm_delivery()  # basic_publish raises if RabbitMQ does not store the message
        channel.basic_publish(
            exchange="",  # default exchange: routing key = queue name
            routing_key=queue,
            body=body,
            properties=pika.BasicProperties(
                content_type="application/json",
                delivery_mode=pika.DeliveryMode.Persistent,
                correlation_id=correlation_id,
                message_id=correlation_id,
            ),
            mandatory=True,  # error instead of silently dropping it if the queue is missing
        )
    finally:
        if connection.is_open:
            connection.close()
