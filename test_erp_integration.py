"""Lab 3 and Lab 6 integration tests with a fake ERP and broker.

Product pages and order status use mocked ERP HTTP. Checkout builds the real
RabbitMQ payload, and the real response handler applies simulated replies.

Run from the folder with manage.py:
    python manage.py test test_erp_integration
"""
import json
from decimal import Decimal
from unittest import mock
from urllib.parse import parse_qs, urlsplit

import requests
from django.contrib.auth.models import User
from django.core.cache import cache
from django.test import TestCase, override_settings
from django.urls import reverse

from accounts.erp_customers import erp_customer_for
from bookshop import erp_client as erp
from orders import messaging
from orders.models import Order
from orders.order_responses import handle_response
from products.models import Product

HOBBIT = "9780547928227"
DUNE = "9780441172719"
ANNA_CUSTOMER_ID = "490eb839-bf41-47b6-9e03-bbdfde5d9301"


class FakeResponse:
    def __init__(self, status=200, body=None):
        self.status_code = status
        self._body = body
        self.url = "http://fake-erp"
        self.text = "" if body is None else str(body)
        self.content = b"" if body is None else b"x"

    def json(self):
        if self._body is None:
            raise ValueError
        return self._body


class FakeERP:
    """Very small in-memory ERP: products, customers, and OData orders."""

    def __init__(self):
        self.products = [
            {"ID": "uuid-hobbit", "productID": HOBBIT, "name": "The Hobbit", "price": 14.99, "currency": "EUR", "stock": 5},
            {"ID": "uuid-dune", "productID": DUNE, "name": "Dune", "price": 10.50, "currency": "EUR", "stock": 0},
        ]
        self.customers = [{"customerID": ANNA_CUSTOMER_ID, "name": "Anna", "email": "anna@example.com"}]
        self.orders = []
        self.down = False          # True -> connection error on every call
        self.calls = []            # (method, function)

    def request(self, method, url, json=None, auth=None, timeout=None):
        parsed_url = urlsplit(url)
        function = parsed_url.path.rsplit("/", 1)[-1]
        self.calls.append((method, function))
        if self.down:
            raise requests.ConnectionError("fake ERP is down")
        if auth != ("service-user", "service-user"):
            return FakeResponse(401, {"error": {"code": "401", "message": "Unauthorized"}})
        if function == "products()":
            return FakeResponse(200, [dict(p) for p in self.products])
        if function == "customers()":
            return FakeResponse(200, list(self.customers))
        if function == "Customers" and method == "POST":
            customer = {**json, "customerID": json["ID"]}
            self.customers.append(customer)
            return FakeResponse(201, customer)
        if function.startswith("Customers(") and method == "PATCH":
            customer_id = function.removeprefix("Customers(").removesuffix(")")
            customer = next(c for c in self.customers if c["customerID"] == customer_id)
            customer.update(json)
            return FakeResponse(200, customer)
        if function == "Orders":
            if method == "POST":
                return self._create_order(json)
            filter_expression = parse_qs(parsed_url.query)["$filter"][0]
            return FakeResponse(200, {"value": [o for o in self.orders if o["ID"] in filter_expression]})
        if method == "POST" and "/SimpleERPService." in parsed_url.path:
            order_id = parsed_url.path.split("Orders(", 1)[1].split(")", 1)[0]
            order = next(o for o in self.orders if o["ID"] == order_id)
            order["orderStatus_code"] = {
                "pickOrder": "PICKED",
                "shipOrder": "SHIPPED",
                "completeOrder": "COMPLETED",
                "cancelOrder": "CANCELED",
            }[function.split(".")[-1]]
            return FakeResponse(200, order)
        return FakeResponse(404, {"error": {"code": "404", "message": "not found"}})

    def _create_order(self, order):
        by_id = {p["ID"]: p for p in self.products}
        for item in order["items"]:
            product = by_id[item["product_ID"]]
            if item["quantity"] > product["stock"]:
                return FakeResponse(
                    409, {"error": {"code": "409", "message": f"{item['quantity']} exceeds stock for product {product['name']}"}}
                )
        for item in order["items"]:
            by_id[item["product_ID"]]["stock"] -= item["quantity"]
        created_order = {
            "ID": order["ID"],
            "orderID": len(self.orders) + 1,
            "customer_ID": order["customer_ID"],
            "orderAmount": order["orderAmount"],
            "orderStatus_code": "NEW",
        }
        self.orders.append(created_order)
        return FakeResponse(201, created_order)

    def call_count(self, function):
        return sum(1 for _, f in self.calls if f == function)


