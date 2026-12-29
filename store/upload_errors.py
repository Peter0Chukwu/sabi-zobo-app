"""Safe diagnostics: never echo provider response bodies, keys or signed URLs."""

import logging

from botocore.exceptions import BotoCoreError, ClientError

UPLOAD_ERRORS = (OSError, BotoCoreError, ClientError)
logger = logging.getLogger(__name__)


def report_upload_failure(exc):
    code = "unavailable"
    if isinstance(exc, ClientError):
        # Only known diagnostic codes; arbitrary provider text is not trusted.
        candidate = exc.response.get("Error", {}).get("Code")
        if candidate in (
            "AccessDenied",
            "NoSuchBucket",
            "InvalidAccessKeyId",
            "SignatureDoesNotMatch",
            "RequestTimeout",
            "SlowDown",
        ):
            code = candidate
    logger.error(
        "Product image upload failed: type=%s code=%s. Check media configuration.",
        type(exc).__name__,
        code,
    )
