# Custom order and customer controls

## Orders

Open Operations → Orders to search by ID, buyer, product or payment reference,
filter by status, and inspect immutable reward terms and linked reward records.
Pickup codes/hashes and customer bank details are never displayed here.

Read permission: `store.view_order`. Actions additionally require `store.change_order`.
All actions are CSRF-protected POSTs with a required reason and expected current status.

- Cancel: only pending orders whose payment initialization has **never started**.
  Releases reserved inventory once. Initialized or uncertain payments must be reconciled
  with the provider using the existing finance procedure, not cancelled by this screen.
- Record refund: does **not** send a refund to Paystack. Check eligibility and reconcile
  reward/payout state BEFORE completing the actual refund externally. After provider
  confirmation, record its reference and confirmation here. Held/available rewards are
  reversed using the existing transactional service; reserved/paid-out rewards block
  recording. Returned units are not automatically restocked.

There is no manual "mark paid" or "mark collected" bypass. A provider-confirmed charge
and normal pickup-code confirmation are still required. Invalid/stale actions are
rejected; failed operations roll back their database writes. Provider references are
operator-entered evidence, not automatically authenticated refund confirmations.

## Customers

Open Operations → Customers for nonstaff customer/vendor account records and purchase
history. Read permission: `accounts.view_user`; access changes additionally require
`accounts.change_user`. Account access changes require a reason and expected current
active state. Staff, superusers and the operator's own account cannot be disabled here.
No account deletion, privilege editing, wallet modification or password access exists.

Deactivation prevents authentication (including existing sessions on subsequent requests
under Django's standard authentication backend). Inactive vendor accounts are excluded
from new pickup assignment and cannot confirm pickup. This is not a payout freeze:
payouts, orders, inventory and reward records are retained. Review outstanding orders
and coordinate with the vendor/customer before disabling an account. Reactivation does
not override a vendor's separate approval/suspension status.

## Deployment and tests

No new dependencies, schema migrations or environment settings. Existing vendor,
inventory, product and storage functionality is preserved. Legacy read-only order and
customer links redirect to the new pages. Finance remains the next custom-action phase.

91 isolated PostgreSQL tests passed, including cancellation replay, initialized-payment
blocking, refund evidence, reserved-reward blocking, account protection, access permissions,
CSRF, read-only roles and inactive-vendor assignment. Provider refunds are not sent in tests
or by this implementation. Complete hosted acceptance checks before live use.
