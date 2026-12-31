import json
from datetime import timedelta
from io import StringIO
from unittest.mock import patch

from django.core.management import call_command
from django.core.management.base import CommandError
from django.db import DatabaseError
from django.test import SimpleTestCase, TestCase, override_settings
from django.utils import timezone

from store import tests as fixtures
from store.models import Order, WalletTransaction
from store.readiness import readiness_checks


@override_settings(
    DEBUG=False,
    PUBLIC_BASE_URL="https://shop.example.org",
    ALLOWED_HOSTS=["shop.example.org"],
    CSRF_TRUSTED_ORIGINS=["https://shop.example.org"],
    PAYSTACK_SECRET_KEY="sk_test_secret_sentinel",
    PAYSTACK_PUBLIC_KEY="pk_test_public_sentinel",
    VERIFY_BANK_ACCOUNTS=True,
    MEDIA_STORAGE_BACKEND="supabase",
    EMAIL_BACKEND="django.core.mail.backends.smtp.EmailBackend",
    EMAIL_HOST="smtp.example.org",
    EMAIL_HOST_USER="smtp_user_sentinel",
    EMAIL_HOST_PASSWORD="smtp_password_sentinel",
    EMAIL_USE_TLS=True,
    EMAIL_USE_SSL=False,
    DEFAULT_FROM_EMAIL="Sabi <hello@shop.example.org>",
    SUPPORT_EMAIL="support@shop.example.org",
)
class ReadinessTests(SimpleTestCase):
    def test_report_does_not_leak_secrets_or_claim_delivery(self):
        output = StringIO()
        with patch("requests.request") as request, patch("django.core.mail.send_mail") as mail:
            call_command("check_readiness", "--json", stdout=output)
        report = json.loads(output.getvalue())
        self.assertEqual(report["paystack_mode"], "test")
        self.assertFalse(report["externally_verified"])
        self.assertEqual(sum(row["status"] == "manual" for row in report["checks"]), 4)
        for secret in [
            "sk_test_secret_sentinel",
            "pk_test_public_sentinel",
            "smtp_user_sentinel",
            "smtp_password_sentinel",
        ]:
            self.assertNotIn(secret, output.getvalue())
        request.assert_not_called()
        mail.assert_not_called()

    @override_settings(PAYSTACK_PUBLIC_KEY="pk_live_sentinel")
    def test_mismatched_keys_warn(self):
        report = readiness_checks()
        self.assertEqual(report["paystack_mode"], "missing_or_mismatched")
        self.assertEqual(
            next(row for row in report["checks"] if row["name"] == "paystack_test_pair")["status"],
            "warning",
        )

    @override_settings(
        PAYSTACK_SECRET_KEY="sk_live_sentinel", PAYSTACK_PUBLIC_KEY="pk_live_sentinel"
    )
    def test_live_mode_does_not_pass_test_acceptance(self):
        output = StringIO()
        with self.assertRaises(CommandError):
            call_command("check_readiness", "--strict", stdout=output)
        self.assertIn("Paystack mode: live", output.getvalue())

    @override_settings(
        EMAIL_USE_TLS=True, EMAIL_USE_SSL=True, DEFAULT_FROM_EMAIL="noreply@example.com"
    )
    def test_mail_misconfiguration_warns(self):
        checks = {row["name"]: row["status"] for row in readiness_checks()["checks"]}
        self.assertEqual(checks["smtp_transport"], "warning")
        self.assertEqual(checks["sender"], "warning")

    @override_settings(PUBLIC_BASE_URL="https://shop.example.org/path")
    def test_public_url_must_be_origin(self):
        self.assertEqual(
            next(row for row in readiness_checks()["checks"] if row["name"] == "public_origin")[
                "status"
            ],
            "warning",
        )


class ReadinessDatabaseTests(TestCase):
    setUp = fixtures.StoreTests.setUp
    order = fixtures.StoreTests.order
    paid = fixtures.StoreTests.paid
    delivered = fixtures.StoreTests.delivered
    payment_data = fixtures.StoreTests.payment_data

    def test_optional_db_probe(self):
        output = StringIO()
        call_command("check_readiness", "--check-db", "--json", stdout=output)
        rows = json.loads(output.getvalue())["checks"]
        self.assertEqual(next(row for row in rows if row["name"] == "db_probe")["status"], "pass")

    @patch(
        "store.management.commands.check_readiness.connection.cursor",
        side_effect=DatabaseError("password=DO_NOT_EXPOSE"),
    )
    def test_failed_db_probe_is_sanitized(self, cursor):
        output = StringIO()
        call_command("check_readiness", "--check-db", "--json", stdout=output)
        self.assertNotIn("DO_NOT_EXPOSE", output.getvalue())
        self.assertEqual(json.loads(output.getvalue())["checks"][-1]["status"], "warning")

    def test_expiry_dry_run_does_not_change_stock_or_order(self):
        order = self.order()
        Order.objects.filter(pk=order.pk).update(created_at=timezone.now() - timedelta(hours=2))
        output = StringIO()
        call_command("expire_reservations", "--dry-run", stdout=output)
        order.refresh_from_db()
        self.stock.refresh_from_db()
        self.assertEqual(order.status, "pending")
        self.assertEqual(self.stock.quantity, 9)
        self.assertIn("no orders, stock or request limits changed", output.getvalue())

    def test_release_dry_run_keeps_rewards_pending(self):
        order = self.delivered()
        WalletTransaction.objects.filter(order=order).update(
            created_at=timezone.now() - timedelta(days=6)
        )
        output = StringIO()
        call_command("release_pending", "--dry-run", stdout=output)
        self.assertIn("no balances changed", output.getvalue())
        self.assertEqual(WalletTransaction.objects.filter(order=order, status="pending").count(), 3)
