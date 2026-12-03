# Northflank deployment checklist

No deployment or cloud-resource creation is performed by this repository.

1. Provision PostgreSQL (persistent storage, backups, restore testing). Use TLS where supported; set `DB_SSLMODE=require` for remote TLS databases. For an internal non-TLS database, explicitly use `disable` only on a private network.
2. Build this repository using `Dockerfile`; web service port is `8000` (or injected `PORT`). It binds `0.0.0.0`, runs Gunicorn as a non-root user and serves collected static assets with WhiteNoise.
3. Configure runtime secret variables (never bake `.env` into images):
   - `DEBUG=False`, a random `SECRET_KEY` of at least 50 characters.
   - `DB_ENGINE=postgresql`, `DB_NAME`, `DB_USER`, `DB_PASSWORD`, `DB_HOST`, `DB_PORT`, `DB_SSLMODE`.
   - `ALLOWED_HOSTS=your-service-host,your-custom-domain,localhost` (no schemes).
   - `PUBLIC_BASE_URL=https://your-customer-domain` and `CSRF_TRUSTED_ORIGINS=https://your-customer-domain` (include any service domain you use).
   - `TRUST_PROXY_SSL=True` **only after confirming** Northflank strips user-supplied `X-Forwarded-Proto` and sets it from its TLS termination. Keep the container private behind the ingress.
   - Paystack test keys initially; `VERIFY_BANK_ACCOUNTS=True`.
   - `SUPPORT_EMAIL`, `EMAIL_BACKEND=django.core.mail.backends.smtp.EmailBackend`, SMTP host/port/TLS/user/password and verified `DEFAULT_FROM_EMAIL`.
4. Run a **single release job**: `python manage.py migrate --noinput`. Do not run migrations concurrently in every web worker. For an existing database, read MIGRATION.md first.
5. Run `python manage.py createsuperuser` using an authenticated one-off job/shell. Enable strong admin credentials and an ingress/admin access policy; Django admin MFA is not included.
6. HTTPS health check: `/health/` executes a database probe. If using an internal HTTP probe, configure `X-Forwarded-Proto: https` through the trusted proxy or use an HTTPS external readiness check; production redirects plain HTTP. Never disable TLS security just to satisfy a probe.
7. Configure Paystack webhook: `https://your-customer-domain/payment/webhook/` in the correct test/live mode. Signatures are verified using the secret key. Browser callback is generated from `PUBLIC_BASE_URL`.
8. Add scheduled jobs from README. Prevent unnecessary job overlap (financial operations are still locking/idempotent). Alert on failed jobs, HTTP 5xx, long-lived pending orders, `preparing`/`approved` payouts and database/storage issues.
9. Run `python manage.py check --deploy --fail-level WARNING` with production variables. Complete test-mode purchase, callback-free webhook recovery, collection, holds, transfers and refund reconciliation with **real** test provider responses.
10. Review public support/policy content, product descriptions/prices, physical vendor stock, backup recovery, privacy/retention requirements, ingress IP rate limits, logging/monitoring, access permissions and SMTP deliverability. Only then switch to live keys and repeat the provider's go-live checklist.

Do not log secrets, bank account numbers or pickup codes. Access logs contain callback references; restrict access and retention. Product images are CSS illustrations, not real product photography. Replace branding/content as needed before public launch.

## Uploaded product images

Product images are optional JPEG/PNG/WebP uploads (maximum 5 MB), separate from collected static assets. Local development serves `/media/` automatically when `DEBUG=True`.

Before production uploads, mount persistent storage at `MEDIA_ROOT` (for example `/app/media`) and arrange a media server/reverse-proxy route for `/media/`, or configure Django's default storage to use an object-storage backend. The media volume must be writable by container UID 10001. WhiteNoise does **not** serve uploaded media, and ephemeral container storage will lose uploads on redeployment. Do not enable DEBUG in production to serve images. This change does not automatically configure Supabase Storage or any remote bucket.
