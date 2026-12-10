"""Lab 3 – the ONE module that talks to the Mini-ERP (owner: Nala).

The ERP (SAP CAP, `cds watch`) is the single source of truth for stock and
orders. The rest of the shop never calls the ERP directly – it only uses the
functions below:

    from bookshop import erp_client as erp

    erp.get_products()                 # all ERP products (list of dicts)
    erp.get_stock("9780547928227")     # -> 24, or None if the ERP doesn't know the ISBN
    erp.get_stock_map()                # -> {"9780547928227": 24, ...}  (one call for a list page)
    erp.find_customer("a@b.de")        # -> ERP customer UUID, or None
    erp.create_order(customer_id, [("9780547928227", 2)])   # -> ERP order number and UUID

The ERP REST API handles products and customers. The OData Orders entity
returns the order UUID at creation and exposes the current fulfillment status.
Login: Basic Auth with the technical user (role "system-integration").
URL, user, password, timeout and retries come from settings.py / .env.

Errors – catch these in your views:
    ERPUnavailable      ERP down / too slow / 5xx, even after retries  -> "please try again later"
    InsufficientStock   409 from the ERP, e.g. "3 exceeds stock for product #…" -> show .message
    ERPBusinessError    other "no" from the ERP (422, unknown ISBN …)  -> show .message
    ERPConfigError      401/403/404: wrong URL or login – a setup problem, logged as error
All of them inherit from ERPError, so `except erp.ERPError` catches everything.

Retry rules: only technical errors are retried (connection error, timeout, 5xx),
with a short pause (0.5 s, 1 s, …). A business "no" (409/422) or a login error
is never retried – asking again won't change the answer.
Order creation uses the same UUID on each retry and checks whether the ERP
already saved that order before retrying.
"""
import logging
import time
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from urllib.parse import quote, urlencode
from uuid import NAMESPACE_URL, UUID, uuid4, uuid5

import requests
from django.conf import settings

logger = logging.getLogger(__name__)

# One session = re-uses the TCP connection to the ERP (faster than a new one per call).
_session = requests.Session()


# --------------------------------------------------------------------------- errors


class ERPError(Exception):
    """Base class for every ERP problem."""

    def __init__(self, message, status=None):
        super().__init__(message)
        self.message = message
        self.status = status


class ERPUnavailable(ERPError):
    """ERP not reachable, timed out or returned 5xx – even after all retries."""


class ERPConfigError(ERPError):
    """401/403/404 – wrong URL, user or password in the settings/.env."""


class ERPBusinessError(ERPError):
    """The ERP understood the request and said no (e.g. 422)."""


class InsufficientStock(ERPBusinessError):
    """409 – not enough stock for at least one product."""


# --------------------------------------------------------------------------- low level


def _url(function):
    return f"{settings.ERP_API_URL.rstrip('/')}/{function}"


def _error_message(response):
    """CAP sends errors as {"error": {"code": "409", "message": "..."}}."""
    try:
        return response.json()["error"]["message"]
    except (ValueError, KeyError, TypeError):
        return response.text[:300] or f"HTTP {response.status_code}"


def _raise_for_status(response):
    status = response.status_code
    if status < 400:
        return
    message = _error_message(response)
    if status in (401, 403, 404):
        logger.error("ERP config problem (%s) for %s: %s", status, response.url, message)
        raise ERPConfigError(
            f"ERP rejected the request ({status}) – check ERP_API_URL / ERP_USER / ERP_PASSWORD.",
            status,
        )
    if status == 409:
        raise InsufficientStock(message, status)
    raise ERPBusinessError(message, status)


def _send(method, function, payload=None, *, base_url=None):
    """One HTTP call, no retry. Technical problems become ERPUnavailable."""
    try:
        response = _session.request(
            method,
            _url(function) if base_url is None else f"{base_url.rstrip('/')}/{function}",
            json=payload,
            auth=(settings.ERP_USER, settings.ERP_PASSWORD),
            timeout=settings.ERP_TIMEOUT,
        )
    except requests.Timeout as error:
        raise ERPUnavailable(f"ERP did not answer within {settings.ERP_TIMEOUT} s.") from error
    except requests.ConnectionError as error:
        raise ERPUnavailable("ERP is not reachable (is `cds watch` running?).") from error
    if response.status_code >= 500:
        raise ERPUnavailable(f"ERP error {response.status_code}: {_error_message(response)}", response.status_code)
    _raise_for_status(response)
    return response


