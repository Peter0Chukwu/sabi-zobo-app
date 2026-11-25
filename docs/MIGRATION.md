# Existing-database upgrade

Fresh databases are supported by the normal migrations and tested on PostgreSQL and SQLite. Do **not** apply new financial constraints blindly to an existing production database.

1. Stop writes/jobs and take a restorable backup. Test this upgrade against a copy first.
2. Inspect and resolve duplicate case-insensitive nonblank emails; duplicate nonblank Paystack references; duplicate cashback/referral entries for an order/type; multiple pending/approved payouts per user; negative wallets; nonpositive ledger amounts; invalid product prices/costs; invalid payout gross/fee/net arithmetic. The new constraints intentionally fail rather than silently delete or rewrite financial history.
3. Reconcile wallet pending/available totals with ledger statuses. Paystack payment/transfer history is the external source of truth. There is no automatic balance repair.
4. Export old product percentages and order/ledger/payout reports. The legacy percentage columns remain in the database as noneditable audit data. New orders use the newly agreed policy.
5. Run migrations once. Existing orders have no assigned vendor and their new snapshot fields default to zero; **historical reward terms cannot be reconstructed reliably from today's product price**. Existing ledger entries remain intact. Historical analytics for those new fields are incomplete until independently verified backfill. Do not mark old orders collected to generate new rewards.
6. Existing payout batches have empty bank snapshots. Reject/recreate eligible unsent pending batches after verifying account ownership and ledger consistency. Approved/paid batches require reconciliation against their original provider recipients; do not fill them from an arbitrary current profile or resend them.
7. Manually arrange pickup/fulfilment of existing paid orders without vendor assignment. The new pickup workflow is for newly snapshotted orders with allocated stock. Record historical corrections through a reviewed, one-off migration, not ad hoc status edits.
8. Run the full test suite, verify counts/balances, create vendor locations/stock and only then resume writes/jobs.

Django is standardized on the tested **5.2 LTS** line instead of the original 6.1-labelled scaffold. Existing migrations use APIs compatible with this line. Never rewrite previously applied migrations; added migration files implement the new schema.
