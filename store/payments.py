import requests
from django.conf import settings


class PaymentError(Exception):
    pass


def paystack(method, path, **kwargs):
    if not settings.PAYSTACK_SECRET_KEY:
        raise PaymentError("Online payments are not configured yet. Please contact the store.")
    try:
        response = requests.request(
            method,
            f"https://api.paystack.co/{path}",
            headers={"Authorization": f"Bearer {settings.PAYSTACK_SECRET_KEY}"},
            timeout=(5, 25),
            **kwargs,
        )
        response.raise_for_status()
        result = response.json()
        if (
            not isinstance(result, dict)
            or not result.get("status")
            or not isinstance(result.get("data"), dict)
        ):
            raise PaymentError(
                "The payment provider could not complete this request. Please try again later."
            )
        return result["data"]
    except (requests.RequestException, ValueError) as exc:
        raise PaymentError(
            "Payment provider unavailable. Check your order before trying again."
        ) from exc