def _pause(attempt):
    """0.5 s, 1 s, 2 s … between tries."""
    time.sleep(settings.ERP_RETRY_DELAY * (2 ** (attempt - 1)))


def _call(method, function, payload=None, *, base_url=None):
    """HTTP call with retries for technical errors only. Returns parsed JSON (or None)."""
    attempts = max(1, settings.ERP_RETRIES)
    for attempt in range(1, attempts + 1):
        try:
            response = _send(method, function, payload, base_url=base_url)
            try:
                return response.json() if response.content else None
            except ValueError as error:
                raise ERPUnavailable("The ERP returned an invalid JSON response.") from error
        except ERPUnavailable as error:
            logger.warning("ERP %s %s failed (try %s/%s): %s", method, function, attempt, attempts, error)
            if attempt == attempts:
                raise
            _pause(attempt)


# --------------------------------------------------------------------------- products & stock


def get_products():
    """All ERP products: [{"ID": uuid, "productID": isbn, "name", "price": Decimal, "currency", "stock": int}, …]"""
    products = _call("GET", "products()") or []
    for product in products:
        if product.get("price") is not None:
            product["price"] = Decimal(str(product["price"]))
    return products


def get_product(isbn):
    """One ERP product by ISBN (the ERP's productID), or None. The ERP has no single-product call."""
    isbn = str(isbn).strip()
    return next((p for p in get_products() if p.get("productID") == isbn), None)


def get_stock(isbn):
    """Current stock for one ISBN, or None if the ERP doesn't know this book."""
    product = get_product(isbn)
    return None if product is None else int(product.get("stock") or 0)


def get_stock_map():
    """{isbn: stock} for all ERP products – one ERP call for a whole list page."""
    return {p["productID"]: int(p.get("stock") or 0) for p in get_products()}


# --------------------------------------------------------------------------- customers


def get_customers():
    """All ERP customers: [{"customerID": uuid, "name", "email", …}]"""
    return _call("GET", "customers()") or []


def find_customer(email):
    """ERP customer UUID for this email (case-insensitive), or None."""
    customer = find_customer_record(email)
    return customer["customerID"] if customer else None


def find_customer_record(email):
    """Return the ERP customer data matched by email."""
    email = (email or "").strip().lower()
    if not email:
        return None
    for customer in get_customers():
        if (customer.get("email") or "").strip().lower() == email:
            return customer
    return None


def create_customer(email, name, address):
    """Create an ERP customer and return its UUID, including after a lost response."""
    if len(email) > 100:
        raise ERPBusinessError("The ERP accepts email addresses up to 100 characters. Update your profile to order.")

    # Concurrent requests for this email and retries share the same primary key.
    customer_id = str(uuid5(NAMESPACE_URL, f"urn:bookshop:erp-customer:{email}"))
    payload = {
        "ID": customer_id,
        "email": email,
        "name": name[:100],
        **address,
    }
    try:
        customer = _call("POST", "Customers", payload, base_url=_odata_url())
    except (ERPUnavailable, ERPBusinessError):
        existing_id = find_customer(email)
        if existing_id:
            return existing_id
        raise
    if isinstance(customer, dict) and customer.get("ID") == customer_id:
        return customer_id
    existing_id = find_customer(email)
    if existing_id:
        return existing_id
    raise ERPUnavailable("The ERP did not return a customer confirmation.")


def update_customer_address(customer, address):
    """Keep a matched ERP customer's address in sync when it changes."""
    current = {**customer, "country_code": customer.get("country_code", customer.get("country"))}
    changes = {field: value for field, value in address.items() if current.get(field) != value}
    if changes:
        try:
            customer_id = UUID(customer["customerID"])
        except (ValueError, KeyError) as error:
            raise ERPUnavailable("The ERP did not return a valid customer reference.") from error
        _call("PATCH", f"Customers({customer_id})", changes, base_url=_odata_url())


# --------------------------------------------------------------------------- orders


def get_orders():
    """All ERP orders: [{"orderID": int, "customer": uuid, "orderDate", "orderAmount", "orderStatus", "items": […]}]"""
    return _call("GET", "orders()") or []


@dataclass(frozen=True)
class ERPOrder:
    number: int
    uuid: UUID


def _odata_url():
    if settings.ERP_ODATA_URL:
        return settings.ERP_ODATA_URL
    erp_root = settings.ERP_API_URL.rstrip("/").removesuffix("/rest/api")
    return f"{erp_root}/odata/v4/simple-erp"


