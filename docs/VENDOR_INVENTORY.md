# Custom vendor and inventory operations

## Routes

- `/operations/vendors/`: searchable, status-filtered vendor applications.
- `/operations/vendors/<id>/`: physical pickup details, account, status and stock.
  Approve/reactivate or suspend with a required reason.
- `/operations/inventory/`: searchable unreserved quantities by vendor/product.
- `/operations/inventory/allocate/`: record a physical delivery to an approved vendor.
  The units are added to an existing row or a row is created. Repeating the same
  submitted receipt token does not apply it twice. A newly opened form represents
  a new receipt: operators must not record the same physical delivery again.
- `/operations/inventory/<id>/adjust/`: signed unit changes with a required reason.
  The form checks the quantity originally shown; stale or repeated submissions
  are rejected. Reload and review stock instead of blindly submitting again.

## Permissions and safety

All routes require active staff and relevant model permissions. Read-only reviewers
need `view_vendor` or `view_inventory`. Status changes need both vendor view/change.
Adjustments require `change_inventory`; allocations require both `add_inventory`
and `change_inventory`. New inventory cannot be created with change permission alone.
Superusers already have these permissions. All writes are CSRF-protected POSTs.

Only approved vendors receive more stock. Deductions remain possible for suspended
locations to record damage/corrections. Stock cannot become negative. Product-row
and inventory-row locking serialize stock receipts with checkout reservations.
Audit events identify the operator, affected records, before/after values and reason
(within the existing 255-character audit detail limit).

Approval is a business verification action, not automated KYC. Confirm location,
contact, physical stock arrangements and applicable verification before approval.
Suspension blocks new assignment and pickup confirmation. Existing paid orders are
NOT automatically reassigned or refunded; coordinate with customers and the vendor.
Reactivation can resume collections after review. No reward/financial rules change.

Inventory is AVAILABLE, UNRESERVED stock. Checkout already subtracts reservations;
collection must not subtract stock again. Delivery receipts are not warehouse
procurement accounting. Do not allocate stock that has not physically arrived.

No database migrations or new Render environment variables are required. Existing
Django admin remains a maintenance fallback. Orders/customer controls and custom
finance actions remain separate future work.

## Validation

PostgreSQL tests cover vendor transitions, stale reviews, role permissions, CSRF,
stock receipts/adjustments, stale stock forms, negative stock prevention, suspended
vendor handling, concurrent receipts, duplicate receipt submissions, and simultaneous
checkout plus stock receipt. No hosted database is used by these tests.
