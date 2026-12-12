"""Cart & orders app - owner: Agasi.

Basic working cart (add / +/- quantity / remove) and checkout.
ERP-linked orders display their current fulfillment status from the ERP.
"""
from uuid import UUID

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import ValidationError
from django.core.validators import validate_email
from django.db import transaction
from django.http import JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST

from accounts.erp_customers import sync_erp_customer
from products.models import Product
from products.stock import add_live_stock

from .cart import Cart
from .messaging import MessagingUnavailable, OrderMessageError, new_correlation_id, send_order_message
from .models import Order, OrderItem
from .status import add_live_order_status

CHECKOUT_ATTEMPT_KEY = "checkout_attempt"


def _is_ajax(request):
    return request.headers.get("X-Requested-With") == "XMLHttpRequest"


def _cart_json(request, message, *, error=False):
    return JsonResponse(
        {
            "success": not error,
            "message": message,
            "cart_count": len(Cart(request)),
        },
        status=400 if error else 200,
    )


def _cart_totals(request):
    cart = Cart(request)
    return cart, cart.total()


def cart_detail(request):
    cart = Cart(request)
    items = cart.items()
    add_live_stock([item["product"] for item in items])
    return render(request, "orders/cart.html", {"items": items, "total": cart.total()})


@require_POST
def cart_add(request, product_id):
    product = get_object_or_404(Product, pk=product_id)
    add_live_stock([product])
    try:
        Cart(request).add(product.pk)
    except ValueError as error:
        if _is_ajax(request):
            return _cart_json(request, str(error), error=True)
        messages.error(request, str(error))
        return redirect(request.META.get("HTTP_REFERER", "orders:cart"))  # stay on the same page
    if _is_ajax(request):
        return JsonResponse(
            {
                "success": True,
                "message": f'"{product.name}" added to cart.',
                "cart_count": len(Cart(request)),
                "quantity": Cart(request).data[str(product.pk)],
                "stock": product.live_stock,
            }
        )
    messages.success(request, f'"{product.name}" added to cart.')
    return redirect(request.META.get("HTTP_REFERER", "orders:cart"))


@require_POST
def cart_update(request, product_id):
    """Set the quantity. Template sends quantity = current +/- 1. 0 removes the item."""
    raw_quantity = request.POST.get("quantity", "")
    product = get_object_or_404(Product, pk=product_id)
    add_live_stock([product])
    try:
        quantity = int(raw_quantity)
    except (TypeError, ValueError):
        if _is_ajax(request):
            return _cart_json(request, "Please enter a valid quantity.", error=True)
        messages.error(request, "Please enter a valid quantity.")
        return redirect("orders:cart")

    if quantity < 0:
        if _is_ajax(request):
            return _cart_json(request, "Quantity cannot be negative.", error=True)
        messages.error(request, "Quantity cannot be negative.")
        return redirect("orders:cart")

    try:
        Cart(request).set(product_id, quantity)
    except ValueError as error:
        if _is_ajax(request):
            return _cart_json(request, str(error), error=True)
        messages.error(request, str(error))
        return redirect("orders:cart")
    if _is_ajax(request):
        cart, total = _cart_totals(request)
        return JsonResponse(
            {
                "success": True,
                "message": "Basket updated.",
                "cart_count": len(Cart(request)),
                "quantity": Cart(request).data.get(str(product.pk), 0),
                "stock": product.live_stock,
                "subtotal": str(product.price * Cart(request).data.get(str(product.pk), 0)),
                "total": str(total),
            }
        )
    messages.success(request, "Basket updated.")
    # return redirect("orders:cart")
    return redirect(request.META.get("HTTP_REFERER", "orders:cart"))


@require_POST
def cart_remove(request, product_id):
    Cart(request).remove(product_id)
    if _is_ajax(request):
        _, total = _cart_totals(request)
        return JsonResponse(
            {
                "success": True,
                "message": "Item removed from your basket.",
                "cart_count": len(Cart(request)),
                "removed": True,
                "total": str(total),
            }
        )
    messages.success(request, "Item removed from your basket.")
    return redirect("orders:cart")


@login_required
def checkout(request):
    cart = Cart(request)
    items = cart.items()
    if not items:
        messages.warning(request, "Your cart is empty.")
        return redirect("orders:cart")

    profile = request.user.profile
    address_fields = {
        "street": profile.street,
        "house number": profile.house_number,
        "postal code": profile.postal_code,
        "city": profile.city,
        "country": profile.country,
    }
    missing = [label for label, value in address_fields.items() if not value.strip()]
    if missing:
        messages.error(request, f"Please complete your shipping address before ordering. Missing: {', '.join(missing)}.")
        return redirect("accounts:profile")

    try:
        validate_email(request.user.email.strip())
    except ValidationError:
        messages.error(request, "Please add a valid email address to your profile before ordering.")
        return redirect("accounts:profile")

    unavailable_books = [item["product"].name for item in items if not item["product"].erp_id]
    if unavailable_books:
        messages.error(request, f"These books are missing an ERP product ID: {', '.join(unavailable_books)}.")
        return redirect("orders:cart")

    # Reuse the UUID for retries of the same basket, including if RabbitMQ
    # received the message but the publisher never got its confirmation.
    attempt = request.session.get(CHECKOUT_ATTEMPT_KEY)
    if not attempt or attempt["basket"] != cart.data:
        attempt = {"basket": dict(cart.data), "uuid": str(new_correlation_id())}
        request.session[CHECKOUT_ATTEMPT_KEY] = attempt

    if request.method != "POST":
        return render(request, "orders/checkout.html", {"items": items, "total": cart.total()})

    with transaction.atomic():
        order, created = Order.objects.get_or_create(
            customer=request.user,
            erp_order_uuid=UUID(attempt["uuid"]),
            defaults={"shipping_address": profile.address},
        )
        if created:
            for item in items:
                product = item["product"]
                OrderItem.objects.create(
                    order=order,
                    product=product,
                    product_name=product.name,
                    unit_price=product.price,
                    quantity=item["quantity"],
                )
            order.recalculate_total()

    # A reply may arrive as soon as the broker accepts the message. The order
    # and its lines must already be committed and visible to the listener.
    if order.awaiting_erp_confirmation:
        # Also cover existing sign-ins and local ERPs that have restarted.
        sync_erp_customer(request.user)
        try:
            send_order_message(order)
        except MessagingUnavailable:
            messages.error(
                request,
                "We couldn't confirm that your order was sent. Your basket is still here. "
                "Try placing the same order again to retry it.",
            )
            return redirect("orders:checkout")
        except OrderMessageError:
            messages.error(request, "This order couldn't be sent. Please check your basket and profile.")
            return redirect("orders:cart")

    cart.clear()
    request.session.pop(CHECKOUT_ATTEMPT_KEY, None)
    messages.success(request, f"Bookshop order #{order.pk} submitted.")
    return redirect("orders:detail", pk=order.pk)


@login_required
def order_detail(request, pk):
    order = get_object_or_404(Order, pk=pk, customer=request.user)
    add_live_order_status([order])
    if request.GET.get("status") == "1":
        return JsonResponse(
            {
                "status": order.display_status,
                "erp_order_id": order.erp_order_id,
                "awaiting_confirmation": order.awaiting_erp_confirmation,
            },
            headers={"Cache-Control": "no-store"},
        )
    return render(request, "orders/order_detail.html", {"order": order})
