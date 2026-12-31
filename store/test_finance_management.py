from unittest.mock import patch

from django.contrib.auth.models import Permission
from django.core.exceptions import PermissionDenied, ValidationError
from django.test import Client, TestCase, override_settings

from accounts.models import User
from store import tests as fixtures
from store.finance_management import review_payout
from store.models import AuditEvent, PayoutBatch
from store.payments import PaymentError


class FinanceManagementTests(TestCase):
    setUp = fixtures.StoreTests.setUp
    order = fixtures.StoreTests.order
    paid = fixtures.StoreTests.paid
    delivered = fixtures.StoreTests.delivered
    payment_data = fixtures.StoreTests.payment_data
    available = fixtures.StoreTests.available
    batch = fixtures.StoreTests.batch

    def operator(self):
        admin = User.objects.create_superuser("finance", "finance@example.com", "secret")
        self.client.force_login(admin)
        return admin

    def test_reject_pending_restores_once(self):
        actor = self.operator()
        batch = self.batch()
        result = review_payout(
            actor, batch.pk, "reject", "pending", "Details need correction", True
        )
        self.assertIn("restored", result)
        batch.refresh_from_db()
        self.assertEqual(batch.status, "rejected")
        with self.assertRaises(ValidationError):
            review_payout(actor, batch.pk, "reject", "pending", "Repeat", True)
        self.assertEqual(
            AuditEvent.objects.filter(action="payout.review.reject", actor=actor).count(), 1
        )

    @patch("store.finance_management.send_payout", return_value="Transfer pending.")
    def test_send_requires_explicit_review_and_calls_existing_service(self, send):
        actor = self.operator()
        batch = self.batch()
        for confirmed, reason in [(False, "Review"), (True, "")]:
            with self.assertRaises(ValidationError):
                review_payout(actor, batch.pk, "send", "pending", reason, confirmed)
        send.assert_not_called()
        self.assertEqual(
            review_payout(actor, batch.pk, "send", "pending", "Bank checked", True),
            "Transfer pending.",
        )
        send.assert_called_once()
        self.assertTrue(
            AuditEvent.objects.filter(action="payout.result.send", actor=actor).exists()
        )

    @patch("store.finance_management.send_payout")
    def test_uncertain_transfer_cannot_be_rejected_or_resent(self, send):
        actor = self.operator()
        batch = self.batch()
        PayoutBatch.objects.filter(pk=batch.pk).update(status="approved")
        for action in ["send", "reject"]:
            with self.assertRaises(ValidationError):
                review_payout(actor, batch.pk, action, "approved", "Unsafe attempt", True)
        send.assert_not_called()

    @patch("store.payouts.paystack", side_effect=PaymentError("Unavailable"))
    def test_uncertain_check_keeps_funds_reserved(self, provider):
        actor = self.operator()
        batch = self.batch()
        PayoutBatch.objects.filter(pk=batch.pk).update(status="approved")
        outcome = review_payout(actor, batch.pk, "check", "approved", "Reconcile test", True)
        self.assertIn("Funds stay reserved", outcome)
        batch.refresh_from_db()
        self.assertEqual(batch.status, "approved")
        provider.assert_called_once_with("GET", f"transfer/verify/zobo-payout-{batch.pk:010d}")

    def test_transfer_code_blocks_pending_send_or_rejection(self):
        actor = self.operator()
        batch = self.batch()
        PayoutBatch.objects.filter(pk=batch.pk).update(paystack_transfer_code="TRF_test")
        with self.assertRaises(ValidationError):
            review_payout(actor, batch.pk, "send", "pending", "Review", True)
        with self.assertRaises(ValidationError):
            review_payout(actor, batch.pk, "reject", "pending", "Review", True)

    @override_settings(PAYSTACK_SECRET_KEY="sk_test_not_a_real_secret")
    def test_custom_screens_and_masked_bank_data(self):
        self.operator()
        batch = self.batch()
        response = self.client.get("/operations/payouts/")
        self.assertContains(response, f"#{batch.pk}")
        response = self.client.get(f"/operations/payouts/{batch.pk}/")
        self.assertContains(response, "Paystack mode: <strong>Test</strong>", html=True)
        self.assertContains(response, batch.account_number[-4:])
        self.assertNotContains(response, batch.account_number)
        self.assertNotContains(response, "sk_test_not_a_real_secret")
        response = self.client.post(
            f"/operations/payouts/{batch.pk}/",
            {
                "action": "reject",
                "expected_status": "pending",
                "reason": "Incorrect details",
                "confirmed": "on",
            },
        )
        self.assertRedirects(response, f"/operations/payouts/{batch.pk}/")

    def test_permissions_csrf_and_read_only(self):
        batch = self.batch()
        self.assertEqual(self.client.get("/operations/payouts/").status_code, 403)
        with self.assertRaises(PermissionDenied):
            review_payout(self.buyer, batch.pk, "send", "pending", "No", True)
        viewer = User.objects.create_user("reviewer", is_staff=True)
        viewer.user_permissions.add(Permission.objects.get(codename="view_payoutbatch"))
        self.client.force_login(viewer)
        self.assertEqual(self.client.get(f"/operations/payouts/{batch.pk}/").status_code, 200)
        self.assertEqual(self.client.post(f"/operations/payouts/{batch.pk}/", {}).status_code, 403)
        actor = self.operator()
        csrf = Client(enforce_csrf_checks=True)
        csrf.force_login(actor)
        self.assertEqual(csrf.post(f"/operations/payouts/{batch.pk}/", {}).status_code, 403)
