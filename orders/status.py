import logging

from bookshop import erp_client as erp

logger = logging.getLogger(__name__)

ERP_STATUS_LABELS = {
    "NEW": "Pending",
    "PICKED": "Picked",
    "SHIPPED": "Shipped",
    "COMPLETED": "Completed",
    "CANCELED": "Canceled",
}

ERP_STATUS_ACTIONS = {
    "NEW": {"pickOrder": "Pick order", "cancelOrder": "Cancel order"},
    "PICKED": {"shipOrder": "Ship order"},
    "SHIPPED": {"completeOrder": "Complete order"},
}


def _in_erp(order):
    """Lab 6: an order sent as a message only exists in the ERP once its answer
    (CONFIRMED + ERP order number) has arrived. Until then it is "waiting for ERP"."""
    return order.erp_order_id is not None


def add_live_order_status(orders):
    """Set each customer-visible status using the exact ERP order UUID."""
    order_uuids = {order.erp_order_uuid for order in orders if order.erp_order_uuid and _in_erp(order)}
    statuses = {}
    if order_uuids:
        try:
            statuses = erp.get_order_statuses(order_uuids)
        except erp.ERPError as error:
            logger.warning("ERP order status unavailable: %s", error)

    for order in orders:
        order.erp_status_code = statuses.get(str(order.erp_order_uuid))
        if order.status == order.Status.FAILED:
            order.display_status = f"Failed: {order.erp_message}" if order.erp_message else "Failed"
        elif _in_erp(order):
            order.display_status = ERP_STATUS_LABELS.get(order.erp_status_code, "Status unavailable")
        elif order.awaiting_erp_confirmation:
            order.display_status = "Pending (waiting for ERP confirmation)"
        else:
            order.display_status = order.get_status_display()
