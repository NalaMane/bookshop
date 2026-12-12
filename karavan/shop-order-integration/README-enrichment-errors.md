# Lab 6 — Content enrichment and error handling

Fabjan Elezi implemented the [enrichment route](enrich-order.camel.yaml) and [error handling](order-error-handling.camel.yaml) used by Svenja Herrmann’s [main order route](shop-orders-to-erp.camel.yaml). See the [request and reply contract](README.md) and [final demo setup](../../README.md#run-the-final-version).

## Enrichment

1. Validate the UUID, customer email field, and positive item quantities.
2. Resolve the ERP customer with a case-insensitive lookup of the email. Bookshop provisions ERP customers on sign-in or registration and checks again at checkout. A message submitted directly to RabbitMQ uses an existing ERP customer.
3. Look up all item ISBNs in one product request. Add each ERP product UUID and price, and reject unknown products or quantities above available stock.
4. Return the enriched order to the main route for translation and OData order creation. The route accepts ERP prices represented as strings or numbers.

## Failure and retry behavior

| Input or failure | Route behavior |
| --- | --- |
| Malformed JSON or unusable correlation UUID | Send the original message to `shop-orders-dlq` with a `dlqReason` header. |
| Unknown customer or product, insufficient stock, or invalid items | Return `FAILED` with the reason. |
| ERP unreachable or HTTP 502, 503, or 504 | Retry three times with delays of 2, 4, and 8 seconds, then return `FAILED` if processing still fails. |
| ERP HTTP 500 | Check whether the order already exists with the correlation UUID. Return `CONFIRMED` with its order number if found, otherwise return `FAILED`. |
| ERP HTTP 409 | Return `FAILED` with the stock rejection. |
| Other ERP rejection, such as HTTP 422 | Return `FAILED` with the HTTP rejection. |

For a correlatable failure, the error route checks the ERP order UUID before returning a final failure. If the ERP already created the order, it returns the existing ERP number. That covers a repeat insert after a response was lost.

## Karavan configuration

- Both the main and enrichment routes use `routeConfigurationId: shop-order-errors`. Applying it to both lets exceptions inside `direct:enrich-order` reach the same failure handler.
- Use the literal ERP URLs in the route files. Karavan 4.22.2 can rewrite placeholder-plus-path URLs when saving from the designer.
- Set `camel.main.logLanguage=simple` in the project’s `application.properties` so log expressions such as `${body}` work.
- Create the three durable queues and load the ERP book fixture before starting the project. The [setup guide](../../README.md#run-the-final-version) lists the queue names, credentials, and seed command.

## Route verification

Fabjan verified these cases on 11–12 December 2026 using Karavan 4.22.2 dev mode, RabbitMQ, and the course Mini-ERP. The tests published directly to `shop-orders` to exercise the routes independently. The final project also supports checkout and response handling through Bookshop.

| Test | Observed result |
| --- | --- |
| Known customer and available ISBN | One ERP order created and a `CONFIRMED` reply. |
| Unknown customer | `FAILED` with the unknown-customer message. |
| Malformed JSON | Original message routed to `shop-orders-dlq`. |
| ERP stopped | Three retries, then `FAILED` with the ERP availability error. |
| Same order UUID sent twice | One ERP order, with the same ERP number returned on the second attempt. |
| Unknown ISBN | `FAILED` with the unknown-product message. |
| Quantity above the available stock | `FAILED` with the stock error. |
| Quantity zero | `FAILED` with the validation error. |
| Missing correlation UUID | Original message routed to `shop-orders-dlq`. |

The route tests exercised the stock and input checks during enrichment and the retry path through an unreachable ERP. The dedicated HTTP 409, 422, and 502–504 handlers are configured for ERP and gateway responses. [Enterprise integration patterns used by Bookshop](../../README.md#lab-6-message-flow-and-enterprise-integration-patterns)
