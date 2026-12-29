import os

os.environ.setdefault("DEBUG", "True")
os.environ.setdefault("DB_ENGINE", "sqlite")
from .settings import *  # noqa

PASSWORD_HASHERS = ["django.contrib.auth.hashers.MD5PasswordHasher"]
STORAGES = {
    "default": {"BACKEND": "django.core.files.storage.FileSystemStorage"},
    "staticfiles": {"BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage"},
}
PAYSTACK_SECRET_KEY = "test-secret"
PUBLIC_BASE_URL = "http://testserver"
MEDIA_STORAGE_BACKEND = "local"
