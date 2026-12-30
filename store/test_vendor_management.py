import uuid
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from unittest import skipUnless

from django.contrib.auth.models import Permission
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import connection, connections
from django.test import Client, TestCase, TransactionTestCase

from accounts.models import User
from store.models import AuditEvent, Inventory, Product, Vendor
from store.services import place_order
from store.vendor_management import adjust_inventory, change_vendor_status


class VendorManagementTests(TestCase):
    def setUp(self):
        self.admin = User.objects.create_superuser("operator", "operator@example.com", "secret")
        self.owner = User.objects.create_user("partner")
        self.vendor = Vendor.objects.create(
            user=self.owner,
            business_name="Bodija",
            address="1 Market St",
            city="Ibadan",
            phone="08012345678",
            latitude=7.4,
            longitude=3.9,
        )
        self.product = Product.objects.create(name="Original", price=500, cost_price=200)
        self.client.force_login(self.admin)

    def approve(self):
        change_vendor_status(self.admin, self.vendor.pk, "approved", "pending", "Location verified")
        self.vendor.refresh_from_db()

    def test_approve_suspend_reactivate_audit(self):
        self.approve()
        change_vendor_status(
            self.admin, self.vendor.pk, "suspended", "approved", "Temporary closure"
        )
        change_vendor_status(self.admin, self.vendor.pk, "approved", "suspended", "Reopened")
        self.vendor.refresh_from_db()
        self.assertEqual(self.vendor.status, "approved")
        self.assertEqual(
            AuditEvent.objects.filter(actor=self.admin, action__startswith="vendor.").count(), 3
        )
        with self.assertRaises(ValidationError):
            change_vendor_status(self.admin, self.vendor.pk, "suspended", "pending", "Stale form")

    def test_allocate_adjust_and_reject_replay_or_negative(self):
        self.approve()
        stock = adjust_inventory(self.admin, self.vendor.pk, self.product.pk, 10, "Delivery")
        adjust_inventory(
            self.admin, self.vendor.pk, self.product.pk, -2, "Breakage", expected_quantity=10
        )
        for change, expected in [(-9, 8), (1, 10), (0, 8)]:
            with self.assertRaises(ValidationError):
                adjust_inventory(
                    self.admin, self.vendor.pk, self.product.pk, change, "Test", expected
                )
        stock.refresh_from_db()
        self.assertEqual(stock.quantity, 8)
        self.assertEqual(AuditEvent.objects.filter(action="inventory.adjusted").count(), 2)
        self.assertIn(
            "10 → 8", AuditEvent.objects.filter(action="inventory.adjusted").latest("pk").detail
        )

    def test_pending_or_suspended_cannot_receive_stock(self):
        with self.assertRaises(ValidationError):
            adjust_inventory(self.admin, self.vendor.pk, self.product.pk, 10, "Delivery")
        self.approve()
        stock = adjust_inventory(self.admin, self.vendor.pk, self.product.pk, 10, "Delivery")
        change_vendor_status(self.admin, self.vendor.pk, "suspended", "approved", "Closed")
        with self.assertRaises(ValidationError):
            adjust_inventory(self.admin, self.vendor.pk, self.product.pk, 1, "Delivery")
        adjust_inventory(self.admin, self.vendor.pk, self.product.pk, -1, "Damaged", stock.quantity)
        with self.assertRaises(ValidationError):
            place_order(self.owner, self.product.pk, 7.4, 3.9)

    def test_permissions_and_csrf(self):
        for user in [self.owner, User.objects.create_user("staff", is_staff=True)]:
            self.client.force_login(user)
            for url in [
                "/operations/vendors/",
                f"/operations/vendors/{self.vendor.pk}/",
                "/operations/inventory/",
                "/operations/inventory/allocate/",
            ]:
                self.assertEqual(self.client.get(url).status_code, 403)
                self.assertEqual(self.client.post(url, {}).status_code, 403)
            with self.assertRaises(PermissionDenied):
                change_vendor_status(user, self.vendor.pk, "approved", "pending", "Review")
            with self.assertRaises(PermissionDenied):
                adjust_inventory(user, self.vendor.pk, self.product.pk, 1, "Delivery")
        client = Client(enforce_csrf_checks=True)
        client.force_login(self.admin)
        self.assertEqual(client.post(f"/operations/vendors/{self.vendor.pk}/", {}).status_code, 403)

    def test_readonly_reviewer_cannot_change(self):
        user = User.objects.create_user("reviewer", is_staff=True)
        user.user_permissions.add(Permission.objects.get(codename="view_vendor"))
        self.client.force_login(user)
        self.assertEqual(self.client.get(f"/operations/vendors/{self.vendor.pk}/").status_code, 200)
        self.assertEqual(
            self.client.post(
                f"/operations/vendors/{self.vendor.pk}/",
                {"status": "approved", "expected_status": "pending", "reason": "Review"},
            ).status_code,
            403,
        )

    def test_custom_workflow_views(self):
        self.assertContains(
            self.client.get("/operations/vendors/?q=Bodija&status=pending"), "Bodija"
        )
        self.assertEqual(self.client.get(f"/operations/vendors/{self.vendor.pk}/").status_code, 200)
        self.vendor.refresh_from_db()
        self.assertEqual(self.vendor.status, "pending")  # GET never changes state.
        response = self.client.post(
            f"/operations/vendors/{self.vendor.pk}/",
            {"status": "approved", "expected_status": "pending", "reason": "Location checked"},
        )
        self.assertEqual(response.status_code, 302)
        response = self.client.post(
            "/operations/inventory/allocate/",
            {
                "vendor": self.vendor.pk,
                "product": self.product.pk,
                "quantity": 10,
                "submission_id": str(uuid.uuid4()),
                "reason": "Delivered",
            },
        )
        self.assertRedirects(response, "/operations/inventory/")
        stock = Inventory.objects.get(vendor=self.vendor)
        self.assertContains(self.client.get("/operations/inventory/?q=Original"), "Original")
        response = self.client.post(
            f"/operations/inventory/{stock.pk}/adjust/",
            {"change": -2, "expected_quantity": 10, "reason": "Damaged"},
        )
        self.assertRedirects(response, "/operations/inventory/")
        response = self.client.post(
            f"/operations/inventory/{stock.pk}/adjust/",
            {"change": -2, "expected_quantity": 10, "reason": "Repeated"},
        )
        self.assertContains(response, "Available stock changed")
        stock.refresh_from_db()
        self.assertEqual(stock.quantity, 8)