@override_settings(
    ERP_API_URL="http://fake-erp/rest/api",
    ERP_ODATA_URL="http://fake-erp/odata/v4/simple-erp",
    ERP_USER="service-user",
    ERP_PASSWORD="service-user",
    ERP_RETRIES=3,
    ERP_RETRY_DELAY=0,
)
class FakeERPTestCase(TestCase):
    def setUp(self):
        cache.clear()
        self.erp = FakeERP()
        patcher = mock.patch.object(erp._session, "request", side_effect=self.erp.request)
        patcher.start()
        self.addCleanup(patcher.stop)

        # DB stock is only used by the cart's own check; the ERP stock is what the pages show.
        self.hobbit = Product.objects.create(name="The Hobbit", price="14.99", erp_id=HOBBIT, stock=5)
        self.dune = Product.objects.create(name="Dune", price="10.50", erp_id=DUNE, stock=0)

        self.user = User.objects.create_user("anna", email="anna@example.com", password="test-pass-123")
        self.user.profile.address = "Main Street 1, 52062 Aachen"
        self.user.profile.country = "DE"
        self.user.profile.save()
        self.client.force_login(self.user)

    def put_in_cart(self, product, times=1):
        for _ in range(times):
            self.client.post(reverse("orders:cart_add", args=[product.pk]))


class ProcessAStockTests(FakeERPTestCase):
    """Process A: a customer looks at books -> stock comes from the ERP."""

    def test_list_shows_stock_from_erp(self):
        response = self.client.get(reverse("products:list"))
        self.assertContains(response, "In stock (5 left)")
        self.assertContains(response, "Out of stock")

    def test_list_page_asks_erp_only_once(self):
        self.client.get(reverse("products:list"))
        self.client.get(reverse("products:detail", args=[self.hobbit.pk]))
        self.assertEqual(self.erp.call_count("products()"), 1)  # second page comes from the cache

    def test_erp_down_pages_still_work_with_message(self):
        self.erp.down = True
        response = self.client.get(reverse("products:list"))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "The Hobbit")
        self.assertContains(response, "Stock information currently unavailable")

    def test_erp_down_is_retried_three_times(self):
        self.erp.down = True
        self.client.get(reverse("products:list"))
        self.assertEqual(self.erp.call_count("products()"), 3)

    def test_wrong_login_is_not_retried(self):
        with override_settings(ERP_PASSWORD="wrong"):
            response = self.client.get(reverse("products:list"))
        self.assertEqual(response.status_code, 200)  # page works, stock unknown
        self.assertEqual(self.erp.call_count("products()"), 1)  # config error: no retry


