# Sabi Zobo

A Django ecommerce store with local vendor pickup and buyer, vendor and referral rewards.

## What is implemented

- Public responsive catalogue; customer signup/login/password recovery, referral links, orders and wallet/payout history.
- Automatic assignment to the **nearest approved, stocked vendor**, using great-circle distance from browser/manual coordinates (not road distance). Buyer reviews the location before paying.
- Admin-approved vendor applications, physical-stock allocation, separate partner dashboard and pickup confirmation.
- One unit per order. Stock is reserved at order creation; pickup requires a buyer-generated, hashed one-time code. Vendors cannot see the code.
- Paystack online checkout, amount/currency/reference validation, signed webhook and scheduled reconciliation.
- Immutable order reward snapshots; transactional collection, releases, refunds and payout reservations; database financial constraints and PostgreSQL concurrency tests.
- Django admin for products/users/vendors/stock/orders/payouts/audit history; staff-only `/operations/` analytics.
- Five-day reward hold, ₦1,000 payout minimum, 10% payout fee, manually approved bank transfers.

### Reward policy

For price ₦500 and production cost ₦200, the ₦300 margin is allocated:

| Recipient     | Amount |
| ------------- | -----: |
| Company       |   ₦100 |
| Pickup vendor |   ₦100 |
| Buyer         |    ₦70 |
| Referrer      |    ₦30 |

One third of margin goes to the vendor; one third is the customer pool (70:30 buyer/referrer); the company keeps the remainder. Unused referral share returns to the company. Compute the pool/vendor amounts to two decimal places, then allocate the remainder to the company so totals always balance. Terms are snapshotted on each new order. Existing percentage columns are retained for historical audit, not used for new orders. Paystack fees and operating costs are **not** subtracted by this calculation; analytics label the company amount as margin before those costs.

## Local setup

Python **3.11 or 3.12**; production uses Django 5.2 LTS and PostgreSQL. Dependencies are pinned to tested versions.

```sh
python -m venv .venv
# Windows: .venv\Scripts\activate
. .venv/bin/activate
pip install -r requirements-dev.txt
cp .env.example .env
python manage.py migrate
python manage.py createsuperuser
python manage.py runserver
```

SQLite is allowed for local development only. For real locking tests use PostgreSQL. Never point tests at a production database.

1. At `/admin/`, create active products with price, cost and description.
2. Sign up a separate partner account and apply at `/partners/apply/`, with physical address and coordinates.
3. In admin, approve the vendor and add an Inventory row for each product physically supplied. Quantity means **unreserved units**, not total bottles on the premises. Adjust only after a physical stock count/delivery. Adjustments are audited; do not edit via SQL.
4. As a customer, order, review the assigned location and pay with **Paystack test keys**. Use the matching test-mode webhook URL.
5. Customer generates a pickup code; the assigned vendor enters the order ID and code after handing over the product.
6. Run the jobs below, review batches and use admin payout actions. Configure real support and SMTP details before launch.

There are no seeded passwords, bypass-payment endpoints or fake production-payment modes. Payment failures preserve the order for reconciliation.

## Tests and quality

```sh
python manage.py test --settings=config.test_settings
# Isolated, bundled PostgreSQL; includes all concurrency tests:
python scripts/test_postgres.py
# Or configure your own PostgreSQL via DB_* and run the first command.
ruff check accounts config store scripts
ruff format --check accounts config store scripts
python manage.py makemigrations --check --dry-run
```

The SQLite run skips PostgreSQL-only concurrency tests. Paystack calls are mocked: tests do **not** establish live payment-provider compatibility. Automatic GitHub CI is currently inactive: its PostgreSQL 16 workflow is preserved in `docs/ci/github-actions.yml.example`. To enable it later, copy that template to `.github/workflows/ci.yml` and commit using a GitHub connection with workflow write permission. Until then, run the checks above manually. `scripts/test_postgres.py` requires optional `pgserver` from development dependencies.

## Scheduled operations

Configure jobs using the same image and production environment as the web app:

| Cadence                         | Command                                                                            | Purpose                                                                                             |
| ------------------------------- | ---------------------------------------------------------------------------------- | --------------------------------------------------------------------------------------------------- |
| Every 5 minutes                 | `python manage.py reconcile_payments`                                              | Recover missed charge callbacks; verify approved payouts. Never resends transfers.                  |
| Every 10 minutes                | `python manage.py expire_reservations`                                             | Expire 30-minute reservations only if payment was **never started**; prune old rate-limit counters. |
| Hourly                          | `python manage.py release_pending`                                                 | Release rewards after five days; safe to rerun.                                                     |
| Monthly / operator-approved run | `python manage.py create_payouts --dry-run` then `python manage.py create_payouts` | Reserve eligible balances for admin review.                                                         |

`--days 0` and `create_payouts --minimum 1` are local testing tools only. Never shorten production holds unintentionally. `run_release_pending.bat` remains a legacy Windows convenience, not a production scheduler.

## Financial safety and boundaries

