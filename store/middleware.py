"""DB-backed fixed-window rate limits, shared across application replicas.

No client-controlled forwarding headers are trusted. Login is limited by account
and sensitive authenticated operations by user. Use ingress IP limits as well.
"""

import hashlib
import time

from django.db import transaction
from django.http import HttpResponse

from .models import RequestLimit


class RateLimitMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        if request.method == "POST":
            scope = None
            limit = 30
            if request.path == "/accounts/login/":
                scope = "login:" + request.POST.get("username", "").strip().lower()
                limit = 15
            elif request.path == "/accounts/password-reset/":
                scope = "reset:" + request.POST.get("email", "").strip().lower()
                limit = 5
            elif request.path == "/accounts/signup/":
                scope = "signup:" + request.META.get("REMOTE_ADDR", "")
                limit = 20
            elif request.user.is_authenticated and not request.path.startswith("/admin/"):
                scope = f"user:{request.user.pk}"
                limit = 60
            if scope:
                key = hashlib.sha256(scope.encode()).hexdigest()
                window = int(time.time()) // 600
                with transaction.atomic():
                    row, _ = RequestLimit.objects.get_or_create(key=key)
                    row = RequestLimit.objects.select_for_update().get(pk=row.pk)
                    if row.window != window:
                        row.window, row.count = window, 0
                    row.count += 1
                    row.save(update_fields=["window", "count"])
                    blocked = row.count > limit
                if blocked:
                    response = HttpResponse(
                        "Too many attempts. Please try again in 10 minutes.", status=429
                    )
                    response["Retry-After"] = "600"
                    return response
        return self.get_response(request)
