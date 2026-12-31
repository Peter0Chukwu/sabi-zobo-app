from django.contrib.auth.models import Permission
from django.core.exceptions import PermissionDenied, ValidationError
from django.test import Client, TestCase
from django.utils import timezone

from accounts.models import User
from store import tests as fixtures
from store.models import AuditEvent, Order, WalletTransaction
from store.order_management import change_customer_access, manage_order
from store.services import place_order


class OrderCustomerManagementTests(TestCase):
    setUp = fixtures.StoreTests.setUp
    order = fixtures.StoreTests.order
    paid = fixtures.StoreTests.paid
    delivered = fixtures.StoreTests.delivered
    payment_data = fixtures.StoreTests.payment_data
    available = fixtures.StoreTests.available
    batch = fixtures.StoreTests.batch

    def operator(self):
        admin = User.objects.create_superuser("operator", "op@example.com", "secret")
        self.client.force_login(admin)
        return admin

    def test_cancel_never_started_and_repeat_rejected(self):
        actor = self.operator()
        order = self.order()
        manage_order(actor, order.pk, "cancel", "pending", "Customer request")
        self.stock.refresh_from_db()
        self.assertEqual(self.stock.quantity, 10)
        with self.assertRaises(ValidationError):
            manage_order(actor, order.pk, "cancel", "pending", "Replay")
        self.assertEqual(AuditEvent.objects.filter(action="order.review.cancel").count(), 1)

    def test_initialized_payment_cannot_be_cancelled(self):
        actor = self.operator()
        order = self.order()
        Order.objects.filter(pk=order.pk).update(payment_started_at=timezone.now())
        with self.assertRaises(ValidationError):
            manage_order(actor, order.pk, "cancel", "pending", "Cancel")
        order.refresh_from_db()
        self.assertEqual(order.status, "pending")
        self.stock.refresh_from_db()
        self.assertEqual(self.stock.quantity, 9)

    def test_refund_requires_evidence_and_reverses_rewards(self):
        actor = self.operator()
        order = self.delivered()
        with self.assertRaises(ValidationError):
            manage_order(actor, order.pk, "record_refund", "delivered", "Refund")
        manage_order(
            actor,
            order.pk,
            "record_refund",
            "delivered",
            "Refund completed",
            True,
            "refund-test-001",
        )
        self.assertEqual(
            WalletTransaction.objects.filter(order=order, status="reversed").count(), 3
        )
        order.refresh_from_db()
        self.assertEqual(order.status, "refunded")
        self.stock.refresh_from_db()
        self.assertEqual(self.stock.quantity, 9)  # No automatic refund restock.
        self.assertIn(
            "refund-test-001", AuditEvent.objects.get(action="order.review.record_refund").detail
        )

    def test_reserved_rewards_block_refund_without_partial_changes(self):
        actor = self.operator()
        self.batch()
        order = Order.objects.get(buyer=self.buyer)
        with self.assertRaises(ValidationError):
            manage_order(
                actor, order.pk, "record_refund", "delivered", "Refund", True, "refund-002"
            )
        self.assertFalse(AuditEvent.objects.filter(action="order.review.record_refund").exists())
        order.refresh_from_db()
        self.assertEqual(order.status, "delivered")

    def test_account_deactivate_reactivate_and_protected_users(self):
        actor = self.operator()
        change_customer_access(actor, self.buyer.pk, False, True, "Review")
        self.buyer.refresh_from_db()
        self.assertFalse(self.buyer.is_active)
        with self.assertRaises(ValidationError):
            change_customer_access(actor, self.buyer.pk, False, True, "Stale")
        change_customer_access(actor, self.buyer.pk, True, False, "Resolved")
        for target in [actor, User.objects.create_user("staff", is_staff=True)]:
            with self.assertRaises(ValidationError):
                change_customer_access(actor, target.pk, False, True, "Forbidden")
        self.assertEqual(AuditEvent.objects.filter(action__startswith="customer.").count(), 2)

    def test_inactive_vendor_not_assigned(self):
        actor = self.operator()
        change_customer_access(actor, self.partner_user.pk, False, True, "Closed")
        with self.assertRaises(ValidationError):
            place_order(self.buyer, self.product.pk, 7.4, 3.9)

    def test_permissions_and_csrf(self):
        order = self.order()
        for path in [
            "/operations/orders/",
            f"/operations/orders/{order.pk}/",
            "/operations/customers/",
            f"/operations/customers/{self.other.pk}/",
        ]:
            self.assertEqual(self.client.get(path).status_code, 403)
            self.assertEqual(self.client.post(path, {}).status_code, 403)
        with self.assertRaises(PermissionDenied):
            manage_order(self.buyer, order.pk, "cancel", "pending", "No")
        with self.assertRaises(PermissionDenied):
            change_customer_access(self.buyer, self.other.pk, False, True, "No")
        actor = self.operator()
        client = Client(enforce_csrf_checks=True)
        client.force_login(actor)
        self.assertEqual(client.post(f"/operations/orders/{order.pk}/", {}).status_code, 403)

    def test_views_and_readonly_role(self):
        actor = self.operator()
        order = self.order()
        for path in [
            "/operations/orders/?status=pending",
            f"/operations/orders/{order.pk}/",
            "/operations/customers/?q=buyer",
            f"/operations/customers/{self.buyer.pk}/",
        ]:
            self.assertEqual(self.client.get(path).status_code, 200)
        self.assertEqual(self.client.get(f"/operations/customers/{actor.pk}/").status_code, 404)
        response = self.client.post(
            f"/operations/orders/{order.pk}/",
            {"action": "cancel", "expected_status": "pending", "reason": "Requested"},
        )
        self.assertEqual(response.status_code, 302)
        viewer = User.objects.create_user("viewer", is_staff=True)
        viewer.user_permissions.add(Permission.objects.get(codename="view_order"))
        self.client.force_login(viewer)
        self.assertEqual(self.client.get(f"/operations/orders/{order.pk}/").status_code, 200)
        self.assertEqual(self.client.post(f"/operations/orders/{order.pk}/", {}).status_code, 403)

    def test_customer_access_post_preserves_history(self):
        self.order()
        self.operator()
        response = self.client.post(
            f"/operations/customers/{self.buyer.pk}/",
            {"active": "no", "expected_active": "yes", "reason": "Account review"},
        )
        self.assertEqual(response.status_code, 302)
        self.buyer.refresh_from_db()
        self.assertFalse(self.buyer.is_active)
        self.assertEqual(self.buyer.orders.count(), 1)