- Only paid orders can be collected through the service; raw model saves do not move money. Financial models are read-only in admin. Do not use shell/SQL/bulk status updates as business workflows.
- Customer cancellation releases stock only before any payment initialization attempt. Initialized orders stay reserved until provider reconciliation. This is intentionally conservative: a timeout can mean Paystack accepted payment. Operators must monitor abandoned/uncertain orders; there is no automatic release of ambiguous payments.
- Refund action means **record an externally confirmed refund**, not send a Paystack refund. Reverse held/available earnings atomically. Reserved/already-paid earnings block recording and need manual recovery/reconciliation first. Returned bottles are not automatically restocked; an operator inspects them.
- Payout recipients/bank details are snapshotted when balances are reserved. A later profile change does not redirect existing batches.
- Transfer outcomes that are uncertain remain reserved. Never reject/re-send an approved transfer based on an HTTP error. See [operations runbook](docs/OPERATIONS.md).
- Locations use straight-line matching, with no delivery-radius limit or maps API. The buyer must review the location. Route distance, opening hours, multi-item carts, home delivery, warehouse/procurement accounting and automated provider refunds are not included in this release.
- The DB-backed rate limiter protects login accounts, password-reset emails and authenticated write operations. Add ingress IP/bot limits before launch; proxies can share REMOTE_ADDR. Counters are hashed and pruned by the expiration job.

## Before production

Read [Northflank deployment](docs/NORTHFLANK.md), [operations](docs/OPERATIONS.md) and [legacy database migration](docs/MIGRATION.md). This is a tested pickup-store release, not a claim of completed legal review, payment-provider certification or live launch. Configure support, approve actual vendors, count stock, verify SMTP, run end-to-end Paystack test payments/transfers and review policies with the business before accepting money.

### Product prices, reward preview and images

Authorised admins can add products at `/admin/store/product/add/`. Enter **cost price** and **selling / listing price**; the read-only reward breakdown updates as you type. The server remains authoritative and fixes rewards on each order; no manual reward entry is required. Images are optional JPEG/PNG/WebP files up to 5 MB. Old products without images keep the placeholder.

After updating an existing local installation, install `requirements.txt` again (Pillow is required) and apply the new image-field migration to your **local preview database**. Back up and review the migration checklist before touching an existing remote database. See `docs/NORTHFLANK.md` for persistent production media storage requirements.

## Custom management workspace — UI update

Admins should sign in at `/accounts/login/` and open `/operations/`, not `/admin/`.
Staff logins open the branded operations overview; vendors open their partner dashboard;
customers open their personal dashboard. Additional permissions are still required for
individual management sections, even for staff users.

This update delivers the first agreed phase: custom operations navigation, overview,
product search/listing, product creation/editing with image validation and live reward
preview, and permission-protected read-only lists for orders, vendors, inventory,
customers, payouts, rewards and audit events. Those other lists do **not yet replace**
the corresponding management actions in Django admin. Approval, stock adjustment,
refund, user-account control and payout action forms remain the next phase. Django
admin remains a restricted maintenance fallback at `/admin/`.

The original supplied logo is included unchanged (including its visible checkerboard
background). A clean transparent logo file can replace it later. The storefront hero
uses an AI-generated photographic-style zobo bottle, not actual product photography;
it is labelled as such. Use a photo of the real product before public commercial launch.

No database schema changes are needed for this UI update. Existing requirements and
migration setup still apply when installing over an older source version. Never overwrite
your `.env`, database or media directory while updating source files.

### Hosted product-image storage

See [Supabase image storage setup](docs/IMAGE_STORAGE.md). Set
`MEDIA_STORAGE_BACKEND=supabase` and the S3 connection variables from that guide.
Production local-file image uploads are blocked to avoid losing images on Render
redeployments; local development still supports filesystem media. Existing images
need manual re-upload. Database credentials and database tables are unchanged.

### Vendor and stock management update

Vendor approval/suspension and stock receipt/adjustment forms are now available in
the custom operations workspace. See [vendor and inventory guide](docs/VENDOR_INVENTORY.md)
for permissions, audit behaviour and handling of existing paid pickups. Earlier
read-only vendor/inventory links redirect to the new screens. No schema migration
or hosting configuration change is required for this update.

### Custom order and customer controls

Operations now includes searchable order details, safe never-initialized order
cancellation, externally completed refund recording, customer purchase history and
account activation/deactivation. Staff accounts cannot be disabled through customer
controls. See [order/customer guide](docs/ORDER_CUSTOMER_CONTROLS.md) for permissions,
refund prerequisites and the effects of deactivating a vendor. No migration required.
Custom finance actions and payout diagnostics are still pending.

### Custom finance review and freestanding hero

Operations → Payouts now provides audited approval/submission, safe pending rejection,
and status-only checking of submitted transfers. See [finance controls](docs/FINANCE_CONTROLS.md)
for permission and reconciliation requirements. **Approval immediately submits a transfer.**
Keep Paystack in test mode until integration readiness is verified. Payout diagnostics
show provider references and masked account details without exposing keys.

The navbar uses a newly named transparent logo asset; the hero now uses a freestanding
AI-generated bottle PNG with reduced-motion-aware floating animation. No schema or
hosting-variable changes are needed for this update.

### Hosted acceptance and safe readiness report

Run `python manage.py check_readiness --check-db` in the deployed runtime for a
secret-free, read-only configuration/DB report. This does not prove webhook, email
or scheduler delivery. See [hosted acceptance checklist](docs/HOSTED_ACCEPTANCE.md)
for test-mode Paystack verification, explicit test email, proposed UTC scheduler
commands and uncertain-payout handling. `release_pending` and `expire_reservations`
now support `--dry-run`; no jobs are installed/enabled automatically. SMTP supports
optional `EMAIL_USE_SSL=False` and `EMAIL_TIMEOUT=15`; existing STARTTLS defaults remain.
