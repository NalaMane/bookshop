# Lab 6 – Karavan project `shop-order-integration`

Copy the `*.camel.yaml` files into one Karavan project (or let Karavan sync them from the shared Git repo).

| File | Owner | What it does |
|---|---|---|
| `shop-orders-to-erp.camel.yaml` | Svenja | `shop-orders` → translate → `POST Orders` (OData) → answer on `shop-order-responses` |
| `enrich-order.camel.yaml` | Fabian | `direct:enrich-order`: look up ERP IDs |
| error handling | Fabian | retry, FAILED answer via `direct:send-order-response`, dead letter queue |

## Messages

Shop → `shop-orders` (`correlationId` = the shop order's `erp_order_uuid`, must be a UUID):

```json
{ "correlationId": "1b4e28ba-2fa1-11d2-883f-0016d3cca427", "customerEmail": "anna@example.com",
  "items": [ { "isbn": "9780547928227", "quantity": 2 } ] }
```

Karavan → `shop-order-responses`:

```json
{ "correlationId": "1b4e28ba-…", "status": "CONFIRMED", "erpOrderId": 5, "message": "" }
{ "correlationId": "1b4e28ba-…", "status": "FAILED", "erpOrderId": null, "message": "Not enough stock for 9780547928227" }
```

## Contract for `direct:enrich-order` (Fabian)

In: the shop message (JSON string). Out: the same JSON plus the ERP IDs and prices:

```json
{ "correlationId": "1b4e28ba-…", "customerEmail": "anna@example.com",
  "customerId": "<ERP Customers.ID>",
  "items": [ { "isbn": "9780547928227", "quantity": 2, "productId": "<ERP Products.ID>", "price": 12.99 } ] }
```

Lookups: `GET /odata/v4/simple-erp/Customers?$filter=email eq '…'` and
`GET /odata/v4/simple-erp/Products?$filter=productID eq '<isbn>'`.

The main route then sends this deep insert to the ERP. The ERP order `ID` is the `correlationId`,
so a retry can never create the same order twice (a second POST fails instead of duplicating).

```json
{ "ID": "1b4e28ba-…", "customer_ID": "…", "orderDate": "2026-12-11", "orderAmount": 25.98, "currency_code": "EUR",
  "items": [ { "product_ID": "…", "quantity": 2, "itemAmount": 25.98, "currency_code": "EUR" } ] }
```

## Tested (11.12.2026, Karavan devmode 4.22.2 + Mini-ERP + RabbitMQ)

Test message on `shop-orders` → ERP order #2 created → `{"status": "CONFIRMED", "erpOrderId": 2}` on `shop-order-responses`.

Notes for error handling (Fabian):
- Both queues must exist as **durable** before the route starts (the RabbitMQ source does not create them;
  the shop's sender/listener declare them with `durable=True`).
- The ERP returns `price` as a string (`"12.99"`), the route accepts string or number.
- Without error handling, the RabbitMQ source retries a failed message a few times and then drops it.
  If the ERP already created the order and a later step fails, the retry `POST` with the same `ID`
  returns **HTTP 500** (duplicate key): treat it as "already created" (`GET Orders(<correlationId>)`) instead of FAILED.

## Testing before Fabian's route exists

Temporary stub (do **not** keep it once `enrich-order.camel.yaml` is there, two routes cannot
consume the same `direct:` endpoint). Put real IDs from the ERP (`/odata/v4/simple-erp/Customers`,
`/Products`) into it:

```yaml
- route:
    id: enrich-order-stub
    from:
      uri: direct:enrich-order
      steps:
        - setBody:
            expression:
              jq:
                expression: >-
                  .customerId = "<customer ID>"
                  | .items |= map(.productId = "<product ID>" | .price = 12.99)
```

Then send a message by hand in RabbitMQ (http://localhost:15672 → Queues → `shop-orders` → Publish message)
and watch the answer arrive in `shop-order-responses`.

Needs in `C:\karavan\.env`: `ERP_USER=service-user`, `ERP_PASSWORD=service-user`; ERP running with `cds watch` on port 4004.
