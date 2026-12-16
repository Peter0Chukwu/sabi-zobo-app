import hashlib
import hmac
import json
from datetime import timedelta
from decimal import Decimal
from unittest.mock import patch

from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.management import call_command
from django.db import IntegrityError, transaction
from django.test import Client, TestCase
from django.urls import reverse
from django.utils import timezone

from accounts.models import User

from .models import Inventory, Order, PayoutBatch, Product, Vendor, WalletTransaction
from .payments import PaymentError, paystack
from .payouts import check_status, mark_paid, reject_payout, send_payout
from .services import (
    close_order,
    collect_order,
    confirm_payment,
    issue_pickup_code,
    place_order,
    release_reward,
    reserve_payout,
)


class StoreTests(TestCase):
    def setUp(self):
        self.referrer = User.objects.create_user("referrer", email="ref@example.com")
        self.buyer = User.objects.create_user(
            "buyer", email="buyer@example.com", referred_by=self.referrer
        )
        self.partner_user = User.objects.create_user("partner", email="partner@example.com")
        self.other = User.objects.create_user("other", email="other@example.com")
        self.vendor = Vendor.objects.create(
            user=self.partner_user,
            business_name="Bodija pickup",
            address="1 Market Road",
            city="Ibadan",
            phone="08012345678",
            latitude=7.4,
            longitude=3.9,
            status="approved",
        )
        self.product = Product.objects.create(name="Original Zobo", price=500, cost_price=200)
        self.stock = Inventory.objects.create(vendor=self.vendor, product=self.product, quantity=10)
        self.client.force_login(self.buyer)

    def order(self):
        return place_order(self.buyer, self.product.pk, 7.4, 3.9)

    def paid(self):
        order = self.order()
        confirm_payment(order.paystack_reference, self.payment_data(order))
        order.refresh_from_db()
        return order

    def delivered(self):
        order = self.paid()
        code = issue_pickup_code(order.pk, self.buyer)
        collect_order(order.pk, self.vendor, code)
        order.refresh_from_db()
        return order

    def payment_data(self, order):
        return {
            "status": "success",
            "currency": "NGN",
            "amount": 50000,
            "reference": order.paystack_reference,
        }

    def available(self):
        order = self.delivered()
        for tx in WalletTransaction.objects.filter(order=order):
            release_reward(tx.pk, timezone.now() + timedelta(days=1))
        return order

    def batch(self):
        self.available()
        self.buyer.bank_code, self.buyer.account_number, self.buyer.account_name = (
            "058",
            "0123456789",
            "Buyer",
        )
        self.buyer.save()
        return reserve_payout(self.buyer.pk, minimum=Decimal(1))

    def test_exact_business_split(self):
        o = self.order()
        self.assertEqual(
            (
                o.production_cost,
                o.buyer_reward,
                o.referral_reward,
                o.vendor_reward,
                o.company_profit,
            ),
            (Decimal(200), Decimal(70), Decimal(30), Decimal(100), Decimal(100)),
        )
        self.stock.refresh_from_db()
        self.assertEqual(self.stock.quantity, 9)

    def test_unused_referral_returns_to_company(self):
        self.buyer.referred_by = None
        self.buyer.save()
        o = self.order()
        self.assertEqual(o.company_profit, 130)
        self.assertEqual(o.referral_reward, 0)
        self.assertEqual(o.buyer_reward, 70)

    def test_snapshots_do_not_change_when_product_changes(self):
        o = self.paid()
        self.product.price, self.product.cost_price = 1000, 100
        self.product.save()
        collect_order(o.pk, self.vendor, issue_pickup_code(o.pk, self.buyer))
        self.assertEqual(WalletTransaction.objects.get(order=o, type="cashback").amount, 70)

    def test_nearest_stocked_approved_vendor(self):
        remote = Vendor.objects.create(
            user=self.other,
            business_name="Remote",
            address="Other",
            city="Lagos",
            phone="080",
            latitude=6.5,
            longitude=3.5,
            status="approved",
        )
        Inventory.objects.create(vendor=remote, product=self.product, quantity=2)
        self.assertEqual(self.order().vendor, self.vendor)
        self.stock.quantity = 0
        self.stock.save()
        self.assertEqual(self.order().vendor, remote)

    def test_suspended_and_out_of_stock_not_assigned(self):
        self.vendor.status = "suspended"
        self.vendor.save()
        with self.assertRaises(ValidationError):
            self.order()
        self.assertEqual(Order.objects.count(), 0)

    def test_inactive_product_not_orderable(self):
        self.product.is_active = False
        self.product.save()
        with self.assertRaises(Product.DoesNotExist):
            self.order()

    def test_pending_order_limit(self):
        for _ in range(3):
            self.order()
        with self.assertRaises(ValidationError):
            self.order()

    def test_payment_validation_and_replay(self):
        o = self.order()
        for field, value in [
            ("amount", 100),
            ("currency", "USD"),
            ("reference", "wrong"),
            ("status", "failed"),
        ]:
            data = self.payment_data(o)
            data[field] = value
            with self.assertRaises(ValidationError):
                confirm_payment(o.paystack_reference, data)
        confirm_payment(o.paystack_reference, self.payment_data(o))
        confirm_payment(o.paystack_reference, self.payment_data(o))
        o.refresh_from_db()
        self.assertEqual(o.status, "paid")
        self.assertEqual(WalletTransaction.objects.count(), 0)

    def test_only_assigned_vendor_can_collect(self):
        o = self.paid()
        other_vendor = Vendor.objects.create(
            user=self.other, business_name="Other", latitude=1, longitude=1
        )
        with self.assertRaises(Order.DoesNotExist):
            collect_order(o.pk, other_vendor, issue_pickup_code(o.pk, self.buyer))

    def test_pickup_codes_rotated_hashed_and_attempt_limited(self):
        o = self.paid()
        first = issue_pickup_code(o.pk, self.buyer)
        second = issue_pickup_code(o.pk, self.buyer)
        o.refresh_from_db()
        self.assertNotIn(second, o.pickup_code_hash)
        with self.assertRaises(ValidationError):
            collect_order(o.pk, self.vendor, first)
        o.refresh_from_db()
        self.assertEqual(o.pickup_attempts, 1)
        Order.objects.filter(pk=o.pk).update(pickup_attempts=10)
        with self.assertRaises(ValidationError):
            collect_order(o.pk, self.vendor, second)
        self.assertEqual(WalletTransaction.objects.count(), 0)

    def test_delivery_credits_once_and_no_signal_side_effects(self):
        o = self.delivered()
        self.assertEqual(WalletTransaction.objects.filter(order=o).count(), 3)
        self.buyer.wallet.refresh_from_db()
        self.assertEqual(self.buyer.wallet.pending_balance, 70)
        with self.assertRaises(ValidationError):
            collect_order(o.pk, self.vendor, "00000000")
        o.save()
        self.assertEqual(WalletTransaction.objects.filter(order=o).count(), 3)

    def test_delivery_rolls_back_on_partial_failure(self):
        o = self.paid()
        code = issue_pickup_code(o.pk, self.buyer)
        with patch(
            "store.services.WalletTransaction.objects.create",
            side_effect=RuntimeError("database failure"),
        ):
            with self.assertRaises(RuntimeError):
                collect_order(o.pk, self.vendor, code)
        o.refresh_from_db()
        self.assertEqual(o.status, "paid")
        self.assertEqual(WalletTransaction.objects.count(), 0)
        self.buyer.wallet.refresh_from_db()
        self.assertEqual(self.buyer.wallet.pending_balance, 0)

    def test_release_hold_and_idempotency(self):
        o = self.delivered()
        tx = WalletTransaction.objects.get(order=o, type="cashback")
        self.assertFalse(release_reward(tx.pk, timezone.now() - timedelta(days=5)))
        self.assertTrue(release_reward(tx.pk, timezone.now()))
        self.assertFalse(release_reward(tx.pk, timezone.now()))
        self.buyer.wallet.refresh_from_db()
        self.assertEqual(self.buyer.wallet.available_balance, 70)
        self.assertEqual(self.buyer.wallet.pending_balance, 0)

    def test_refund_pending_and_available_rewards(self):
        o = self.delivered()
        buyer_tx = WalletTransaction.objects.get(order=o, type="cashback")
        release_reward(buyer_tx.pk, timezone.now())
        close_order(o.pk, self.other, refunded=True)
        close_order(o.pk, self.other, refunded=True)
        self.assertEqual(WalletTransaction.objects.filter(order=o, status="reversed").count(), 3)
        self.buyer.wallet.refresh_from_db()
        self.assertEqual(self.buyer.wallet.available_balance, 0)
        self.assertFalse(release_reward(buyer_tx.pk, timezone.now()))

    def test_refund_blocked_for_reserved_and_paid_out(self):
        b = self.batch()
        o = Order.objects.get(buyer=self.buyer)
        with self.assertRaises(ValidationError):
            close_order(o.pk, self.other, refunded=True)
        PayoutBatch.objects.filter(pk=b.pk).update(status="approved")
        mark_paid(b)
        with self.assertRaises(ValidationError):
            close_order(o.pk, self.other, refunded=True)

    def test_cancel_releases_stock_once(self):
        o = self.order()
        close_order(o.pk, self.buyer)
        close_order(o.pk, self.buyer)
        self.stock.refresh_from_db()
        self.assertEqual(self.stock.quantity, 10)
        with self.assertRaises(ValidationError):
            confirm_payment(o.paystack_reference, self.payment_data(o))

    def test_customer_cannot_cancel_after_payment_started(self):
        o = self.order()
        Order.objects.filter(pk=o.pk).update(payment_started_at=timezone.now())
        self.client.post(reverse("cancel_order", args=[o.pk]))
        o.refresh_from_db()
        self.assertEqual(o.status, "pending")

    def test_payout_fee_and_idempotent_reservation(self):
        b = self.batch()
        self.assertEqual(
            (b.gross_amount, b.commission_deducted, b.net_amount),
            (Decimal(70), Decimal(7), Decimal(63)),
        )
        self.assertIsNone(reserve_payout(self.buyer.pk, minimum=Decimal(1)))
        self.assertEqual(b.account_number, "0123456789")
        self.assertEqual(WalletTransaction.objects.get(user=self.buyer).status, "processing")

    def test_minimum_bank_details_and_dry_run(self):
        self.available()
        self.assertIsNone(reserve_payout(self.buyer.pk, minimum=Decimal(1)))
        self.buyer.bank_code, self.buyer.account_number, self.buyer.account_name = (
            "058",
            "0123456789",
            "Buyer",
        )
        self.buyer.save()
        self.assertIsNone(reserve_payout(self.buyer.pk))
        preview = reserve_payout(self.buyer.pk, minimum=Decimal(1), dry_run=True)
        self.assertEqual(preview["net"], 63)
        self.assertEqual(PayoutBatch.objects.count(), 0)

    def test_reject_restores_once_and_stale_mark_paid_cannot_overwrite(self):
        b = self.batch()
        self.assertTrue(reject_payout(b))
        self.assertFalse(reject_payout(b))
        self.assertFalse(mark_paid(b))
        self.buyer.wallet.refresh_from_db()
        self.assertEqual(self.buyer.wallet.available_balance, 70)
        b.refresh_from_db()
        self.assertEqual(b.status, "rejected")

    @patch("store.payouts.paystack")
    def test_payout_uses_bank_snapshot_and_duplicate_send_skipped(self, provider):
        b = self.batch()
        self.buyer.account_number = "9999999999"
        self.buyer.save()
        provider.side_effect = [
            {"recipient_code": "RCP_123"},
            {"status": "success", "transfer_code": "TRF_123"},
        ]
        self.assertEqual(send_payout(b), "Transfer confirmed.")
        self.assertEqual(provider.call_args_list[0].kwargs["json"]["account_number"], "0123456789")
        send_payout(b)
        self.assertEqual(provider.call_count, 2)
        b.refresh_from_db()
        self.assertEqual(b.status, "paid")

    @patch("store.payouts.paystack")
    def test_payout_unknown_outcome_stays_reserved(self, provider):
        b = self.batch()
        provider.side_effect = [{"recipient_code": "RCP_123"}, PaymentError("timeout")]
        send_payout(b)
        b.refresh_from_db()
        self.assertEqual(b.status, "approved")
        self.buyer.wallet.refresh_from_db()
        self.assertEqual(self.buyer.wallet.available_balance, 0)
        provider.side_effect = PaymentError("not found")
        check_status(b)
        b.refresh_from_db()
        self.assertEqual(b.status, "approved")

    @patch("store.payouts.paystack", side_effect=PaymentError("timeout"))
    def test_recipient_setup_failure_is_safe_to_retry(self, provider):
        b = self.batch()
        send_payout(b)
        b.refresh_from_db()
        self.assertEqual(b.status, "pending")

    @patch("store.payouts.paystack")
    def test_confirmed_transfer_failure_restores(self, provider):
        b = self.batch()
        provider.side_effect = [{"recipient_code": "RCP_123"}, {"status": "failed"}]
        send_payout(b)
        b.refresh_from_db()
        self.assertEqual(b.status, "failed")
        self.buyer.wallet.refresh_from_db()
        self.assertEqual(self.buyer.wallet.available_balance, 70)

    def test_webhook_requires_signature_and_is_idempotent(self):
        o = self.order()
        raw = json.dumps({"event": "charge.success", "data": self.payment_data(o)}).encode()
        url = reverse("payment_webhook")
        self.assertEqual(
            self.client.post(url, raw, content_type="application/json").status_code, 400
        )
        sig = hmac.new(settings.PAYSTACK_SECRET_KEY.encode(), raw, hashlib.sha512).hexdigest()
        for _ in range(2):
            self.assertEqual(
                self.client.post(
                    url, raw, content_type="application/json", HTTP_X_PAYSTACK_SIGNATURE=sig
                ).status_code,
                200,
            )
        o.refresh_from_db()
        self.assertEqual(o.status, "paid")

    def test_views_and_authorization(self):
        o = self.paid()
        for url in [
            "/",
            "/dashboard/",
            "/bank-details/",
            f"/orders/{o.pk}/",
            "/checkout/?product=1",
            "/partners/apply/",
            "/how-it-works/",
        ]:
            with patch("store.views.get_banks", return_value=[]):
                self.assertEqual(self.client.get(url).status_code, 200, url)
        self.assertEqual(self.client.get("/operations/").status_code, 403)
        self.client.force_login(self.other)
        self.assertEqual(self.client.get(f"/orders/{o.pk}/").status_code, 404)
        self.assertEqual(self.client.post(f"/orders/{o.pk}/pickup-code/").status_code, 404)
        self.client.force_login(self.partner_user)
        self.assertEqual(self.client.get("/partners/dashboard/").status_code, 200)

    def test_admin_analytics_and_financial_readonly(self):
        self.other.is_staff, self.other.is_superuser = True, True
        self.other.save()
        self.client.force_login(self.other)
        self.assertEqual(self.client.get("/operations/").status_code, 200)
        for model in [
            "order",
            "vendor",
            "inventory",
            "product",
            "wallet",
            "wallettransaction",
            "payoutbatch",
            "auditevent",
        ]:
            self.assertEqual(self.client.get(f"/admin/store/{model}/").status_code, 200, model)
        self.assertEqual(self.client.get("/admin/store/wallet/add/").status_code, 403)

    def test_product_catalog_accepts_multiple_products(self):
        Product.objects.create(name="Ginger", price=700, cost_price=300)
        response = self.client.get("/")
        self.assertContains(response, "Original Zobo")
        self.assertContains(response, "Ginger")

    @patch("store.views.paystack", side_effect=PaymentError("Provider unavailable"))
    def test_checkout_failure_keeps_order_for_reconciliation(self, provider):
        o = self.order()
        response = self.client.post(reverse("start_payment", args=[o.pk]), follow=True)
        self.assertContains(response, "Provider unavailable")
        o.refresh_from_db()
        self.assertIsNotNone(o.payment_started_at)
        self.assertEqual(o.status, "pending")

    @patch("store.views.paystack", return_value={"authorization_url": "https://evil.example/steal"})
    def test_provider_redirect_allowlisted(self, provider):
        o = self.order()
        response = self.client.post(reverse("start_payment", args=[o.pk]))
        self.assertRedirects(
            response, reverse("order_detail", args=[o.pk]), fetch_redirect_response=False
        )

    def test_csrf_enforced_and_logout_post_only(self):
        c = Client(enforce_csrf_checks=True)
        c.force_login(self.buyer)
        self.assertEqual(c.post("/checkout/", {}).status_code, 403)
        self.assertEqual(c.get("/accounts/logout/").status_code, 405)

    def test_constraints_reject_duplicate_reward_and_negative_wallet(self):
        o = self.delivered()
        with self.assertRaises(IntegrityError), transaction.atomic():
            WalletTransaction.objects.create(order=o, user=self.buyer, amount=70, type="cashback")
        w = self.buyer.wallet
        with self.assertRaises(IntegrityError), transaction.atomic():
            w.available_balance = -1
            w.save()

    def test_commands_hold_expiration_and_repeated_runs(self):
        self.delivered()
        call_command("release_pending")
        self.assertEqual(WalletTransaction.objects.filter(status="available").count(), 0)
        call_command("release_pending", days=0)
        call_command("release_pending", days=0)
        self.assertEqual(WalletTransaction.objects.filter(status="available").count(), 3)
        o = self.order()
        Order.objects.filter(pk=o.pk).update(created_at=timezone.now() - timedelta(hours=1))
        call_command("expire_reservations")
        o.refresh_from_db()
        self.assertEqual(o.status, "cancelled")

    @patch("store.payments.requests.request")
    def test_provider_client_handles_bad_json_timeout_and_status(self, request):
        import requests

        request.side_effect = requests.Timeout()
        with self.assertRaises(PaymentError):
            paystack("GET", "transaction/verify/example")
        request.side_effect = None
        request.return_value.json.return_value = []
        with self.assertRaises(PaymentError):
            paystack("GET", "example")
        self.assertEqual(request.call_args.kwargs["timeout"], (5, 25))

    def test_vendor_application_requires_approval_and_cannot_choose_status(self):
        self.client.force_login(self.other)
        response = self.client.post(
            "/partners/apply/",
            {
                "business_name": "Dugbe Pickup",
                "address": "2 Main St",
                "city": "Ibadan",
                "phone": "08022222222",
                "latitude": "7.380000",
                "longitude": "3.920000",
                "status": "approved",
            },
        )
        self.assertEqual(response.status_code, 302)
        vendor = Vendor.objects.get(user=self.other)
        self.assertEqual(vendor.status, "pending")
        self.assertContains(self.client.get("/partners/dashboard/"), "Awaiting approval")
        self.assertEqual(self.client.get("/partners/apply/").status_code, 302)

    @patch("store.views.resolve_account", return_value=("Verified Buyer", None))
    @patch("store.views.get_banks", return_value=[{"code": "058", "name": "GTBank"}])
    def test_bank_details_verified_saved_and_invalid_input_rejected(self, banks, resolve):
        response = self.client.post(
            "/bank-details/", {"bank_code": "058", "account_number": "0123456789"}
        )
        self.assertEqual(response.status_code, 302)
        self.buyer.refresh_from_db()
        self.assertEqual(self.buyer.account_name, "Verified Buyer")
        response = self.client.post("/bank-details/", {"bank_code": "058", "account_number": "123"})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(resolve.call_count, 1)

    @patch("store.views.paystack")
    def test_browser_callback_and_missed_callback_reconciliation(self, provider):
        o = self.order()
        provider.return_value = self.payment_data(o)
        response = self.client.get("/payment/callback/", {"reference": o.paystack_reference})
        self.assertEqual(response.status_code, 302)
        o.refresh_from_db()
        self.assertEqual(o.status, "paid")
        another = self.order()
        Order.objects.filter(pk=another.pk).update(payment_started_at=timezone.now())
        with patch(
            "store.management.commands.reconcile_payments.paystack",
            return_value=self.payment_data(another),
        ):
            call_command("reconcile_payments")
        another.refresh_from_db()
        self.assertEqual(another.status, "paid")

    def test_vendor_pickup_ui_and_customer_code_page(self):
        o = self.paid()
        response = self.client.post(reverse("pickup_code", args=[o.pk]))
        self.assertEqual(response["Cache-Control"], "no-store")
        code = response.context["pickup_code"]
        self.client.force_login(self.partner_user)
        response = self.client.post(
            "/partners/dashboard/", {"order_id": o.pk, "code": code}, follow=True
        )
        self.assertContains(response, "Collection confirmed")
        o.refresh_from_db()
        self.assertEqual(o.status, "delivered")

    def test_checkout_form_and_invalid_location(self):
        response = self.client.post(
            "/checkout/", {"product_id": self.product.pk, "latitude": 100, "longitude": 3}
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(Order.objects.count(), 0)
        response = self.client.post(
            "/checkout/",
            {"product_id": self.product.pk, "latitude": "7.400000", "longitude": "3.900000"},
        )
        self.assertEqual(response.status_code, 302)
        self.assertEqual(Order.objects.count(), 1)

    def test_create_payout_command_dry_run_and_repeat(self):
        self.available()
        self.buyer.bank_code, self.buyer.account_number, self.buyer.account_name = (
            "058",
            "0123456789",
            "Buyer",
        )
        self.buyer.save()
        call_command("create_payouts", minimum=Decimal("1"), dry_run=True)
        self.assertEqual(PayoutBatch.objects.count(), 0)
        call_command("create_payouts", minimum=Decimal("1"))
        call_command("create_payouts", minimum=Decimal("1"))
        self.assertEqual(PayoutBatch.objects.count(), 1)

    def test_customer_cancel_ui_before_payment(self):
        o = self.order()
        self.client.post(reverse("cancel_order", args=[o.pk]))
        o.refresh_from_db()
        self.assertEqual(o.status, "cancelled")

    def test_kobo_rounding_preserves_total_margin(self):
        for kobo in range(1, 1000):
            self.product.price = Decimal("200") + Decimal(kobo) / 100
            total = (
                self.product.cashback_amount
                + self.product.referral_amount
                + self.product.vendor_amount
                + self.product.seller_take_home
            )
            self.assertEqual(total, self.product.profit)
            self.assertGreaterEqual(self.product.seller_take_home, 0)
            self.assertGreaterEqual(self.product.referral_amount, 0)
        self.product.price = Decimal("200.02")
        self.assertEqual(self.product.cashback_amount, Decimal(".01"))
        self.assertEqual(self.product.referral_amount, Decimal("0"))

    @patch("store.payouts.paystack")
    def test_full_collection_hold_and_payout_lifecycle(self, provider):
        Inventory.objects.filter(pk=self.stock.pk).update(quantity=20)
        self.buyer.bank_code, self.buyer.account_number, self.buyer.account_name = (
            "058",
            "0123456789",
            "Buyer",
        )
        self.buyer.save()
        for _ in range(15):
            self.delivered()
        self.assertIsNone(reserve_payout(self.buyer.pk))
        WalletTransaction.objects.update(created_at=timezone.now() - timedelta(days=6))
        call_command("release_pending")
        self.buyer.wallet.refresh_from_db()
        self.assertEqual(self.buyer.wallet.available_balance, 1050)
        call_command("create_payouts")
        batch = PayoutBatch.objects.get(user=self.buyer)
        self.assertEqual(batch.net_amount, 945)
        provider.side_effect = [{"recipient_code": "RCP_test"}, {"status": "pending"}]
        send_payout(batch)
        from .payouts import payout_reference

        provider.side_effect = None
        provider.return_value = {
            "reference": payout_reference(batch),
            "currency": "NGN",
            "amount": 94500,
            "status": "success",
        }
        check_status(batch)
        batch.refresh_from_db()
        self.assertEqual(batch.status, "paid")
        self.assertEqual(
            WalletTransaction.objects.filter(user=self.buyer, status="paid_out").count(), 15
        )
        self.buyer.wallet.refresh_from_db()
        self.assertEqual(self.buyer.wallet.available_balance, 0)


class BankClientTests(TestCase):
    def setUp(self):
        from django.core.cache import cache

        cache.clear()

    @patch("store.banks.requests.get")
    def test_list_filters_inactive_and_caches(self, request):
        from .banks import get_banks

        request.return_value.json.return_value = {
            "status": True,
            "data": [
                {"code": "002", "name": "Zenith"},
                {"code": "001", "name": "Access"},
                {"code": "003", "name": "Inactive", "active": False},
                {},
            ],
        }
        self.assertEqual([b["name"] for b in get_banks()], ["Access", "Zenith"])
        get_banks()
        self.assertEqual(request.call_count, 1)

    @patch("store.banks.requests.get")
    def test_invalid_json_shapes_fail_closed(self, request):
        from .banks import get_banks, resolve_account

        for response in [None, [], {"status": True, "data": None}, {"status": False}]:
            request.return_value.json.return_value = response
            self.assertEqual(get_banks(), [])
            name, error = resolve_account("0123456789", "058")
            self.assertIsNone(name)
            self.assertTrue(error)

    @patch("store.banks.requests.get")
    def test_resolve_success_and_network_failure(self, request):
        import requests

        from .banks import get_banks, resolve_account

        request.return_value.json.return_value = {
            "status": True,
            "data": {"account_name": "A Buyer"},
        }
        self.assertEqual(resolve_account("0123456789", "058"), ("A Buyer", None))
        request.side_effect = requests.Timeout()
        self.assertEqual(get_banks(), [])
        self.assertIsNone(resolve_account("0123456789", "058")[0])
