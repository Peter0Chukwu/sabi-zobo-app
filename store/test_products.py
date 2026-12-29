import io
import tempfile
from decimal import Decimal

from django.core.exceptions import ValidationError
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from PIL import Image

from accounts.models import User
from store.admin import ProductAdminForm
from store.models import Product, validate_product_image


class ProductAdminTests(TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        setting = override_settings(MEDIA_ROOT=directory.name)
        setting.enable()
        self.addCleanup(setting.disable)
        self.admin = User.objects.create_superuser("operator", "operator@example.com", "pass")

    def image(self, kind="PNG"):
        output = io.BytesIO()
        Image.new("RGB", (8, 8), "red").save(output, format=kind)
        return SimpleUploadedFile("product." + kind.lower(), output.getvalue())

    @override_settings(DEBUG=True)
    def test_upload_and_storefront_display(self):
        self.client.force_login(self.admin)
        response = self.client.post(
            "/admin/store/product/add/",
            {
                "name": "Hibiscus",
                "description": "Fresh zobo",
                "price": "500",
                "cost_price": "200",
                "is_active": "on",
                "image": self.image(),
                "_save": "Save",
            },
        )
        self.assertEqual(response.status_code, 302)
        product = Product.objects.get(name="Hibiscus")
        self.assertTrue(product.image.storage.exists(product.image.name))
        self.assertEqual(product.cashback_amount, Decimal("70"))
        self.assertContains(self.client.get("/"), product.image.url)

    def test_add_form_explains_live_calculation(self):
        self.client.force_login(self.admin)
        response = self.client.get("/admin/store/product/add/")
        self.assertContains(response, "Selling / listing price")
        self.assertContains(response, "Cost price")
        self.assertContains(response, 'id="reward-buyer"')
        self.assertContains(response, "product-rewards.js")
        self.assertContains(response, 'type="file"')

    def test_customer_vendor_and_unprivileged_staff_cannot_add(self):
        for username, staff in [("customer", False), ("vendor", False), ("staff", True)]:
            user = User.objects.create_user(username, is_staff=staff)
            self.client.force_login(user)
            response = self.client.post("/admin/store/product/add/", {"name": "Forbidden"})
            self.assertIn(response.status_code, (302, 403))
        self.assertFalse(Product.objects.exists())

    def test_missing_image_allowed_and_prices_validated(self):
        form = ProductAdminForm(
            data={"name": "Original", "price": "500", "cost_price": "200", "is_active": True}
        )
        self.assertTrue(form.is_valid(), form.errors)
        product = form.save()
        self.assertFalse(product.image)
        form = ProductAdminForm(data={"name": "Loss", "price": "100", "cost_price": "200"})
        self.assertFalse(form.is_valid())

    def test_invalid_unsupported_and_oversized_images_rejected(self):
        for image in [SimpleUploadedFile("fake.png", b"not an image"), self.image("GIF")]:
            form = ProductAdminForm(
                data={"name": "Original", "price": "500", "cost_price": "200"},
                files={"image": image},
            )
            self.assertFalse(form.is_valid())
            self.assertIn("image", form.errors)
        with self.assertRaises(ValidationError):
            validate_product_image(SimpleUploadedFile("large.png", b"x" * (5 * 1024 * 1024 + 1)))
