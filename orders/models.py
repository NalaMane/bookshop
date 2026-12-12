from django.conf import settings
from django.db import models

from products.models import Product


class Order(models.Model):
    class Status(models.TextChoices):
        PENDING = "pending", "Pending"
        SHIPPED = "shipped", "Shipped"
        COMPLETED = "completed", "Completed"
        FAILED = "failed", "Failed"  # Lab 6: the ERP rejected the order message

    customer = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="orders")
    created_at = models.DateTimeField(auto_now_add=True)
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.PENDING)
    shipping_address = models.TextField()  # copied from the profile at checkout
    total_price = models.DecimalField(max_digits=10, decimal_places=2, default=0)
    erp_order_id = models.PositiveIntegerField(null=True, blank=True)
    erp_order_uuid = models.UUIDField(null=True, blank=True, unique=True)
    # Lab 6: why the ERP rejected the order (from the response queue), shown to the customer
    erp_message = models.CharField(max_length=500, blank=True, default="", db_default="")  # db_default: teammates without this code can still save orders

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return f"Order #{self.pk} ({self.customer.username})"

    @property
    def awaiting_erp_confirmation(self):
        return (
            self.erp_order_uuid is not None
            and self.erp_order_id is None
            and self.status != self.Status.FAILED
        )

    def recalculate_total(self):
        self.total_price = sum(item.subtotal for item in self.items.all())
        self.save(update_fields=["total_price"])


class OrderItem(models.Model):
    """One line of an order. Name and price are copied at checkout, so the
    history stays correct even if the book is later edited or deleted."""

    order = models.ForeignKey(Order, on_delete=models.CASCADE, related_name="items")
    product = models.ForeignKey(Product, on_delete=models.SET_NULL, null=True)
    product_name = models.CharField(max_length=200)
    unit_price = models.DecimalField(max_digits=8, decimal_places=2)
    quantity = models.PositiveIntegerField(default=1)

    @property
    def subtotal(self):
        return self.unit_price * self.quantity

    def __str__(self):
        return f"{self.quantity} × {self.product_name}"
