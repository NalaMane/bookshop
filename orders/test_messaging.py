"""Lab 6 – tests for sending order messages (owner: Nala). No RabbitMQ needed (pika is mocked).

Run: python manage.py test orders
"""
import json
from decimal import Decimal
from unittest import mock

import pika
from django.contrib.auth.models import User
from django.test import TestCase, override_settings

from products.models import Product

from .messaging import (MessagingUnavailable, OrderMessageError, build_order_message,
                        new_correlation_id, send_order_message)
from .models import Order, OrderItem


@override_settings(RABBITMQ_URL="amqp://guest:guest@localhost:5672/%2F", ORDER_REQUEST_QUEUE="shop-orders")
class OrderMessageTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user("anna", "anna@example.com", "pw-12345!")
        self.book = Product.objects.create(name="The Hobbit", price=Decimal("12.99"), erp_id="9780547928227")
        self.uuid = new_correlation_id()
        self.order = Order.objects.create(customer=self.user, shipping_address="Main Street 1",
                                          erp_order_uuid=self.uuid)
        OrderItem.objects.create(order=self.order, product=self.book, product_name=self.book.name,
                                 unit_price=self.book.price, quantity=2)

    def test_message_format(self):
        self.assertEqual(build_order_message(self.order), {
            "correlationId": str(self.uuid),
            "customerEmail": "anna@example.com",
            "items": [{"isbn": "9780547928227", "quantity": 2}],
        })

    def test_order_without_uuid_is_rejected(self):
        self.order.erp_order_uuid = None
        with self.assertRaises(OrderMessageError):
            build_order_message(self.order)

    def test_customer_without_email_is_rejected(self):
        self.user.email = ""
        self.user.save()
        with self.assertRaises(OrderMessageError):
            build_order_message(Order.objects.get(pk=self.order.pk))

    def test_book_without_isbn_is_rejected(self):
        self.book.erp_id = None
        self.book.save()
        with self.assertRaises(OrderMessageError):
            build_order_message(self.order)

    @mock.patch("orders.messaging.pika.BlockingConnection")
    def test_send_publishes_persistent_json_with_correlation_id(self, connection_cls):
        channel = connection_cls.return_value.channel.return_value
        message = send_order_message(self.order)

        channel.queue_declare.assert_called_once_with(queue="shop-orders", durable=True)
        channel.confirm_delivery.assert_called_once()
        kwargs = channel.basic_publish.call_args.kwargs
        self.assertEqual(kwargs["exchange"], "")
        self.assertEqual(kwargs["routing_key"], "shop-orders")
        self.assertTrue(kwargs["mandatory"])
        self.assertEqual(json.loads(kwargs["body"]), message)
        props = kwargs["properties"]
        self.assertEqual(props.correlation_id, str(self.uuid))
        self.assertEqual(props.delivery_mode, pika.DeliveryMode.Persistent.value)
        self.assertEqual(props.content_type, "application/json")

    @mock.patch("orders.messaging.time.sleep")
    @mock.patch("orders.messaging.pika.BlockingConnection")
    def test_retries_then_gives_up(self, connection_cls, sleep):
        connection_cls.side_effect = pika.exceptions.AMQPConnectionError("down")
        with self.assertRaises(MessagingUnavailable):
            send_order_message(self.order, retries=3)
        self.assertEqual(connection_cls.call_count, 3)
        self.assertEqual(sleep.call_count, 2)

    @mock.patch("orders.messaging.time.sleep")
    @mock.patch("orders.messaging.pika.BlockingConnection")
    def test_second_try_succeeds(self, connection_cls, sleep):
        working = mock.MagicMock()
        connection_cls.side_effect = [pika.exceptions.AMQPConnectionError("down"), working]
        send_order_message(self.order, retries=3)
        working.channel.return_value.basic_publish.assert_called_once()

    @mock.patch("orders.messaging.pika.BlockingConnection")
    def test_unroutable_message_is_an_error(self, connection_cls):
        channel = connection_cls.return_value.channel.return_value
        channel.basic_publish.side_effect = pika.exceptions.UnroutableError([])
        with self.assertRaises(MessagingUnavailable):
            send_order_message(self.order, retries=1)
