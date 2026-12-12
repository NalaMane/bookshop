(() => {
    const orderStatus = document.querySelector("#order-status");
    const statusLabel = orderStatus.querySelector("[data-status-label]");
    const erpOrderNumber = orderStatus.querySelector("[data-erp-order-number]");
    const refreshLink = orderStatus.querySelector("[data-status-refresh]");
    const pollInterval = 2000;
    const stopAt = Date.now() + 60000;

    async function refreshStatus() {
        try {
            const response = await fetch(orderStatus.dataset.statusUrl, {cache: "no-store"});
            if (response.ok && !response.redirected) {
                const order = await response.json();
                if (!order.awaiting_confirmation) {
                    statusLabel.textContent = order.status;
                    if (order.erp_order_id !== null) {
                        erpOrderNumber.textContent = `ERP order #${order.erp_order_id}`;
                        erpOrderNumber.hidden = false;
                    }
                    refreshLink.hidden = true;
                    return;
                }
            }
        } catch {
            // A temporary connection failure can recover on the next check.
        }
        if (Date.now() < stopAt) {
            setTimeout(refreshStatus, pollInterval);
        }
    }

    setTimeout(refreshStatus, pollInterval);
})();
