from django.contrib import admin, messages
from django.contrib.admin.views.main import ChangeList
from django.core.exceptions import PermissionDenied
from django.http import Http404, HttpResponseNotAllowed
from django.shortcuts import redirect
from django.urls import path, reverse

from bookshop import erp_client as erp

from .models import Order, OrderItem
from .status import ERP_STATUS_ACTIONS, add_live_order_status


class OrderChangeList(ChangeList):
    def get_results(self, request):
        super().get_results(request)
        add_live_order_status(self.result_list)


class OrderItemInline(admin.TabularInline):
    model = OrderItem
    extra = 0


@admin.register(Order)
class OrderAdmin(admin.ModelAdmin):
    list_display = ("id", "customer", "created_at", "current_status", "total_price")
    list_select_related = ("customer",)
    change_form_template = "admin/orders/order/change_form.html"
    inlines = [OrderItemInline]

    def get_changelist(self, request, **kwargs):
        return OrderChangeList

    @admin.display(description="Status")
    def current_status(self, order):
        return order.display_status

    def get_exclude(self, request, obj=None):
        if obj and (obj.erp_order_uuid or obj.erp_order_id is not None):
            return ("status",)
        return super().get_exclude(request, obj)

    def render_change_form(self, request, context, add=False, change=False, form_url="", obj=None):
        if obj and (obj.erp_order_uuid or obj.erp_order_id is not None):
            add_live_order_status([obj])
            context["erp_status"] = obj.display_status
            if self.has_change_permission(request, obj) and not context.get("is_popup"):
                context["erp_actions"] = ERP_STATUS_ACTIONS.get(obj.erp_status_code, {})
        return super().render_change_form(request, context, add, change, form_url, obj)

    def get_urls(self):
        return [
            path(
                "<int:order_id>/erp-action/<str:action>/",
                self.admin_site.admin_view(self.erp_action),
                name="orders_order_erp_action",
            ),
        ] + super().get_urls()

    def erp_action(self, request, order_id, action):
        if request.method != "POST":
            return HttpResponseNotAllowed(["POST"])
        order = self.get_object(request, str(order_id))
        if order is None:
            raise Http404
        if not self.has_change_permission(request, order):
            raise PermissionDenied

        add_live_order_status([order])
        available_actions = ERP_STATUS_ACTIONS.get(order.erp_status_code, {})
        if action not in available_actions:
            self.message_user(request, "This action is unavailable for the current ERP status.", messages.ERROR)
        else:
            try:
                erp.apply_order_action(order.erp_order_uuid, action)
            except erp.ERPError:
                self.message_user(request, "Could not confirm the status change. Check the current ERP status.", messages.ERROR)
            else:
                self.message_user(request, "Order status updated in the ERP.")
        return redirect(reverse("admin:orders_order_change", args=[order.pk], current_app=self.admin_site.name))
