"""Lab 6 – send one existing order to RabbitMQ by hand (owner: Nala).

    python manage.py send_order_message 42

Useful to test the Karavan route before the checkout sends messages itself.
If the order has no erp_order_uuid yet, a new one is saved first (it is the correlationId).
"""
from django.core.management.base import BaseCommand, CommandError

from orders.messaging import (MessagingUnavailable, OrderMessageError,
                              new_correlation_id, send_order_message)
from orders.models import Order


class Command(BaseCommand):
    help = "Send an order message to the 'shop-orders' queue (RabbitMQ)."

    def add_arguments(self, parser):
        parser.add_argument("order_id", type=int)

    def handle(self, *args, order_id, **options):
        order = Order.objects.filter(pk=order_id).select_related("customer").first()
        if order is None:
            raise CommandError(f"Order #{order_id} does not exist.")
        if not order.erp_order_uuid:
            order.erp_order_uuid = new_correlation_id()
            order.save(update_fields=["erp_order_uuid"])
        try:
            message = send_order_message(order)
        except (OrderMessageError, MessagingUnavailable) as error:
            raise CommandError(str(error)) from error
        self.stdout.write(self.style.SUCCESS(f"Sent order #{order.pk}: {message}"))
