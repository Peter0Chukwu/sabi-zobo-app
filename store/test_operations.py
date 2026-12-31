from django.test import TestCase

from accounts.models import User
from store.models import AuditEvent, Product, Vendor


class OperationsTests(TestCase):
    def setUp(self):
        self.admin = User.objects.create_superuser("owner", "owner@example.com", "secret")
        self.customer = User.objects.create_user("buyer", password="secret")

    def test_admin_login_routes_to_branded_overview(self):
        response = self.client.post("/accounts/login/", {"username": "owner", "password": "secret"})
        self.assertRedirects(response, "/operations/")
        response = self.client.get("/operations/")
        self.assertContains(response, "Store control.")
        self.assertNotContains(response, "/admin/")

    def test_customer_and_staff_without_permissions_denied(self):
        for staff in (False, True):
            self.customer.is_staff = staff
            self.customer.save()
            self.client.force_login(self.customer)
            for path in (
                "/operations/products/",
                "/operations/products/add/",
                "/operations/records/payouts/",
            ):
                self.assertEqual(self.client.get(path, follow=True).status_code, 403)
            self.assertEqual(
                self.client.post("/operations/products/add/", {"name": "No"}).status_code, 403
            )
        self.assertFalse(Product.objects.exists())

    def test_custom_product_create_edit_and_audit(self):
        self.client.force_login(self.admin)
        response = self.client.post(
            "/operations/products/add/",
            {"name": "Fresh", "price": "500", "cost_price": "200", "is_active": "on"},
        )
        self.assertRedirects(response, "/operations/products/")
        product = Product.objects.get(name="Fresh")
        self.assertEqual(product.cashback_amount, 70)
        self.assertTrue(
            AuditEvent.objects.filter(action="product.created", actor=self.admin).exists()
        )
        response = self.client.post(
            f"/operations/products/{product.pk}/edit/",
            {"name": "Updated", "price": "600", "cost_price": "200"},
        )
        self.assertRedirects(response, "/operations/products/")
        product.refresh_from_db()
        self.assertFalse(product.is_active)
        self.assertContains(self.client.get("/operations/products/?q=Updated"), "Updated")
        self.assertNotContains(self.client.get("/"), "Updated")

    def test_operations_sections_render(self):
        self.client.force_login(self.admin)
        for section in (
            "orders",
            "vendors",
            "inventory",
            "customers",
            "payouts",
            "rewards",
            "activity",
        ):
            self.assertEqual(
                self.client.get(f"/operations/records/{section}/", follow=True).status_code, 200
            )
        response = self.client.get("/operations/products/add/")
        self.assertContains(response, "multipart/form-data")
        self.assertContains(response, "product-rewards.js")

    def test_vendor_login_and_missing_profile_redirect(self):
        self.client.force_login(self.customer)
        self.assertRedirects(self.client.get("/partners/dashboard/"), "/partners/apply/")
        Vendor.objects.create(user=self.customer, business_name="Pickup", latitude=7, longitude=3)
        self.client.logout()
        response = self.client.post("/accounts/login/", {"username": "buyer", "password": "secret"})
        self.assertRedirects(response, "/partners/dashboard/")

    def test_logo_and_photo(self):
        response = self.client.get("/")
        self.assertContains(response, "store/brand/logo-transparent-v2.png")
        self.assertContains(response, "store/zobo-bottle-cutout.png")
        self.assertNotContains(response, 'class="bottle"')

    def test_compact_product_grids_on_shop_and_operations(self):
        Product.objects.create(name="Compact bottle", price=500, cost_price=200)
        response = self.client.get("/")
        self.assertContains(response, 'class="grid product-grid"')
        self.assertContains(response, 'class="card product-card"')
        self.assertContains(response, 'width="132" height="48"')
        self.client.force_login(self.admin)
        response = self.client.get("/operations/products/")
        self.assertContains(response, 'class="grid product-grid section"')
        self.assertContains(response, 'class="card product-card"')

    def test_navbar_logo_has_transparent_background(self):
        from pathlib import Path

        from django.conf import settings
        from PIL import Image

        path = Path(settings.BASE_DIR) / "store/static/store/brand/logo-transparent-v2.png"
        with Image.open(path) as logo:
            self.assertEqual(logo.mode, "RGBA")
            self.assertEqual(logo.getpixel((0, 0))[3], 0)
            self.assertEqual(logo.getchannel("A").getextrema(), (0, 255))

    def test_hero_uses_transparent_unframed_asset(self):
        from pathlib import Path

        from django.conf import settings
        from PIL import Image

        self.assertContains(self.client.get("/"), 'class="hero-photo hero-cutout"')
        with Image.open(
            Path(settings.BASE_DIR) / "store/static/store/zobo-bottle-cutout.png"
        ) as image:
            self.assertEqual(image.mode, "RGBA")
            self.assertEqual(image.getpixel((0, 0))[3], 0)
