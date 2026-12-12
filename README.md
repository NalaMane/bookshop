# Bookshop — Systems Integration

Bookshop is a Django web shop built for the **Systems Integration** course at **FH Aachen University of Applied Sciences**, taught by **Prof. Dr. Christian Drumm**. The project integrates the course Mini-ERP (SAP CAP) with a Bootstrap storefront. The final lab uses Apache Camel Karavan and RabbitMQ to send purchase orders asynchronously and return the ERP result. [Course materials](https://codeberg.org/ceedee666/systems-integration) · [Instructor](https://www.fh-aachen.de/en/people/drumm)

## How the project evolved

| Lab | What the project demonstrates |
| --- | --- |
| 1 — Web shop | Book catalog and staff product management, registration and profiles, session-based cart, checkout, purchase history, and Django admin. |
| 2 — File transfer | Staff upload Mini-ERP product exports or import them from a file inbox. Bookshop validates rows, matches products by ERP ID, and records the result. |
| 3 — RPC | Mini-ERP supplies stock, catalog, and fulfillment data. The shop introduced direct ERP order creation, customer matching, and live order status. |
| 4–5 — Camel and Karavan | Separate course exercises introduce Karavan routes, RabbitMQ send/receive, and ERP calls. Lab 6 uses a dedicated Karavan project, so you can run it without recreating those earlier exercises. |
| 6 — Messaging | Checkout saves an order and publishes it to RabbitMQ. Karavan enriches the message, creates the ERP order over OData, and returns a correlated confirmation or failure. |

[Lab 1](https://codeberg.org/ceedee666/systems-integration/src/branch/main/lab/simple-web-shop.md) · [Lab 2](https://codeberg.org/ceedee666/systems-integration/src/branch/main/lab/file-transfer.md) · [Lab 3](https://codeberg.org/ceedee666/systems-integration/src/branch/main/lab/rpc.md) · [Lab 4](https://codeberg.org/ceedee666/systems-integration/src/branch/main/lab/apache-karavan.md) · [Lab 5](https://codeberg.org/ceedee666/systems-integration/src/branch/main/lab/connect-to-karavan.md) · [Lab 6](https://codeberg.org/ceedee666/systems-integration/src/branch/main/lab/messaging-karavan.md)

## Team and contributions

Contributions are summarized from the Bookshop commit history and the team’s documented roles. The linked commits are examples from each contributor’s work.

| Contributor | Contributions |
| --- | --- |
| **Nala Mane** | Set up the Django project, demo data and covers, shared PostgreSQL, and the Lab 2 import foundation. Built the Mini-ERP RPC client and the Lab 6 RabbitMQ publisher and manual send command. [Project setup](https://github.com/NalaMane/bookshop/commit/7b80551) · [ERP client](https://github.com/NalaMane/bookshop/commit/704ca90) · [Publisher](https://github.com/NalaMane/bookshop/commit/f58cb78) |
| **Svenja Herrmann** | Worked on the product catalog, search and product validation, built the file importer and its command, and added live ERP stock to product pages. Built the main Karavan route for order translation, OData order creation, and replies. [Importer](https://github.com/NalaMane/bookshop/commit/66978a0) · [Live stock](https://github.com/NalaMane/bookshop/commit/219cc29) · [Main route](https://github.com/NalaMane/bookshop/commit/6d6f837) |
| **Amarilda Nikoci (Ami)** | Built account and profile validation and the customer admin overview. Implemented ERP file validation, import logging, sample files, initial customer matching, ERP book seed data, and catalog sync. Built the Lab 6 response listener and order result handling. [File validation](https://github.com/NalaMane/bookshop/commit/7646c90) · [Catalog sync](https://github.com/NalaMane/bookshop/commit/0ca6644) · [Reply listener](https://github.com/NalaMane/bookshop/commit/2af8160) |
| **Aghasalim Agharahimov (Agasi)** | Built cart and checkout interactions, live cart stock, direct ERP checkout for Lab 3, live order status and ERP fulfillment actions in admin. Added customer provisioning and structured address fields, wired checkout to RabbitMQ, and displayed the ERP confirmation and order number in Bookshop. [Cart controls](https://github.com/NalaMane/bookshop/commit/ac084c3) · [Admin and customers](https://github.com/NalaMane/bookshop/commit/5851f25) · [Messaging checkout](https://github.com/NalaMane/bookshop/commit/955a100) · [Order confirmation](https://github.com/NalaMane/bookshop/commit/ac4cb04) |
| **Gaurpriya Singh Roy (GP)** | Built the shared layout and theme, added the staff import page and its result display, and wrote page, file-import, and mocked ERP integration tests. [Theme](https://github.com/NalaMane/bookshop/commit/b213f97) · [Import page](https://github.com/NalaMane/bookshop/commit/683e371) · [ERP integration tests](https://github.com/NalaMane/bookshop/commit/007a248) |
| **Fabjan Elezi** | Built the Karavan content enricher for customer, product, price, and stock lookup. Implemented validation, retries, failure replies, duplicate-order recovery, and dead-letter routing. Documented and tested the route cases. [Enrichment and error handling](https://github.com/NalaMane/bookshop/commit/7c8740f) |

## Run the final version

Run all services on the same machine for the demo. You need Git, Python 3.10 or later, Node.js 22 or later for the current CAP setup, and Docker Desktop with Compose. The commands below use a Bash-compatible shell. On Windows PowerShell, activate Python with `.venv\Scripts\Activate.ps1`.

### 1. Set up Bookshop

From an empty working directory:

```bash
git clone https://github.com/NalaMane/bookshop.git
git clone https://codeberg.org/ceedee666/systems-integration.git
git -C systems-integration switch --detach 6d20453bc21f802ded7b06ba03368b103599f2e8
cd bookshop
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
python manage.py migrate
python manage.py seed_demo
```

For a clean local demo, leave `DATABASE_URL` unset and omit it from `.env`. Django uses `db.sqlite3` by default. Bookshop already defaults to the local Mini-ERP on port `4004` and RabbitMQ on port `5672`. See [`.env.example`](.env.example) if your services use different settings.

The seed command provides `anna` (customer) and `staff` (Django admin), both with password `demo12345`. Anna already has a demo shipping address. If you also use `staff` to buy a book, complete **My profile** first. Seeded sample orders are shop-only examples. Place a new order to exercise the Lab 6 integration.

<details>
<summary>Optional shared PostgreSQL for team development</summary>

Add the team’s private `DATABASE_URL` to `bookshop/.env` and keep that file out of Git. Coordinate migrations and demo seeding with the team before running them on the shared database. If you keep the same shared database with separate local Mini-ERP instances, an order’s live fulfillment status is available from the ERP instance holding that order. The demo works with a local SQLite database. The test runner uses a temporary SQLite database.

</details>

### 2. Start Mini-ERP

From `bookshop/`, apply the included cancellation fix to the pinned course revision, copy the book fixtures, and start Mini-ERP. The patch lets the ERP web app and Django admin cancel orders in the **New** state. [ERP cancellation patch](erp_setup/cancel-new-orders.patch)

```bash
git -C ../systems-integration apply ../bookshop/erp_setup/cancel-new-orders.patch
mkdir -p ../systems-integration/src/simple-erp/db/data
cp erp_seed/de.fhaachen.simpleerp-Products.csv ../systems-integration/src/simple-erp/db/data/
cd ../systems-integration/src/simple-erp
npm install
npx cds watch
```

Leave this terminal running. Open [Mini-ERP](http://localhost:4004/) and use `alice` / `alice` for the course ERP web apps. API calls in this demo use the course account `service-user` / `service-user`. The usual `cds watch` setup uses an in-memory database, so restarting it reloads the seed data and clears orders and customers created during the demo. [Mini-ERP lab](https://codeberg.org/ceedee666/systems-integration/src/branch/main/lab/mini-erp.md)

### 3. Start Karavan and RabbitMQ

Use the Karavan 4.22.2 Compose file from the pinned course checkout. If your Lab 4 stack already uses this version and has RabbitMQ running, use that stack and continue with the queue setup.

In a new terminal, from `bookshop/`:

```bash
mkdir -p ../karavan-local
cp ../systems-integration/src/apache-karavan/docker-compose.yaml ../karavan-local/
cd ../karavan-local
```

Initialize a Git repository with a `main` branch for Karavan project storage. In `karavan-local/.env`, set the repository URL, username, and a token that can access the repository. Keep the token local. The ERP and RabbitMQ values below match the demo.

```dotenv
KARAVAN_GIT_REPOSITORY=https://github.com/YOUR-USER/YOUR-KARAVAN-REPO.git
KARAVAN_GIT_USERNAME=YOUR-USER
KARAVAN_GIT_PASSWORD=YOUR-TOKEN
ERP_USER=service-user
ERP_PASSWORD=service-user
MQ_USER=admin
MQ_PASSWORD=admin
```

```bash
docker compose up -d
```

1. In [RabbitMQ management](http://localhost:15672/), sign in with `admin` / `admin` for the demo above. Under **Queues and Streams**, create three **durable** queues in vhost `/`: `shop-orders`, `shop-order-responses`, and `shop-orders-dlq`.
2. In [Karavan](http://localhost:8080/), sign in with the Lab 4 default `admin` / `K@r@v@n422`. Create one project with ID `shop-order-integration`. In **Source → Files → Upload**, import the three route files from [`karavan/shop-order-integration/`](karavan/shop-order-integration/) and the two RabbitMQ Kamelets for Camel 4.22.x. The included enrichment route handles `direct:enrich-order`. [Source Kamelet](https://raw.githubusercontent.com/apache/camel-kamelets/4.22.x/kamelets/spring-rabbitmq-source.kamelet.yaml) · [Sink Kamelet](https://raw.githubusercontent.com/apache/camel-kamelets/4.22.x/kamelets/spring-rabbitmq-sink.kamelet.yaml)
3. In the **project’s** `docker-compose.yaml`, add these entries under its existing `services.shop-order-integration` service:

   ```yaml
       environment:
         - ERP_USER=${ERP_USER}
         - ERP_PASSWORD=${ERP_PASSWORD}
         - MQ_USER=${MQ_USER}
         - MQ_PASSWORD=${MQ_PASSWORD}
   ```

4. In the project's `application.properties`, set `camel.main.logLanguage=simple`. Open **Containers → Run** and check that `shop-orders` has a consumer in RabbitMQ. The committed routes use `host.docker.internal:4004` to reach Mini-ERP on the host. This setup was tested with Docker Desktop. If your Docker host uses a different address, configure the route container to reach the ERP host.

### 4. Start Bookshop and the response listener

Use two terminals in `bookshop/`. Activate the same virtual environment in both and use the same database configuration.

```bash
# Terminal 1
source .venv/bin/activate
python manage.py runserver 8000
```

```bash
# Terminal 2
source .venv/bin/activate
python manage.py listen_order_responses
```

Open [Bookshop](http://127.0.0.1:8000/) or [Django admin](http://127.0.0.1:8000/admin/). Keep the listener running. A response remains in RabbitMQ until the listener processes it. The listener and the web server must point to the same Bookshop database.

### 5. Verify the integration

1. Sign in to Bookshop as `anna`. Open **Customers** in Mini-ERP and find `anna@bookshop.test`. Signing in creates or reuses the ERP customer by email. Checkout also checks the customer record, including after an ERP restart. Django keeps the account credentials.
2. Add an in-stock book, such as **A Walk to Remember**, and place a new order. Bookshop saves it before publishing. Open the order page to see **Waiting for ERP confirmation** until the reply arrives. The page then displays the **ERP order number**, and the listener terminal logs the matching Bookshop order.
3. In Mini-ERP, find the order by its ERP number. Verify the customer, quantity, and total. **New** in the ERP displays as **Pending** in Bookshop. Use **Pick Order → Ship Order → Complete Order** and refresh the Bookshop order page after each action. You can also use those actions on the linked order’s detail page in Django admin. Use a separate **New** order to verify **Cancel Order**. The order page and purchase history show **Canceled** after refreshing.
4. To check a failure from the shop, put an available book in the basket and then lower its ERP stock below the selected quantity before checkout. Karavan should return a stock rejection and Bookshop should show **Failed** with the reason. Use demo stock for this test.
5. To inspect messages manually, stop the response listener temporarily and submit a fresh test request. In RabbitMQ, open `shop-order-responses` and use **Get messages** with requeue enabled to inspect the reply. Restart the listener afterward. With the listener running, an empty reply queue is normal because processed messages are acknowledged and removed.

For a route-only test, generate a fresh UUID with `uuidgen`, use it in this payload, and publish the JSON to `shop-orders`. A known email and available ISBN produce a `CONFIRMED` reply. A valid email with no ERP customer record produces `FAILED`. Malformed JSON or a missing UUID goes to `shop-orders-dlq`. A request published by hand creates no Bookshop order record, so use the RabbitMQ UI to inspect the response.

```json
{
  "correlationId": "f59c3e70-7c88-4f4e-9ea1-a7fd2c9055c1",
  "customerEmail": "drumm@fh-aachen.de",
  "items": [{"isbn": "9780590353427", "quantity": 1}]
}
```

The publisher can also send an existing **test order** that has items and has not already been submitted to the ERP. Run `python manage.py send_order_message <bookshop-order-id>` from `bookshop/`. Use the integer ID shown in Django admin.

## Lab 6 message flow and enterprise integration patterns

```mermaid
flowchart LR
    W[Bookshop checkout] -->|Order and UUID| Q[shop-orders]
    Q --> C[Karavan]
    C -->|Enrich and create order over OData| E[Mini-ERP]
    E -->|ERP order number or error| C
    C -->|Correlated reply| R[shop-order-responses]
    C -->|Malformed request| D[shop-orders-dlq]
    R --> L[Bookshop response listener]
    L -->|Save ERP order number or failure| B[(Bookshop database)]
```

| Pattern | Where it is used |
| --- | --- |
| **Point-to-Point Channel** | The request and response queues deliver each message to one consumer for processing. |
| **Document Message** | The request carries the order UUID, customer email, and item ISBNs and quantities. |
| **Content Enricher** | Karavan looks up the ERP customer, product IDs, prices, and stock. Bookshop provisions the customer separately using the existing ERP client. |
| **Message Translator** | The main Camel route maps the enriched request to the SAP CAP OData order and line-item payload. |
| **Request–Reply and Correlation Identifier** | Karavan echoes the order UUID in a separate reply queue. The Bookshop listener uses it to update the original order. |
| **Event-Driven Consumer** | RabbitMQ delivers messages to the running Karavan route and to the Bookshop response listener as they arrive. |
| **Idempotent Receiver** | Retries use the same UUID as the ERP order key. If a repeat insert fails, Karavan checks for the existing order and can return its order number. Bookshop acknowledges duplicate terminal replies without applying them again. |
| **Retry and Invalid Message Channel** | Karavan retries temporary ERP failures. Processing failures with a usable UUID return `FAILED` and a reason. Unreadable requests or requests without a usable UUID go to `shop-orders-dlq`. |

Bookshop saves the order before publishing, so a fast reply can find it. The publisher uses persistent messages and broker confirmations. If publication can’t be confirmed, the basket stays available and retrying the same basket reuses the saved order and UUID. The listener acknowledges a reply after applying it. A process interruption between saving and publishing leaves the saved order available for retry.

An ERP confirmation acknowledges **order creation**. Mini-ERP owns **fulfillment** and Bookshop reads that status separately. The reply may say `CONFIRMED` while the ERP order is still **New**.

[Course EIP reference](https://codeberg.org/ceedee666/systems-integration/src/branch/main/lectures/enterprise-integration-patterns-details.md) · [Karavan message contract and routes](karavan/shop-order-integration/README.md) · [Fabjan’s error-handling notes and test cases](karavan/shop-order-integration/README-enrichment-errors.md)

## Product file import and RPC

- As staff, open **Import ERP file** in Bookshop and upload an XLSX export or supported CSV. To demonstrate the file inbox, copy a sample file from [`erp_exchange/samples/`](erp_exchange/samples/README.md) into `erp_exchange/inbox/` and run `python manage.py import_products`.
- Bookshop matches items by ERP product ID (`erp_id`), which is the ISBN for the demo catalog. Valid rows are imported in one transaction. File-level errors reject the file, and invalid or duplicate rows are reported and skipped. Results appear in **Admin → Import logs**, and files move to `processed/` or `failed/`.
- Imports preserve shop-only fields such as the author and an existing cover. An ISBN can provide a cover through Open Library when a cover is missing. The file import is a snapshot. In the final lab, stock shown on the storefront comes from the live ERP stock lookup and its short cache. `python manage.py sync_products` refreshes the catalog on demand.

## Repository layout and development

| Path | Contents |
| --- | --- |
| `bookshop/` | Django settings, root URLs, and the Mini-ERP client. |
| `accounts/` | Registration, profiles, ERP customer synchronization, and purchase history. |
| `products/` | Catalog, live stock, and demo data commands. |
| `orders/` | Cart, checkout, order snapshots, RabbitMQ publishing and response handling, and admin fulfillment. |
| `erp_import/`, `erp_exchange/` | File import, validation, exchange folders, and sample exports. |
| `erp_seed/`, `erp_setup/` | Book fixtures and the cancellation patch for the pinned course Mini-ERP. |
| `karavan/shop-order-integration/` | Three Camel route files and their integration notes. |
| `templates/`, `static/` | Shared storefront layout, styles, and browser behavior. |

Django stores accounts, profiles, and shop orders. Each order line keeps the name, price, and quantity from checkout so that purchase history survives catalog edits. Mini-ERP owns stock and fulfillment. The browser cart is stored in the Django session.

From `bookshop/` with the virtual environment active:

```bash
python manage.py test
```

Tests use a temporary SQLite database and mock the integration endpoints where needed. When contributing, pull with `git pull --ff-only`, coordinate changes across team-owned files, commit any model migrations with the code, and run the test suite before pushing.