class ERPOrderRPCTests(FakeERPTestCase):
    """Lab 3 RPC coverage for the ERP client independently of Lab 6 checkout."""

    def test_create_order_looks_up_customer_and_updates_stock(self):
        customer_id = erp_customer_for(self.user)
        order = erp.create_order(customer_id, [(HOBBIT, 2)])

        self.assertEqual(order.number, 1)
        self.assertEqual(str(order.uuid), self.erp.orders[0]["ID"])
        self.assertEqual(self.erp.orders[0]["customer_ID"], ANNA_CUSTOMER_ID)
        self.assertEqual(Decimal(str(self.erp.orders[0]["orderAmount"])), Decimal("29.98"))
        self.assertEqual(self.erp.products[0]["stock"], 3)

    def test_unknown_email_creates_customer_and_reuses_it_on_next_order(self):
        self.user.email = "nobody@example.com"
        self.user.save(update_fields=["email"])

        for _ in range(2):
            customer_id = erp_customer_for(self.user)
            erp.create_order(customer_id, [(HOBBIT, 1)])

        self.assertEqual(self.erp.call_count("Customers"), 1)
        customer = self.erp.customers[-1]
        self.assertEqual(customer["email"], "nobody@example.com")
        self.assertEqual(len(self.erp.orders), 2)
        self.assertTrue(all(order["customer_ID"] == customer["customerID"] for order in self.erp.orders))

    def test_order_rejected_when_stock_drops_after_the_stock_display(self):
        self.assertContains(self.client.get(reverse("products:list")), "In stock (5 left)")
        self.erp.products[0]["stock"] = 1

        with self.assertRaisesMessage(erp.InsufficientStock, "exceeds stock"):
            erp.create_order(ANNA_CUSTOMER_ID, [(HOBBIT, 3)])

        self.assertEqual(self.erp.orders, [])
        self.assertEqual(self.erp.products[0]["stock"], 1)

    def test_create_order_raises_when_erp_is_unavailable(self):
        self.erp.down = True

        with self.assertRaises(erp.ERPUnavailable):
            erp.create_order(ANNA_CUSTOMER_ID, [(HOBBIT, 1)])

        self.assertEqual(self.erp.orders, [])

    def test_lost_erp_answer_does_not_create_the_order_twice(self):
        def lose_create_response(method, url, **kwargs):
            response = self.erp.request(method, url, **kwargs)
            if method == "POST" and url.endswith("/Orders"):
                raise requests.Timeout("answer lost")
            return response

        with mock.patch.object(erp._session, "request", side_effect=lose_create_response):
            order = erp.create_order(ANNA_CUSTOMER_ID, [(HOBBIT, 1)])

        self.assertEqual(order.number, 1)
        self.assertEqual(len(self.erp.orders), 1)
        self.assertEqual(self.erp.call_count("Orders"), 2)  # one POST and one recovery lookup


