"""Lab 6 – contract tests between the shop and the Karavan route (owner: GP).

The shop (Django) and the Karavan route (Svenja/Fabian) only talk through two
RabbitMQ queues and one JSON format. If one side changes the format or a queue
name, the other side silently stops working. These tests catch that, without
RabbitMQ, Karavan or the ERP.

Run from the folder with manage.py:
    python manage.py test test_lab6_contract
"""
import json
from pathlib import Path
from uuid import uuid4

from django.conf import settings
from django.contrib.auth.models import User
from django.test import SimpleTestCase, TestCase

from orders.models import Order
from orders.order_responses import InvalidResponse, handle_response, parse_response

ROUTE_FILE = Path(settings.BASE_DIR) / "karavan" / "shop-order-integration" / "shop-orders-to-erp.camel.yaml"
ORDER_QUEUE = "shop-orders"
RESPONSE_QUEUE = "shop-order-responses"


class KaravanRouteContractTests(SimpleTestCase):
    """The route file (YAML text) must match what the shop expects."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.route = ROUTE_FILE.read_text(encoding="utf-8")

    def test_route_reads_the_order_queue(self):
        self.assertIn(f"queues: {ORDER_QUEUE}", self.route)

    def test_route_writes_to_the_response_queue_the_shop_listens_on(self):
        self.assertIn(f"routingKey: {RESPONSE_QUEUE}", self.route)
        self.assertEqual(settings.ORDER_RESPONSE_QUEUE, RESPONSE_QUEUE)

    def test_answer_has_all_fields_the_shop_reads(self):
        for field in ("correlationId", "status", "erpOrderId", "message"):
            self.assertIn(f"{field}:", self.route, f"the answer is missing '{field}'")

    def test_answer_uses_the_status_values_the_shop_knows(self):
        self.assertIn('status: "CONFIRMED"', self.route)

    def test_erp_order_id_is_the_correlation_id(self):
        """A retry can never create the order twice: the ERP rejects a second POST with the same ID."""
        self.assertIn("ID: $o.correlationId", self.route)


class MessageFormatTests(SimpleTestCase):
    """The answers written in the group's message format are accepted by the shop."""

    def test_documented_confirmed_answer(self):
        body = {"correlationId": str(uuid4()), "status": "CONFIRMED", "erpOrderId": 5, "message": ""}
        parsed = parse_response(json.dumps(body))
        self.assertEqual(parsed["status"], "CONFIRMED")
        self.assertEqual(parsed["erp_order_id"], 5)

    def test_documented_failed_answer(self):
        body = {
            "correlationId": str(uuid4()),
            "status": "FAILED",
            "erpOrderId": None,
            "message": "Not enough stock for 9780547928227",
        }
        parsed = parse_response(json.dumps(body))
        self.assertEqual(parsed["status"], "FAILED")
        self.assertEqual(parsed["message"], "Not enough stock for 9780547928227")

    def test_correlation_id_must_be_a_uuid(self):
        """The first proposal used 'shop-order-42'. The shop needs a UUID, so this is rejected."""
        body = {"correlationId": "shop-order-42", "status": "CONFIRMED", "erpOrderId": 5, "message": ""}
        with self.assertRaises(InvalidResponse):
            parse_response(json.dumps(body))

    def test_broken_messages_are_rejected(self):
        for body in (b"not json", b"[]", b"{}", b'{"status": "CONFIRMED"}'):
            with self.subTest(body=body):
                with self.assertRaises(InvalidResponse):
                    parse_response(body)


class OrderRoundTripTests(TestCase):
    """What happens to a shop order when the ERP's answers arrive."""

    def setUp(self):
        user = User.objects.create_user("anna", "anna@example.com", "pw-12345!")
        self.uuid = uuid4()
        self.order = Order.objects.create(customer=user, shipping_address="Main Street 1", erp_order_uuid=self.uuid)

    def answer(self, **fields):
        fields.setdefault("correlationId", str(self.uuid))
        return json.dumps(fields).encode()

    def test_new_order_waits_for_the_answer(self):
        self.assertIsNone(self.order.erp_order_id)
        self.assertEqual(self.order.status, Order.Status.PENDING)

    def test_confirmed_then_a_late_failed_answer_is_ignored(self):
        """The first answer wins. A late or duplicate answer must not overwrite it."""
        handle_response(self.answer(status="CONFIRMED", erpOrderId=7, message=""))
        handle_response(self.answer(status="FAILED", erpOrderId=None, message="too late"))

        self.order.refresh_from_db()
        self.assertEqual(self.order.erp_order_id, 7)
        self.assertNotEqual(self.order.status, Order.Status.FAILED)

    def test_failed_keeps_the_reason_for_the_customer(self):
        handle_response(self.answer(status="FAILED", erpOrderId=None, message="Not enough stock"))

        self.order.refresh_from_db()
        self.assertEqual(self.order.status, Order.Status.FAILED)
        self.assertEqual(self.order.erp_message, "Not enough stock")
        self.assertIsNone(self.order.erp_order_id)

    def test_answer_for_another_order_does_not_touch_this_one(self):
        result = handle_response(self.answer(correlationId=str(uuid4()), status="CONFIRMED", erpOrderId=9))

        self.order.refresh_from_db()
        self.assertTrue(result.startswith("ignored"))
        self.assertIsNone(self.order.erp_order_id)
