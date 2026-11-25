# Operations and recovery

## Normal work

- Products: admin creates/edits descriptions, prices and production costs. New orders use the agreed fixed reward policy; existing order snapshots never change.
- Vendors: review identity, physical address, coordinates, phone, stock-handling arrangements and bank ownership **outside the app** before approving. Approval is a business check, not automated KYC.
- Stock: allocate only physically received stock. Inventory is unreserved stock. Paid/unpaid reservations are already subtracted. Use admin adjustments, which are audited and reject stale concurrent edits. Stock cannot be negative. Suspending a vendor stops new assignments and pickup confirmations; resolve/reinstate existing orders with the customer before collection. Existing paid orders are not automatically reassigned.
- Users: manage accounts and permissions in Django admin; deactivate instead of deleting financial accounts. Use least-privilege staff groups. Financial rows cannot be added/deleted/edited through their admin forms.
- Analytics: `/operations/` is staff-only and reports collected, non-refunded orders. Company margin is before operating/provider costs. This is not a general ledger or statutory accounting system.

## Payment reconciliation

Run `reconcile_payments` after provider/network problems. Callback and webhook replay are safe. An order never moves backwards from collected/refunded to paid.

Initialized but unpaid reservations do not expire automatically, because an uncertain HTTP outcome can hide a real charge. Review Paystack and customer reports. The admin cancel action only cancels provider-confirmed failed/abandoned payments; unknown references remain reserved for investigation. For truly never-submitted initialization failures, an engineer may recover after independently confirming no charge can settle, under an audited maintenance procedure. Do not blindly free stock based on age.

If a charge arrives for an already closed legacy/manually cancelled order, the webhook returns an error rather than invent stock. Reconcile the payment and refund externally or arrange supply. Monitor provider retries and errors.

## Refunds

1. Check customer request, order, pickup and payment details.
2. Reject unsent pending payout batches first if they contain affected earnings; then check reward availability.
3. If any rewards are processing or paid out, recover/reconcile those funds first. The app deliberately blocks refund recording in this case, rather than creating hidden negative balances. Escalate to finance; no automated clawback/debt tool exists.
4. Perform and confirm the actual provider refund using Paystack's supported tools.
5. Use the order action **Record externally confirmed refund**. It reverses pending/available rewards and records the actor.
6. Check ledger/wallet totals. Inspect returned stock before any manual restocking. Do not equate a database status with an actual bank/card refund.

## Payout recovery

`pending` → `preparing` (recipient setup) → `approved` (transfer submitted or outcome uncertain) → `paid` / `failed`.

- Pending: safe to reject; balance/ledger are restored exactly once.
- Preparing: do not click send again. A worker may be creating the recipient. If the worker crashed, independently establish that it is stopped and **no transfer was submitted**, then arrange an audited maintenance reset to pending. There is no unsafe automatic reset timer.
- Approved: use **Check status** or `reconcile_payments`. Stable references are `zobo-payout-<zero-padded ID>`. A timeout/not-found response does not prove funds are safe to return; they stay reserved. Check the provider dashboard/support before any manual recovery. Never create a second transfer outside the app to “retry”.
- OTP: finalize using Paystack's supported approval process. The app does not collect or store bank/provider OTPs.
- Confirmed failed/reversed before a paid settlement: funds are restored once. A later reversal of an already paid settlement requires finance reconciliation; automatic paid-settlement reversals are deliberately not implemented.
- A stale successful verification cannot overwrite a rejected/failed batch.

Take a backup, pause jobs/affected user writes, record evidence/provider IDs, reconcile ledger and wallet totals, and obtain finance approval before manual recovery. The audit table is operational history, not a tamper-proof external accounting archive. Export/retain evidence according to business and legal requirements.
