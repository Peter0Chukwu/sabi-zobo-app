import io
import tempfile
from unittest.mock import patch

from botocore.exceptions import ClientError
from django.core.exceptions import ImproperlyConfigured
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import SimpleTestCase, TestCase, override_settings
from PIL import Image

from accounts.models import User
from config.media import media_storage
from store.models import AuditEvent, Product


class StorageConfigurationTests(SimpleTestCase):
    def test_storage_options_and_missing_values(self):
        values = {
            "MEDIA_STORAGE_BACKEND": "supabase",
            "SUPABASE_STORAGE_ENDPOINT": "https://example.supabase.co/storage/v1/s3",
            "SUPABASE_STORAGE_REGION": "test-region",
            "SUPABASE_STORAGE_ACCESS_KEY_ID": "test-access",
            "SUPABASE_STORAGE_SECRET_ACCESS_KEY": "test-secret",
            "SUPABASE_STORAGE_BUCKET": "product-images",
        }
        config = lambda key, default="": values.get(key, default)
        result = media_storage(config)
        self.assertEqual(result["BACKEND"], "storages.backends.s3.S3Storage")
        self.assertTrue(result["OPTIONS"]["querystring_auth"])
        self.assertFalse(result["OPTIONS"]["file_overwrite"])
        self.assertEqual(result["OPTIONS"]["addressing_style"], "path")
        values["SUPABASE_STORAGE_SECRET_ACCESS_KEY"] = ""
        with self.assertRaises(ImproperlyConfigured):
            media_storage(config)

    def test_signed_url_generated_without_network(self):
        from storages.backends.s3 import S3Storage

        storage = S3Storage(
            access_key="test",
            secret_key="secret",
            bucket_name="product-images",
            endpoint_url="https://example.supabase.co/storage/v1/s3",
            region_name="test-region",
            signature_version="s3v4",
            addressing_style="path",
        )
        url = storage.url("products/bottle.png")
        self.assertIn("/storage/v1/s3/product-images/products/bottle.png", url)
        self.assertIn("X-Amz-Signature=", url)


class UploadFailureTests(TestCase):
    def setUp(self):
        self.admin = User.objects.create_superuser("owner", "owner@example.com", "pass")
        self.client.force_login(self.admin)
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        settings = override_settings(MEDIA_ROOT=directory.name)
        settings.enable()
        self.addCleanup(settings.disable)

    def payload(self):
        image = io.BytesIO()
        Image.new("RGB", (4, 4), "red").save(image, format="PNG")
        return {
            "name": "Bottle",
            "price": "500",
            "cost_price": "200",
            "image": SimpleUploadedFile("bottle.png", image.getvalue(), "image/png"),
        }

    @override_settings(DEBUG=True)
    def test_local_permission_failure_shows_form_error_and_no_partial_product(self):
        with patch(
            "django.core.files.storage.FileSystemStorage._save",
            side_effect=PermissionError("private-path"),
        ):
            response = self.client.post("/operations/products/add/", self.payload())
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Product changes were not saved")
        self.assertNotContains(response, "private-path")
        self.assertFalse(Product.objects.exists())
        self.assertFalse(AuditEvent.objects.filter(action="product.created").exists())

    @override_settings(DEBUG=True)
    def test_provider_failure_on_edit_preserves_old_product(self):
        product = Product.objects.create(name="Original", price=500, cost_price=200)
        error = ClientError(
            {"Error": {"Code": "AccessDenied", "Message": "DO_NOT_EXPOSE_SECRET"}}, "PutObject"
        )
        with patch("django.core.files.storage.FileSystemStorage._save", side_effect=error):
            with self.assertLogs("store.upload_errors", level="ERROR") as logs:
                response = self.client.post(
                    f"/operations/products/{product.pk}/edit/", self.payload()
                )
        self.assertContains(response, "Product changes were not saved")
        self.assertNotContains(response, "DO_NOT_EXPOSE_SECRET")
        self.assertNotIn("DO_NOT_EXPOSE_SECRET", "\n".join(logs.output))
        product.refresh_from_db()
        self.assertEqual(product.name, "Original")
        self.assertFalse(product.image)

    @override_settings(DEBUG=False, MEDIA_STORAGE_BACKEND="local", SECURE_SSL_REDIRECT=False)
    def test_hosted_local_upload_is_blocked_but_text_only_product_allowed(self):
        response = self.client.post("/operations/products/add/", self.payload())
        self.assertContains(response, "Configure Supabase Storage first")
        self.assertFalse(Product.objects.exists())
        response = self.client.post(
            "/operations/products/add/", {"name": "No image", "price": "500", "cost_price": "200"}
        )
        self.assertEqual(response.status_code, 302)
        self.assertTrue(Product.objects.filter(name="No image").exists())

    @override_settings(DEBUG=True)
    def test_admin_storage_failure_has_safe_message_not_500(self):
        with patch(
            "django.core.files.storage.FileSystemStorage._save",
            side_effect=PermissionError("private-path"),
        ):
            response = self.client.post("/admin/store/product/add/", self.payload(), follow=True)
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Product changes were not saved")
        self.assertFalse(Product.objects.exists())
