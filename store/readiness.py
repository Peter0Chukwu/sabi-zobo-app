"""Secret-free configuration checks. These are not proof of external delivery."""

from email.utils import parseaddr
from urllib.parse import urlparse

from django.conf import settings


def readiness_checks():
    checks = []

    def add(name, ok, message):
        checks.append({"name": name, "status": "pass" if ok else "warning", "message": message})

    add("debug", not settings.DEBUG, "Hosted deployment must use DEBUG=False.")
    add(
        "database",
        settings.DATABASES["default"]["ENGINE"] == "django.db.backends.postgresql",
        "Hosted deployment requires PostgreSQL; this check does not connect.",
    )
    public = urlparse(settings.PUBLIC_BASE_URL)
    origin = f"{public.scheme}://{public.netloc}"
    public_ok = (
        public.scheme == "https"
        and public.hostname not in (None, "localhost", "127.0.0.1")
        and not public.username
        and not public.password
        and public.path in ("", "/")
        and not public.query
        and not public.fragment
    )
    add(
        "public_origin",
        public_ok,
        "Use the customer HTTPS origin without a path, query or credentials.",
    )
    add(
        "allowed_host",
        bool(public.hostname and public.hostname in settings.ALLOWED_HOSTS),
        "The public hostname must be explicitly allowed.",
    )
    add(
        "csrf_origin",
        origin in settings.CSRF_TRUSTED_ORIGINS,
        "The public HTTPS origin must be trusted for CSRF.",
    )
    secret = settings.PAYSTACK_SECRET_KEY
    public_key = settings.PAYSTACK_PUBLIC_KEY
    test_pair = secret.startswith("sk_test_") and public_key.startswith("pk_test_")
    live_pair = secret.startswith("sk_live_") and public_key.startswith("pk_live_")
    add(
        "paystack_test_pair",
        test_pair,
        "Matching test keys are required during acceptance testing. Live or missing/mismatched keys need review.",
    )
    add(
        "bank_verification",
        settings.VERIFY_BANK_ACCOUNTS,
        "Bank account verification must remain enabled.",
    )
    add(
        "media",
        settings.MEDIA_STORAGE_BACKEND == "supabase",
        "Use persistent Supabase media on the hosted service; this does not test bucket access.",
    )
    smtp = settings.EMAIL_BACKEND == "django.core.mail.backends.smtp.EmailBackend"
    add(
        "email_backend",
        smtp,
        "Console/file/locmem email does not deliver customer messages; verify any custom backend separately.",
    )
    add(
        "smtp_host",
        smtp and bool(settings.EMAIL_HOST) and settings.EMAIL_HOST != "localhost",
        "Configure the provider SMTP host. No connection is attempted.",
    )
    add(
        "smtp_credentials",
        bool(settings.EMAIL_HOST_USER and settings.EMAIL_HOST_PASSWORD),
        "Authenticated SMTP credentials must be configured for this deployment.",
    )
    add(
        "smtp_transport",
        bool(settings.EMAIL_USE_TLS) != bool(getattr(settings, "EMAIL_USE_SSL", False)),
        "Enable exactly one of STARTTLS or implicit SSL as required by your mail provider.",
    )
    sender = parseaddr(settings.DEFAULT_FROM_EMAIL)[1]
    add(
        "sender",
        "@" in sender and sender.rsplit("@", 1)[-1].lower() not in ("example.com", "localhost"),
        "Use a sender/domain verified with your email provider.",
    )
    add("support", "@" in settings.SUPPORT_EMAIL, "Configure a monitored customer support email.")
    checks.extend(
        [
            {
                "name": "webhook_delivery",
                "status": "manual",
                "message": "Confirm signed test events reach /payment/webhook/ and inspect Paystack delivery results.",
            },
            {
                "name": "scheduler_execution",
                "status": "manual",
                "message": "Confirm successful external scheduler runs. Configuration alone cannot prove jobs execute.",
            },
            {
                "name": "email_delivery",
                "status": "manual",
                "message": "Send an explicit test message and confirm inbox delivery; backend configuration is not delivery evidence.",
            },
            {
                "name": "uncertain_payout",
                "status": "manual",
                "message": "Reconcile existing uncertain transfers by stable reference. Never resend based on a timeout.",
            },
        ]
    )
    # Expose only the mode, never any portion of a credential.
    return {
        "paystack_mode": "test"
        if test_pair
        else ("live" if live_pair else "missing_or_mismatched"),
        "checks": checks,
    }