def _order_reference(order, order_uuid):
    if isinstance(order, dict) and order.get("ID") == str(order_uuid):
        number = order.get("orderID")
        if type(number) is int and number > 0:
            return ERPOrder(number, order_uuid)
    raise ERPUnavailable("The ERP did not return a valid order reference.")


def _read_orders(filter_expression, fields):
    query = urlencode({"$filter": filter_expression, "$select": fields}, quote_via=quote)
    result = _call("GET", f"Orders?{query}", base_url=_odata_url())
    if not isinstance(result, dict) or not isinstance(result.get("value"), list):
        raise ERPUnavailable("The ERP did not return an order list.")
    return result["value"]


def _find_created_order(order_uuid):
    orders = _read_orders(f"ID eq {order_uuid}", "ID,orderID")
    return _order_reference(orders[0], order_uuid) if orders else None


def get_order_statuses(order_uuids):
    """Fetch current ERP status codes for the supplied order UUIDs."""
    ids = sorted(str(order_uuid) for order_uuid in order_uuids)
    statuses = {}
    # Keep the filter small enough for a GET even for a long purchase history.
    for offset in range(0, len(ids), 40):
        order_filter = " or ".join(f"ID eq {order_uuid}" for order_uuid in ids[offset:offset + 40])
        orders = _read_orders(order_filter, "ID,orderStatus_code")
        for order in orders:
            if (
                isinstance(order, dict)
                and isinstance(order.get("ID"), str)
                and isinstance(order.get("orderStatus_code"), str)
            ):
                statuses[order["ID"]] = order["orderStatus_code"]
    return statuses


def apply_order_action(order_uuid, action):
    """Run a Mini-ERP fulfillment action for the exact order."""
    _send("POST", f"Orders({order_uuid})/SimpleERPService.{action}", {}, base_url=_odata_url())


def create_order(customer_id, items, currency="EUR"):
    """Create a purchase order in the ERP and return its number and UUID.

    customer_id: ERP customer UUID (see find_customer and create_customer)
    items:       [(isbn, quantity), …]

    ISBNs are mapped to the ERP's internal product UUIDs and prices are taken
    from the ERP right now (the ERP is the source of truth). The ERP checks the
    stock and reduces it itself.

    Raises InsufficientStock (409), ERPBusinessError (unknown ISBN, 422),
    ERPUnavailable, ERPConfigError.
    """
    if not items:
        raise ERPBusinessError("An order must contain at least one book.")

    products = {p["productID"]: p for p in get_products()}
    order_items = []
    for isbn, quantity in items:
        product = products.get(str(isbn).strip())
        if product is None:
            raise ERPBusinessError(f"Book {isbn} is not available in the ERP.")
        if int(quantity) < 1:
            raise ERPBusinessError("Quantity must be at least 1.")
        line_amount = (product["price"] * int(quantity)).quantize(Decimal("0.01"))
        order_items.append(
            {
                "product_ID": product["ID"],
                "quantity": int(quantity),
                "itemAmount": float(line_amount),
                "currency_code": currency,
            }
        )
    total = sum((Decimal(str(i["itemAmount"])) for i in order_items), Decimal("0")).quantize(Decimal("0.01"))

    order_uuid = uuid4()
    payload = {
        "ID": str(order_uuid),
        "customer_ID": customer_id,
        "orderDate": date.today().isoformat(),
        "orderAmount": float(total),
        "currency_code": currency,
        "items": order_items,
    }
    attempts = max(1, settings.ERP_RETRIES)
    for attempt in range(1, attempts + 1):
        try:
            response = _send("POST", "Orders", payload, base_url=_odata_url())
            try:
                return _order_reference(response.json(), order_uuid)
            except ValueError as error:
                raise ERPUnavailable("The ERP returned an invalid order confirmation.") from error
        except ERPUnavailable as error:
            logger.warning("ERP order creation failed (try %s/%s): %s", attempt, attempts, error)
            try:
                existing = _find_created_order(order_uuid)
            except ERPUnavailable:
                existing = None
            if existing is not None:
                return existing
            if attempt == attempts:
                raise
            _pause(attempt)
        except ERPBusinessError:
            # A previous request may have committed between the lookup and retry.
            if attempt > 1:
                existing = _find_created_order(order_uuid)
                if existing is not None:
                    return existing
            raise


# --------------------------------------------------------------------------- health


def is_available():
    """True if the ERP answers right now (single quick call, no retries)."""
    try:
        _send("GET", "customers()")
        return True
    except ERPError:
        return False
