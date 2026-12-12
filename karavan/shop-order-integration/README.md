# Lab 6 — Shop order integration

The `shop-order-integration` project takes Bookshop purchase orders from RabbitMQ, creates orders in Mini-ERP, and returns the result to Bookshop. Follow the [demo setup](../../README.md#run-the-final-version) to run the services, import the three route files and RabbitMQ Kamelets into one Karavan project, and start the response listener.

| Route file | Contribution | Purpose |
| --- | --- | --- |
| [`shop-orders-to-erp.camel.yaml`](shop-orders-to-erp.camel.yaml) | Svenja Herrmann | Consumes `shop-orders`, calls `direct:enrich-order`, translates the request into an OData order with line items, and publishes replies to `shop-order-responses`. |
| [`enrich-order.camel.yaml`](enrich-order.camel.yaml) | Fabjan Elezi | Validates the request and resolves the ERP customer, product IDs, prices, and stock. |
| [`order-error-handling.camel.yaml`](order-error-handling.camel.yaml) | Fabjan Elezi | Handles ERP retries, failure replies, recovery from duplicate order submissions, and malformed requests. |

## Request and reply

Checkout saves the Bookshop order and its line items, then publishes this JSON format to `shop-orders`. Bookshop provisions the customer at sign-in or registration and checks again at checkout. The route looks up the customer by email.

```json
{
  "correlationId": "1b4e28ba-2fa1-11d2-883f-0016d3cca427",
  "customerEmail": "anna@bookshop.test",
  "items": [{"isbn": "9780547928227", "quantity": 2}]
}
```

`direct:enrich-order` returns the request with `customerId` added to the order and `productId` and `price` added to each item. The main route posts to `/odata/v4/simple-erp/Orders`, using `correlationId` as the ERP order's `ID`. Reusing that ID protects against duplicate inserts.

Karavan publishes one of these reply formats to `shop-order-responses`:

```json
{
  "correlationId": "1b4e28ba-2fa1-11d2-883f-0016d3cca427",
  "status": "CONFIRMED",
  "erpOrderId": 5,
  "message": ""
}
```

```json
{
  "correlationId": "1b4e28ba-2fa1-11d2-883f-0016d3cca427",
  "status": "FAILED",
  "erpOrderId": null,
  "message": "Not enough stock for 9780547928227"
}
```

The listener matches the reply to the Bookshop order using `erp_order_uuid`, then stores the ERP number or failure reason. `CONFIRMED` reports order creation. Mini-ERP remains the source of fulfillment status.

## Verification

Place a new order in Bookshop and verify the ERP number appears on the order page. The response listener reports the matching Bookshop order in its terminal. For an isolated route test, stop the listener and use the [manual RabbitMQ test](../../README.md#5-verify-the-integration). A request sent directly to RabbitMQ needs an email already registered in the ERP. See [Fabjan’s route settings and test cases](README-enrichment-errors.md) for the failure cases.