@skipUnless(connection.vendor == "postgresql", "Requires PostgreSQL row locking")
class StockConcurrencyTests(TransactionTestCase):
    setUp = VendorManagementTests.setUp
    approve = VendorManagementTests.approve

    def race(self, first, second):
        barrier = Barrier(2)

        def run(fn):
            connections.close_all()
            try:
                barrier.wait(timeout=10)
                return fn()
            finally:
                connections.close_all()

        with ThreadPoolExecutor(max_workers=2) as pool:
            futures = [pool.submit(run, fn) for fn in (first, second)]
            return [future.result(timeout=20) for future in futures]

    def test_concurrent_allocations_add_without_duplicates(self):
        self.approve()
        self.race(
            lambda: adjust_inventory(self.admin, self.vendor.pk, self.product.pk, 10, "Delivery A"),
            lambda: adjust_inventory(self.admin, self.vendor.pk, self.product.pk, 5, "Delivery B"),
        )
        self.assertEqual(Inventory.objects.get(vendor=self.vendor).quantity, 15)
        self.assertEqual(Inventory.objects.count(), 1)

    def test_duplicate_receipt_submission_is_applied_once(self):
        self.approve()
        token = uuid.uuid4()
        receive = lambda: adjust_inventory(
            self.admin, self.vendor.pk, self.product.pk, 10, "Same delivery", submission_id=token
        )
        self.race(receive, receive)
        self.assertEqual(Inventory.objects.get(vendor=self.vendor).quantity, 10)
        self.assertEqual(AuditEvent.objects.filter(action="inventory.adjusted").count(), 1)

    def test_checkout_racing_adjustment_conserves_stock(self):
        self.approve()
        adjust_inventory(self.admin, self.vendor.pk, self.product.pk, 10, "Delivery")
        self.race(
            lambda: adjust_inventory(
                self.admin, self.vendor.pk, self.product.pk, 5, "New delivery"
            ),
            lambda: place_order(self.owner, self.product.pk, 7.4, 3.9),
        )
        self.assertEqual(Inventory.objects.get(vendor=self.vendor).quantity, 14)
