# Hosted test-mode acceptance (Render)

This checklist is NOT evidence that the hosted integration has passed. No hosted
provider calls, emails or scheduler runs were executed while building this update.
Keep Paystack test keys and DEBUG=False. Do not paste credentials, full bank details,
pickup codes or provider payloads into chat, screenshots or issue trackers.

## 1. Deploy and inspect configuration safely

Apply the latest ZIP, review/stage only source changes, push your deployment branch,
and wait for Render's deployment to succeed. No new migrations are required here.
The optional EMAIL_USE_SSL (default False) and EMAIL_TIMEOUT (default 15 seconds)
settings are now supported. For normal port 587 STARTTLS leave EMAIL_USE_TLS=True,
EMAIL_USE_SSL=False. For provider-required port 465 use TLS=False, SSL=True, never both.

In the running Render service's authenticated Shell (if your plan exposes one):

```sh
python manage.py check_readiness --check-db
python manage.py check --deploy --fail-level WARNING
```

Use the same deployed image/runtime environment for a private one-off job if Shell
is unavailable. A local command only checks the LOCAL configuration; do not treat
it as a hosted result. Never add a public URL that runs management commands.

`check_readiness` does not send messages, call Paystack, run migrations or modify
business rows. Optional DB probing only reads. It reports safe labels and guidance,
not environment values. `--json` returns a structured report; `--strict` fails on
configuration warnings. Manual items stay unverified even when configuration passes.
Custom email backends or intentionally unauthenticated relays need separate review.
The test-pair check deliberately warns on live keys: do not switch to live to fix it.

Verify these settings privately in Render:

- PUBLIC_BASE_URL=https://sabizobos.onrender.com (or your current customer origin).
- Matching ALLOWED_HOSTS and CSRF_TRUSTED_ORIGINS.
- Matching Paystack TEST public/secret keys from the same merchant account.
- Persistent Supabase image storage; keep the working five S3 values unchanged.
- Authenticated SMTP and verified sender; real SUPPORT_EMAIL.

## 2. Health and email delivery

Visit `/health/` over HTTPS. Expect `{"status":"ok"}`; this checks the database,
NOT Paystack, storage or SMTP.

An operator may explicitly send a test email to an address they control:

```sh
python manage.py sendtestemail YOUR_OWN_EMAIL_ADDRESS
```

Replace the placeholder; do not use a customer list. This command intentionally
sends one message. Confirm receipt (including spam), sender and provider delivery
logs. A console backend can print a message without delivering it. Next test password
reset with a controlled test account and verify the HTTPS link. Never share reset URLs.
Hosted SMTP network restrictions may require a supported mail provider/port or a
separately integrated HTTPS email backend; do not disable TLS as a workaround.

## 3. Paystack webhook and purchase

In the correct Paystack TEST integration settings set:

`https://sabizobos.onrender.com/payment/webhook/`

Use your actual customer origin if different. Preserve the trailing slash. An HTTP
GET from a browser does not prove webhook delivery and need not return success.
Do not disable webhook signature verification or construct fake signed production
payloads. Use Paystack's supported test transaction/events.

1. Create a controlled test customer and a physically valid, approved test vendor
   with stock and test bank information appropriate to Paystack test mode.
2. Note available inventory; place a single test order using supported test payment
   details. Expect one reservation, verified paid status and no duplicate credits.
3. Check Paystack event delivery records for the real signed `charge.success` event
   and a successful HTTP response. Correlate its reference privately with the order.
4. To test webhook-only recovery, use a separate test checkout and close its browser
   window after completing payment but before following the merchant return link.
   If callback avoidance is not feasible, record that recovery remains unverified.
5. Use supported event redelivery if available. Confirm the same order is not credited
   twice; do not simulate this against real live charges.
6. Collect with the normal buyer pickup-code flow and approved active vendor. Check
   pending buyer/vendor/referrer earnings and immutable reward terms.

Provider logs plus order state are evidence; the configuration report alone is not.
Do not paste raw webhook bodies into support chat.

## 4. Scheduled jobs — preview first, then explicitly enable

Docker web workers do not run these jobs automatically. Configure an external scheduler
(e.g. a Render Cron Job with the same image, environment, database and required secrets).
Do not spawn a scheduler inside Gunicorn. Confirm plan availability and costs before
creating resources. The following are proposed UTC schedules, NOT installed by this update:

| UTC cron | Command | Effect |
| --- | --- | --- |
| `*/10 * * * *` | `python manage.py expire_reservations` | Cancels only old orders where payment never started; releases stock; cleans stale request limits. |
| `*/15 * * * *` | `python manage.py reconcile_payments` | Calls provider verification; can confirm orders/settlements; NEVER resends transfers. |
| `5 * * * *` | `python manage.py release_pending` | Makes eligible five-day-held rewards available. |
| `0 8 * * *` | `python manage.py create_payouts` | Reserves eligible balances into pending batches. Does NOT send transfers. |

Before enabling write jobs, review the database/ledger and run these safe previews:

```sh
python manage.py expire_reservations --dry-run
python manage.py release_pending --dry-run
python manage.py create_payouts --dry-run
```

Dry runs are snapshots, not promises of exact subsequent counts. The reward preview
counts candidate credits; the service rechecks eligibility at execution. There is no
read-only reconciliation preview: `reconcile_payments` can update payment state.
Never use `release_pending --days 0` on the shared hosted database to shorten the
five-day hold; accelerated tests belong in isolated test databases.

Enable schedules only after these effects are approved. Retain timestamped scheduler
success logs; alert on failed/missed jobs, not just website availability. Prevent
unnecessary job overlap. Inspect the first real run and corresponding records privately.

## 5. Earlier uncertain payout — do not retry

In Operations → Payouts, locate the existing uncertain payout by its ID/reference.
For historical payout 2 the stable reference is `zobo-payout-0000000002`; verify the
current record and merchant test environment before acting.

- Approved: **Check submitted transfer status** can verify it without sending again.
- Pending with an existing transfer code: do NOT send/reject; investigate provider state.
- Preparing: do NOT reset automatically; review worker/provider evidence manually.
- Not found/timeouts are NOT proof no transfer occurred. Keep funds reserved and
  reconcile with Paystack support/dashboard using the stable reference.
- Paid/failed/rejected: review historical evidence, do not generate a replacement blindly.

Reconciliation is not completed until the provider and local ledger agree. No status
has been changed for that earlier payout as part of this code update.

## Completion record

Record pass/fail and timestamp for: deployed version, config checks, health, inbox
receipt, password reset, real test webhook delivery, replay, pickup, five-day release,
scheduler runs, payout test settlement and earlier uncertain transfer reconciliation.
Keep detailed financial evidence in restricted business records. Only share safe status
summaries. Live activation needs an explicit separate decision after all checks pass.