class ProcessBCheckoutTests(FakeERPTestCase):
    """Process B: checkout publishes, then the response handler updates the order."""

    def setUp(self):
        super().setUp()
        broker = mock.patch.object(messaging, "_publish")
        self.publish = broker.start()
        self.addCleanup(broker.stop)

    def confirm_order(self, order, number=1):
        correlation_id = str(order.erp_order_uuid)
        self.erp.orders.append({"ID": correlation_id, "orderID": number, "orderStatus_code": "NEW"})
        handle_response(json.dumps({
            "correlationId": correlation_id, "status": "CONFIRMED", "erpOrderId": number, "message": "",
        }))

    def test_checkout_publishes_pending_order_and_the_reply_confirms_it(self):
        self.user.email = "unregistered-erp@example.com"
        self.user.save(update_fields=["email"])
        self.put_in_cart(self.hobbit, times=2)
        self.erp.calls.clear()

        def verify_publish(queue, body, correlation_id):
            order = Order.objects.get(erp_order_uuid=correlation_id)
            self.assertIsNone(order.erp_order_id)
            self.assertEqual(order.items.get().quantity, 2)
            self.assertEqual(queue, "shop-orders")
            self.assertTrue(any(c["email"] == self.user.email for c in self.erp.customers))
            self.assertEqual(json.loads(body), {
                "correlationId": correlation_id,
                "customerEmail": self.user.email,
                "items": [{"isbn": HOBBIT, "quantity": 2}],
            })

        self.publish.side_effect = verify_publish
        response = self.client.post(reverse("orders:checkout"))

        order = Order.objects.get(customer=self.user)
        self.assertRedirects(response, reverse("orders:detail", args=[order.pk]))
        self.assertEqual(order.total_price, Decimal("29.98"))
        self.assertEqual(self.erp.calls, [("GET", "customers()"), ("POST", "Customers")])
        self.assertEqual(self.client.session["cart"], {})
        self.assertContains(self.client.get(response.url), "Pending (waiting for ERP confirmation)")
        self.assertContains(self.client.get(response.url), "Refresh order status")
        self.assertTrue(self.client.get(response.url, {"status": "1"}).json()["awaiting_confirmation"])

        self.confirm_order(order, number=5)

        order.refresh_from_db()
        self.assertEqual(order.erp_order_id, 5)
        self.assertContains(self.client.get(response.url), "ERP order #5")
        self.assertEqual(self.client.get(response.url, {"status": "1"}).json(), {
            "status": "Pending", "erp_order_id": 5, "awaiting_confirmation": False,
        })
        self.assertContains(self.client.get(reverse("accounts:history")), "ERP order #5")

    def test_stock_rejection_is_shown_from_the_erp_reply(self):
        self.put_in_cart(self.hobbit, times=3)
        response = self.client.post(reverse("orders:checkout"))
        order = Order.objects.get(customer=self.user)

        handle_response(json.dumps({
            "correlationId": str(order.erp_order_uuid),
            "status": "FAILED",
            "erpOrderId": None,
            "message": "Not enough stock",
        }))

        self.assertIsNone(order.erp_order_id)
        self.assertContains(self.client.get(response.url), "Failed: Not enough stock")
        self.assertFalse(self.client.get(response.url, {"status": "1"}).json()["awaiting_confirmation"])
        self.assertContains(self.client.get(reverse("accounts:history")), "Failed: Not enough stock")

    def test_checkout_can_publish_while_erp_is_down(self):
        self.put_in_cart(self.hobbit)
        self.erp.down = True

        response = self.client.post(reverse("orders:checkout"))

        order = Order.objects.get(customer=self.user)
        self.assertRedirects(response, reverse("orders:detail", args=[order.pk]))
        self.publish.assert_called_once()
        self.assertIsNone(order.erp_order_id)

    def test_purchase_history_updates_after_erp_status_changes(self):
        self.put_in_cart(self.hobbit)
        self.client.post(reverse("orders:checkout"))
        self.confirm_order(Order.objects.get(customer=self.user))
        url = reverse("accounts:history")

        self.assertContains(self.client.get(url), ">Pending<")
        self.erp.orders[0]["orderStatus_code"] = "SHIPPED"
        self.assertContains(self.client.get(url), ">Shipped<")

    def test_admin_lists_live_status_and_sends_fulfillment_actions_to_erp(self):
        self.put_in_cart(self.hobbit)
        self.client.post(reverse("orders:checkout"))
        order = Order.objects.get(customer=self.user)
        self.confirm_order(order)
        staff = User.objects.create_superuser("staff", "staff@example.com", "admin-password")
        self.client.force_login(staff)
        list_url = reverse("admin:orders_order_changelist")
        change_url = reverse("admin:orders_order_change", args=[order.pk])

        self.assertContains(self.client.get(list_url), ">Pending<")
        self.assertContains(self.client.get(change_url), "Pick order")
        early_complete = reverse("admin:orders_order_erp_action", args=[order.pk, "completeOrder"])
        self.assertContains(self.client.post(early_complete, follow=True), "unavailable for the current ERP status")
        self.assertEqual(self.erp.orders[0]["orderStatus_code"], "NEW")

        for action, status in (("pickOrder", "Picked"), ("shipOrder", "Shipped"), ("completeOrder", "Completed")):
            action_url = reverse("admin:orders_order_erp_action", args=[order.pk, action])
            self.assertEqual(self.client.get(action_url).status_code, 405)
            self.assertRedirects(self.client.post(action_url), change_url)
            self.assertContains(self.client.get(list_url), f">{status}<")

        self.client.force_login(self.user)
        self.assertContains(self.client.get(reverse("accounts:history")), ">Completed<")
