"""Bank lookup/verification with bounded requests and defensive response parsing."""

import requests
from django.conf import settings
from django.core.cache import cache

BASE = "https://api.paystack.co"
CACHE_KEY = "paystack_banks_ng"


def _headers():
    return {"Authorization": f"Bearer {settings.PAYSTACK_SECRET_KEY}"}


def get_banks():
    banks = cache.get(CACHE_KEY)
    if banks is not None:
        return banks
    if not settings.PAYSTACK_SECRET_KEY:
        return []
    try:
        response = requests.get(
            f"{BASE}/bank",
            headers=_headers(),
            params={"country": "nigeria", "currency": "NGN", "perPage": 200},
            timeout=(5, 20),
        )
        response.raise_for_status()
        data = response.json()
        if (
            not isinstance(data, dict)
            or not data.get("status")
            or not isinstance(data.get("data"), list)
        ):
            return []
        banks = sorted(
            [
                {"name": b["name"], "code": b["code"]}
                for b in data["data"]
                if isinstance(b, dict)
                and b.get("active", True)
                and isinstance(b.get("name"), str)
                and isinstance(b.get("code"), str)
            ],
            key=lambda b: b["name"],
        )
    except (requests.RequestException, ValueError):
        return []
    cache.set(CACHE_KEY, banks, 86400)
    return banks


def resolve_account(account_number, bank_code):
    try:
        response = requests.get(
            f"{BASE}/bank/resolve",
            headers=_headers(),
            params={"account_number": account_number, "bank_code": bank_code},
            timeout=(5, 20),
        )
        response.raise_for_status()
        data = response.json()
        if isinstance(data, dict) and data.get("status") and isinstance(data.get("data"), dict):
            name = data["data"].get("account_name")
            if isinstance(name, str) and name.strip():
                return name.strip(), None
    except (requests.RequestException, ValueError):
        pass
    return None, "Could not verify this bank account. Check the details or try again later."
