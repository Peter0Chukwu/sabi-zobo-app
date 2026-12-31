# Custom payout review

Operations → Payouts now supports search, status filtering and review details.
`store.view_payoutbatch` permits read-only access; actions additionally require active
staff with `store.change_payoutbatch`. POST and CSRF protection, explicit confirmation,
expected status and an audit reason are required.

- **Approve and submit** immediately invokes the existing Paystack transfer service.
  It is NOT merely a separate approval queue. Use test keys until readiness verification.
  Only pending payouts without a provider transfer code are eligible. The existing
  atomic claim prevents concurrent submissions from sending twice.
- **Reject** only pending, unsubmitted payouts. Existing service restores reserved
  rewards transactionally. It cannot undo an uncertain submitted transfer.
- **Check status** only approved/submitted payouts. It never sends money. The provider
  reference, amount and currency must match before success/failure handling. Unavailable
  or uncertain results retain the reservation. Do not manually resend.
- Preparing/stuck payouts and pending payouts with transfer codes require manual
  provider reconciliation. No force-reset, manual mark-paid or retry-uncertain action.

Details show gross/fee/net, immutable bank recipient name/code, last four account digits,
linked credits, stable provider reference, transfer code, and test/live/unconfigured mode.
Secrets and full account numbers are not rendered. Audit events record the operator's
request and service outcome. If the request terminates between them, inspect the payout
and provider reference; absence of an outcome event does not mean no transfer occurred.

No hosted transfer has been submitted or reconciled by this code-delivery task. The
previous uncertain payout must be inspected with Paystack before any recovery action.
No new migrations, dependencies or environment variables are required.

## Visual update

The hero now uses a newly generated illustrative bottle cutout PNG, not an actual
product photo. Its alpha channel removes the rectangular scene; CSS removes the frame
and adds a gentle floating motion, disabled for prefers-reduced-motion users. The logo
uses a fresh transparent PNG path and the stylesheet has a new version query so older
black-backed cached assets are not reused. The five-column product grid is preserved.
