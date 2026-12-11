"""Lab 6 – listen for the ERP's answers on RabbitMQ (owner: Ami).

    python manage.py listen_order_responses

Runs until Ctrl+C. It consumes the queue settings.ORDER_RESPONSE_QUEUE
("shop-order-responses") and updates the matching shop order
(see orders/order_responses.py).

Messaging details (Enterprise Integration Patterns):
- Event-Driven Consumer: RabbitMQ pushes each message to us.
- Guaranteed Delivery: the queue is durable and a message is only acknowledged
  after the order was saved. If the shop crashes, RabbitMQ delivers it again.
- Idempotent Receiver: a repeated answer for the same order is ignored.
- Invalid messages are rejected without requeue, so RabbitMQ can move them to a
  dead letter queue (if configured) instead of retrying them forever.
- If RabbitMQ is down, we wait and reconnect.
"""
import logging
import time

import pika
from django.conf import settings
from django.core.management.base import BaseCommand
from django.db import close_old_connections

from orders.order_responses import InvalidResponse, handle_response

logger = logging.getLogger(__name__)

RECONNECT_DELAY = 5  # seconds


class Command(BaseCommand):
    help = "Consume the ERP's order answers from RabbitMQ and update the shop orders."

    def add_arguments(self, parser):
        parser.add_argument("--queue", default=settings.ORDER_RESPONSE_QUEUE)

    def handle(self, *args, **options):
        queue = options["queue"]
        while True:
            try:
                self.consume(queue)
            except KeyboardInterrupt:
                self.stdout.write("Stopped.")
                return
            except pika.exceptions.AMQPError as error:  # broker down or connection lost
                self.stderr.write(f"RabbitMQ not reachable ({error!r}). Retrying in {RECONNECT_DELAY} s ...")
                time.sleep(RECONNECT_DELAY)

    def consume(self, queue):
        connection = pika.BlockingConnection(pika.URLParameters(settings.RABBITMQ_URL))
        channel = connection.channel()
        channel.queue_declare(queue=queue, durable=True)
        channel.basic_qos(prefetch_count=1)  # one message at a time
        channel.basic_consume(queue=queue, on_message_callback=self.on_message)
        self.stdout.write(self.style.SUCCESS(f"Waiting for order answers on '{queue}'. Stop with Ctrl+C."))
        try:
            channel.start_consuming()
        finally:
            if connection.is_open:
                connection.close()

    def on_message(self, channel, method, properties, body):
        close_old_connections()  # the listener runs for hours, keep the DB connection fresh
        try:
            result = handle_response(body)
        except InvalidResponse as error:
            self.stderr.write(f"Invalid message rejected: {error}")
            channel.basic_reject(delivery_tag=method.delivery_tag, requeue=False)
            return
        except Exception:  # database down etc. – keep the message and try again later
            logger.exception("Could not process order answer, message is requeued")
            channel.basic_nack(delivery_tag=method.delivery_tag, requeue=True)
            time.sleep(RECONNECT_DELAY)
            return
        self.stdout.write(result)
        channel.basic_ack(delivery_tag=method.delivery_tag)
