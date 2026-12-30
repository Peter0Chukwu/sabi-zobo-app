"""Build media storage configuration without opening network connections."""

from urllib.parse import urlparse

from django.core.exceptions import ImproperlyConfigured


def media_storage(config):
    backend = config("MEDIA_STORAGE_BACKEND", default="local")
    if backend == "local":
        return {"BACKEND": "django.core.files.storage.FileSystemStorage"}
    if backend != "supabase":
        raise ImproperlyConfigured("MEDIA_STORAGE_BACKEND must be local or supabase.")
    names = [
        "SUPABASE_STORAGE_ENDPOINT",
        "SUPABASE_STORAGE_REGION",
        "SUPABASE_STORAGE_ACCESS_KEY_ID",
        "SUPABASE_STORAGE_SECRET_ACCESS_KEY",
        "SUPABASE_STORAGE_BUCKET",
    ]
    values = {name: config(name, default="").strip() for name in names}
    if not all(values.values()):
        raise ImproperlyConfigured(
            "Supabase media storage requires all SUPABASE_STORAGE_* settings. See docs/IMAGE_STORAGE.md."
        )
    endpoint = urlparse(values["SUPABASE_STORAGE_ENDPOINT"])
    if (
        endpoint.scheme != "https"
        or not endpoint.hostname
        or endpoint.username
        or endpoint.password
        or endpoint.query
        or endpoint.fragment
        or endpoint.path.rstrip("/") != "/storage/v1/s3"
    ):
        raise ImproperlyConfigured(
            "SUPABASE_STORAGE_ENDPOINT must be the HTTPS S3 endpoint ending in /storage/v1/s3."
        )
    return {
        "BACKEND": "storages.backends.s3.S3Storage",
        "OPTIONS": {
            "endpoint_url": values["SUPABASE_STORAGE_ENDPOINT"].rstrip("/"),
            "region_name": values["SUPABASE_STORAGE_REGION"],
            "access_key": values["SUPABASE_STORAGE_ACCESS_KEY_ID"],
            "secret_key": values["SUPABASE_STORAGE_SECRET_ACCESS_KEY"],
            "bucket_name": values["SUPABASE_STORAGE_BUCKET"],
            "signature_version": "s3v4",
            "addressing_style": "path",
            "default_acl": None,
            "file_overwrite": False,
            # Short-lived signed read URLs also support private buckets.
            "querystring_auth": True,
            "querystring_expire": 3600,
            "object_parameters": {"CacheControl": "max-age=3600"},
        },
    }
