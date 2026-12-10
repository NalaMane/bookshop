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


def add_live_order_status(orders):
    """Set each customer-visible status using the exact ERP order UUID."""
    order_uuids = {order.erp_order_uuid for order in orders if order.erp_order_uuid}
    statuses = {}
    if order_uuids:
        try:
            statuses = erp.get_order_statuses(order_uuids)
        except erp.ERPError as error:
            logger.warning("ERP order status unavailable: %s", error)

    for order in orders:
        if order.erp_order_uuid or order.erp_order_id is not None:
            code = statuses.get(str(order.erp_order_uuid))
            order.display_status = ERP_STATUS_LABELS.get(code, "Status unavailable")
        else:
            order.display_status = order.get_status_display()
