# Lab 6: Content Enricher and error handling (Fabjan Elezi)

This is my part of our Lab 6 integration (shop → RabbitMQ → Karavan → ERP → RabbitMQ → shop).
Svenja wrote the main route `shop-orders-to-erp`, which reads the order from the queue,
translates it to an OData order and creates it in the ERP. My part:

- `enrich-order.camel.yaml`: the **Content Enricher**. It adds the ERP IDs the main route needs.
- `order-error-handling.camel.yaml`: what happens when something goes wrong. It covers retry, the FAILED answer to the shop, and the dead letter queue.

## How it fits together

```
shop-orders (queue)
   └─ shop-orders-to-erp (Svenja)
        ├─ direct:enrich-order      (me)  customerId, productId, price from the ERP
        ├─ POST Orders to the ERP   (Svenja)
        └─ answer CONFIRMED  ──►  shop-order-responses (queue)
   errors ─► route configuration shop-order-errors (me)
        ├─ FAILED answer      ──►  shop-order-responses
        └─ unreadable message ──►  shop-orders-dlq
```

## enrich-order

Input is the shop message: `{"correlationId", "customerEmail", "items": [{"isbn", "quantity"}]}`.
Output is the same message, with `customerId` added and with `productId` and `price` added to every item.

The route works in these steps:

1. It checks that `correlationId` is a UUID. Without one, the shop can never match an answer, so the message goes to the dead letter queue.
2. It checks the content: an email is given, at least one item exists, and every quantity is above 0.
3. It looks up the customer:
   - `GET Customers?$filter=tolower(email) eq '<email>'`
   - lower case, so the capitalisation of the email does not matter
4. It looks up all the products in one call:
   - `GET Products?$filter=productID in ('<isbn>', ...)`
   - this also gives the price and the stock
5. If the customer or a product is unknown, or the stock is too low, it stops with a clear message. The main route then does **not** send anything to the ERP.

## Error handling

The route configuration `shop-order-errors` has one rule: if the shop can get an answer, it gets one.
If it can't (no readable message, no correlationId), the message goes to `shop-orders-dlq`.

| What happened | Retry | What the shop gets |
|---|---|---|
| Not JSON / no valid correlationId | no | nothing, the message goes to `shop-orders-dlq` with a `dlqReason` header |
| Unknown customer or product, not enough stock, invalid items | no | FAILED with the reason |
| ERP not reachable (and 502/503/504) | 3x, after 2s, 4s, 8s | FAILED "ERP is not reachable, please try again later" |
| ERP 500 | no | first checks if the order exists already, see below |
| ERP 409 | no | FAILED "Not enough stock for <isbn>" |
| other ERP errors (e.g. 422) | no | FAILED "ERP rejected the order (HTTP ...)" |
| anything else | no | FAILED "Order could not be processed (technical error)" |

**Duplicate orders:** we use the correlationId as the ERP order ID, so the same order can't be created twice.
If the shop sends an order again, the ERP answers HTTP 500. Before any FAILED answer, my route `order-failed`
asks the ERP whether that order already exists (`GET Orders?$filter=ID eq <correlationId>`). If it does, the shop gets
CONFIRMED with the existing order number instead of a wrong FAILED.

The answer format is the one Ami's listener expects:
`{"correlationId": "...", "status": "CONFIRMED" | "FAILED", "erpOrderId": 5 | null, "message": "..."}`

## How I tested it

I tested on 11 and 12 December 2026 with Karavan 4.22.2 (dev mode, Docker), RabbitMQ and the course Mini-ERP (`cds watch`).
For the books, I loaded our `erp_seed` product CSV into the ERP.
I sent the test messages straight into `shop-orders` through the RabbitMQ HTTP API, because the shop sender isn't finished yet.
I checked the results in the Karavan log and in the queue counts.

| # | Test | Result |
|---|---|---|
| 1 | normal order (drumm@fh-aachen.de, 1x 9780590353427) | ERP order #1 created, CONFIRMED in `shop-order-responses` ✅ |
| 2 | unknown customer | FAILED "Unknown customer ...", no order in the ERP ✅ |
| 3 | message is not JSON | in `shop-orders-dlq`, reason JsonParseException ✅ |
| 4 | ERP stopped | 3 retries after 2s, 4s, 8s, then FAILED "ERP is not reachable ..." ✅ |
| 5 | same order sent twice | 2nd: ERP 500, check found it, then CONFIRMED with order #1 ✅ |
| 6 | unknown ISBN | FAILED "Unknown product 9999999999999" ✅ |
| 7 | quantity 999, stock 20 | FAILED "Not enough stock for 9780590353427" ✅ |
| 8 | quantity 0 | FAILED "Invalid order: ..." ✅ |
| 9 | valid JSON without correlationId | in `shop-orders-dlq`, reason "no valid correlationId" ✅ |

After Svenja's 2 changes to `shop-orders-to-erp.camel.yaml` (see below), I ran tests 1 and 3 again with exactly
the files in this folder. Both passed again (ERP order #2 CONFIRMED, broken message went to the DLQ).

**Not tested:** the rules for ERP answers 409, 422 and 502/503/504 exist, but the Mini-ERP doesn't produce these answers,
so they never triggered. ERP-down (test 4) uses the same retry settings as the 502/503/504 rule.

## Things we found while testing (important for the whole group)

1. **Both routes need `routeConfigurationId: shop-order-errors`:** Svenja's main route and my enrich route (both have it now).
   - If enrich-order doesn't have it, an error there is caught by Camel's default error handler inside that sub-route.
   - The main route then doesn't handle it again, and the order just disappears: no answer, nothing in the DLQ.
   - We saw exactly this in a test before the fix.
2. **Use the plain ERP URL** (`http://host.docker.internal:4004/odata/v4/simple-erp/Orders`).
   - In plain Camel that placeholder is fine, but Karavan 4.22 rewrites `{{erp.odata.url:http://...}}/Orders` to `{{erp.odata.url` (it splits at the `:`) once the file is opened in its editor, and then the route doesn't start.
   - `{{erp.odata.url}}/Orders` doesn't work either, because Karavan drops the `/Orders` part.
3. **In `application.properties`, set `camel.main.logLanguage=simple`.**
   - Karavan's default is `groovy`, and then every log line with `${body}` crashes.
4. **The ERP only has the course's two bikes.**
   - Our books are in `erp_seed/de.fhaachen.simpleerp-Products.csv`.
   - Copy that file into `simple-erp/db/data/` (a new folder, so nothing tracked in the course repo is changed) and restart `cds watch`.
5. **The three queues must exist as durable queues** before starting: `shop-orders`, `shop-order-responses` and `shop-orders-dlq`.

## Enterprise Integration Patterns in my part

- **Content Enricher:** enrich-order adds `customerId`, `productId` and `price` from the ERP to the shop message.
- **Correlation Identifier:** the shop's `correlationId` is in every answer, and it is also the ERP order ID.
- **Idempotent Receiver:** the same order twice still gives only one ERP order and the right answer.
  - This is implemented through the ERP: the order ID is the correlationId, and the route checks before answering FAILED.
  - It does not use Camel's idempotentConsumer.
- **Dead Letter Channel:** messages that can't be answered go to `shop-orders-dlq` with the reason.
  - Strictly speaking, for broken messages this is closer to an **Invalid Message Channel**: the message arrived fine but can't be processed.
- **Retry (Camel redelivery):** 3 retries (4 attempts in total) with exponential backoff when the ERP is not reachable.
