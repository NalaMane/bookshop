"""Lab 6 – tests for the ERP order answers (owner: Ami). No RabbitMQ needed.

Run: python manage.py test orders
"""
import json
from io import StringIO
from unittest import mock
from uuid import uuid4

from django.contrib.auth.models import User
from django.core.management import call_command
from django.test import TestCase

from .models import Order
from .order_responses import InvalidResponse, handle_response
from .status import add_live_order_status


def answer(**fields):
    return json.dumps(fields).encode()


class HandleResponseTests(TestCase):
    def setUp(self):
        user = User.objects.create_user("anna", "anna@example.com", "pw-12345!")
        self.uuid = uuid4()
        self.order = Order.objects.create(customer=user, shipping_address="Main Street 1",
                                          erp_order_uuid=self.uuid)

    def reload(self):
        self.order.refresh_from_db()
        return self.order

    def test_confirmed(self):
        result = handle_response(answer(correlationId=str(self.uuid), status="CONFIRMED", erpOrderId=5))
        self.assertIn("confirmed as ERP order #5", result)
        self.assertEqual(self.reload().erp_order_id, 5)
        self.assertEqual(self.order.status, Order.Status.PENDING)

    def test_failed_keeps_the_reason(self):
        handle_response(answer(correlationId=str(self.uuid), status="FAILED", erpOrderId=None,
                               message="Not enough stock for 9780547928227"))
        order = self.reload()
        self.assertEqual(order.status, Order.Status.FAILED)
        self.assertEqual(order.erp_message, "Not enough stock for 9780547928227")
        self.assertIsNone(order.erp_order_id)

    def test_duplicate_answer_is_ignored(self):
        body = answer(correlationId=str(self.uuid), status="CONFIRMED", erpOrderId=5)
        handle_response(body)
        self.assertIn("duplicate", handle_response(body))
        failed_later = answer(correlationId=str(self.uuid), status="FAILED", message="late")
        self.assertIn("duplicate", handle_response(failed_later))
        self.assertEqual(self.reload().erp_order_id, 5)  # first answer wins

    def test_unknown_order_is_ignored(self):
        self.assertIn("no shop order", handle_response(
            answer(correlationId=str(uuid4()), status="CONFIRMED", erpOrderId=9)))

    def test_status_case_does_not_matter(self):
        handle_response(answer(correlationId=str(self.uuid), status="confirmed", erpOrderId=3))
        self.assertEqual(self.reload().erp_order_id, 3)

    def test_invalid_messages(self):
        for body in (b"not json", b"[1, 2]",
                     answer(correlationId="abc", status="CONFIRMED", erpOrderId=1),
                     answer(correlationId=str(self.uuid), status="MAYBE"),
                     answer(correlationId=str(self.uuid), status="CONFIRMED", erpOrderId="5"),
                     answer(correlationId=str(self.uuid), status="CONFIRMED")):
            with self.subTest(body=body), self.assertRaises(InvalidResponse):
                handle_response(body)
        self.assertIsNone(self.reload().erp_order_id)


class DisplayStatusTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user("anna", "anna@example.com", "pw-12345!")

    def make(self, **fields):
        return Order.objects.create(customer=self.user, shipping_address="x", **fields)

    @mock.patch("orders.status.erp.get_order_statuses")
    def test_waiting_for_erp_does_not_ask_the_erp(self, get_statuses):
        order = self.make(erp_order_uuid=uuid4())
        add_live_order_status([order])
        self.assertEqual(order.display_status, "Pending (waiting for ERP confirmation)")
        get_statuses.assert_not_called()

    def test_failed(self):
        order = self.make(erp_order_uuid=uuid4(), status=Order.Status.FAILED, erp_message="Not enough stock")
        add_live_order_status([order])
        self.assertEqual(order.display_status, "Failed: Not enough stock")

    @mock.patch("orders.status.erp.get_order_statuses")
    def test_confirmed_shows_live_erp_status(self, get_statuses):
        uuid = uuid4()
        get_statuses.return_value = {str(uuid): "SHIPPED"}
        order = self.make(erp_order_uuid=uuid, erp_order_id=5)
        add_live_order_status([order])
        self.assertEqual(order.display_status, "Shipped")


class ListenerCommandTests(TestCase):
    """The RabbitMQ part with a fake channel: ack, reject (no requeue) and requeue."""

    def setUp(self):
        user = User.objects.create_user("anna", "anna@example.com", "pw-12345!")
        self.uuid = uuid4()
        Order.objects.create(customer=user, shipping_address="x", erp_order_uuid=self.uuid)
        from orders.management.commands.listen_order_responses import Command
        self.command = Command(stdout=StringIO(), stderr=StringIO())
        self.channel = mock.Mock()
        self.method = mock.Mock(delivery_tag=7)

    def test_valid_answer_is_acknowledged(self):
        self.command.on_message(self.channel, self.method, None,
                                answer(correlationId=str(self.uuid), status="CONFIRMED", erpOrderId=5))
        self.channel.basic_ack.assert_called_once_with(delivery_tag=7)

    def test_invalid_answer_is_rejected_without_requeue(self):
        self.command.on_message(self.channel, self.method, None, b"broken")
        self.channel.basic_reject.assert_called_once_with(delivery_tag=7, requeue=False)

    @mock.patch("orders.management.commands.listen_order_responses.time.sleep")
    @mock.patch("orders.management.commands.listen_order_responses.handle_response", side_effect=RuntimeError("db down"))
    def test_unexpected_error_requeues(self, _handle, _sleep):
        self.command.on_message(self.channel, self.method, None, b"{}")
        self.channel.basic_nack.assert_called_once_with(delivery_tag=7, requeue=True)

    @mock.patch("orders.management.commands.listen_order_responses.pika.BlockingConnection")
    def test_command_consumes_the_response_queue(self, connection):
        channel = connection.return_value.channel.return_value
        channel.start_consuming.side_effect = KeyboardInterrupt
        call_command("listen_order_responses", stdout=StringIO())
        channel.queue_declare.assert_called_once_with(queue="shop-order-responses", durable=True)
        channel.basic_consume.assert_called_once()
