import hashlib
import hmac
import json
from urllib.parse import urlparse

from django.conf import settings
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import ValidationError
from django.core.paginator import Paginator
from django.db import transaction
from django.db.models import Count, Sum
from django.http import HttpResponseBadRequest, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_POST

from .banks import get_banks, resolve_account
from .forms import BankDetailsForm, CheckoutForm, PickupForm, VendorApplicationForm
from .models import (
    Inventory,
    Order,
    PayoutBatch,
    Product,
    Vendor,
    Wallet,
    WalletTransaction,
)
from .payments import PaymentError, paystack
from .services import (
    close_order,
    collect_order,
    confirm_payment,
    issue_pickup_code,
    place_order,
)


def product_page(request):
    products = Product.objects.filter(is_active=True)
    return render(request, "store/product.html", {"products": products})


@login_required
def checkout_view(request):
    form = CheckoutForm(request.POST or None, initial={"product_id": request.GET.get("product")})
    if request.method == "POST" and form.is_valid():
        try:
            order = place_order(request.user, **form.cleaned_data)
            return redirect("order_detail", pk=order.pk)
        except Product.DoesNotExist:
            form.add_error(None, "This product is no longer available.")
        except ValidationError as exc:
            form.add_error(None, exc)
    return render(
        request,
        "store/form.html",
        {
            "form": form,
            "title": "Find your pickup location",
            "intro": "Enter your coordinates or use your device location. We reserve one unit at the nearest available approved vendor. Review the location before paying.",
            "button": "Find nearest vendor",
            "geolocation": True,
        },
    )


@login_required
def order_detail(request, pk):
    order = get_object_or_404(
        Order.objects.select_related("vendor", "product"), pk=pk, buyer=request.user
    )
    return render(request, "store/order_detail.html", {"order": order})


@login_required
@require_POST
def start_payment(request, pk):
    with transaction.atomic():
        order = get_object_or_404(
            Order.objects.select_for_update(), pk=pk, buyer=request.user, status="pending"
        )
        order.payment_started_at = timezone.now()
        order.save(update_fields=["payment_started_at"])
    try:
        data = paystack(
            "POST",
            "transaction/initialize",
            json={
                "email": request.user.email,
                "amount": int(order.price_paid * 100),
                "currency": "NGN",
                "reference": order.paystack_reference,
                "callback_url": settings.PUBLIC_BASE_URL + "/payment/callback/",
            },
        )
        url = data.get("authorization_url", "")
        if not isinstance(url, str):
            raise PaymentError("Invalid payment redirect. Contact support.")
        parsed = urlparse(url)
        if parsed.scheme != "https" or parsed.hostname != "checkout.paystack.com":
            raise PaymentError("Invalid payment redirect. Contact support.")
        return redirect(url)
    except PaymentError as exc:
        messages.error(request, str(exc))
        return redirect("order_detail", pk=pk)


@login_required
def payment_callback(request):
    reference = request.GET.get("reference", "")
    order = get_object_or_404(Order, paystack_reference=reference, buyer=request.user)
    try:
        confirm_payment(reference, paystack("GET", f"transaction/verify/{reference}"))
        messages.success(
            request, "Payment confirmed. Generate your pickup code below when ready to collect."
        )
    except (PaymentError, ValidationError) as exc:
        messages.error(
            request, "; ".join(exc.messages) if isinstance(exc, ValidationError) else str(exc)
        )
    return redirect("order_detail", pk=order.pk)


@csrf_exempt
@require_POST
def payment_webhook(request):
    if not settings.PAYSTACK_SECRET_KEY:
        return HttpResponseBadRequest("Not configured")
    signature = hmac.new(
        settings.PAYSTACK_SECRET_KEY.encode(), request.body, hashlib.sha512
    ).hexdigest()
    if not hmac.compare_digest(signature, request.headers.get("x-paystack-signature", "")):
        return HttpResponseBadRequest("Invalid signature")
    try:
        event = json.loads(request.body)
        if event.get("event") == "charge.success":
            data = event["data"]
            confirm_payment(data["reference"], data)
        # Transfers are reconciled via provider verification, not unverified state mutations.
    except (ValueError, TypeError, KeyError, AttributeError, ValidationError, Order.DoesNotExist):
        return HttpResponseBadRequest("Invalid event or order needs reconciliation")
    return JsonResponse({"received": True})


@login_required
@require_POST
def pickup_code(request, pk):
    get_object_or_404(Order, pk=pk, buyer=request.user, status="paid")
    try:
        code = issue_pickup_code(pk, request.user)
    except Order.DoesNotExist:
        messages.info(request, "This order is no longer awaiting collection.")
        return redirect("order_detail", pk=pk)
    order = Order.objects.select_related("vendor", "product").get(pk=pk)
    response = render(request, "store/order_detail.html", {"order": order, "pickup_code": code})
    response["Cache-Control"] = "no-store"
    return response


@login_required
@require_POST
def cancel_order(request, pk):
    with transaction.atomic():
        order = get_object_or_404(Order.objects.select_for_update(), pk=pk, buyer=request.user)
        if order.status == "pending" and not order.payment_started_at:
            close_order(order.pk, request.user)
            messages.success(request, "Order cancelled and stock released.")
        else:
            messages.info(
                request,
                "Payment may have started. Contact support: we must verify provider status before cancelling.",
            )
    return redirect("order_detail", pk=pk)


@login_required
def dashboard(request):
    wallet, _ = Wallet.objects.get_or_create(user=request.user)
    return render(
        request,
        "store/dashboard.html",
        {
            "orders": Paginator(
                Order.objects.filter(buyer=request.user)
                .select_related("product", "vendor")
                .order_by("-created_at"),
                15,
            ).get_page(request.GET.get("orders")),
            "transactions": Paginator(
                WalletTransaction.objects.filter(user=request.user).order_by("-created_at"), 20
            ).get_page(request.GET.get("page")),
            "wallet": wallet,
            "referral_link": settings.PUBLIC_BASE_URL
            + f"/accounts/signup/?ref={request.user.referral_code}",
            "referral_count": request.user.referrals.count(),
            "payouts": request.user.payouts.order_by("-created_at")[:10],
        },
    )


@login_required
def bank_details(request):
    banks = get_banks()
    user = request.user
    form = BankDetailsForm(
        request.POST or None,
        banks=banks,
        initial={"bank_code": user.bank_code, "account_number": user.account_number},
    )
    if request.method == "POST" and form.is_valid():
        code, number = form.cleaned_data["bank_code"], form.cleaned_data["account_number"]
        if settings.VERIFY_BANK_ACCOUNTS:
            name, error = resolve_account(number, code)
        elif settings.DEBUG:
            name, error = user.get_full_name() or user.username, None
        else:
            name, error = None, "Bank verification must be enabled in production."
        if error:
            form.add_error("account_number", error)
        else:
            user.bank_code, user.account_number, user.account_name = code, number, name
            user.bank_name = dict(form.fields["bank_code"].choices)[code]
            user.save(update_fields=["bank_code", "bank_name", "account_number", "account_name"])
            messages.success(
                request,
                "Payout account saved. Existing payout batches retain their original bank details.",
            )
            return redirect("dashboard")
    return render(
        request,
        "store/form.html",
        {
            "form": form,
            "title": "Your payout account",
            "button": "Verify and save",
            "intro": "Bank list unavailable. Please try later."
            if not banks
            else "We verify your bank account with Paystack before saving.",
        },
    )


@login_required
def vendor_apply(request):
    if Vendor.objects.filter(user=request.user).exists():
        return redirect("vendor_dashboard")
    form = VendorApplicationForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        vendor = form.save(commit=False)
        vendor.user = request.user
        vendor.save()
        messages.success(
            request,
            "Application received. Our team will review your location before allocating stock.",
        )
        return redirect("vendor_dashboard")
    return render(
        request,
        "store/form.html",
        {
            "form": form,
            "title": "Become a pickup partner",
            "button": "Submit application",
            "intro": "Earn commission on every collected order. Supply your physical pickup location for automatic matching.",
            "geolocation": True,
        },
    )


@login_required
def vendor_dashboard(request):
    vendor = Vendor.objects.filter(user=request.user).first()
    if not vendor:
        messages.info(request, "Apply to become a pickup partner to open your workspace.")
        return redirect("vendor_apply")
    form = PickupForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        try:
            collect_order(form.cleaned_data["order_id"], vendor, form.cleaned_data["code"])
            messages.success(request, "Collection confirmed. Rewards are now on hold for 5 days.")
            return redirect("vendor_dashboard")
        except Order.DoesNotExist:
            form.add_error(None, "No assigned order found.")
        except ValidationError as exc:
            form.add_error(None, exc)
    orders = (
        Order.objects.filter(vendor=vendor, status__in=["paid", "delivered"])
        .select_related("product")
        .order_by("-created_at")
    )
    return render(
        request,
        "store/vendor_dashboard.html",
        {
            "vendor": vendor,
            "form": form,
            "inventory": Inventory.objects.filter(vendor=vendor).select_related("product"),
            "orders": Paginator(orders, 20).get_page(request.GET.get("page")),
        },
    )


@login_required
def analytics(request):
    from django.core.exceptions import PermissionDenied

    if (
        not request.user.is_active
        or not request.user.is_staff
        or not request.user.has_perm("store.view_order")
    ):
        raise PermissionDenied
    delivered = Order.objects.filter(status="delivered")
    totals = delivered.aggregate(
        revenue=Sum("price_paid"),
        production=Sum("production_cost"),
        profit=Sum("company_profit"),
        buyer=Sum("buyer_reward"),
        vendor=Sum("vendor_reward"),
        referral=Sum("referral_reward"),
    )
    return render(
        request,
        "store/analytics.html",
        {
            "totals": totals,
            "order_count": delivered.count(),
            "vendors": Vendor.objects.values("status").annotate(count=Count("id")),
            "pending_orders": Order.objects.filter(status="pending").count(),
            "pending_payouts": PayoutBatch.objects.filter(
                status__in=["pending", "approved", "preparing"]
            ).count(),
            "top_vendors": delivered.values("vendor__business_name")
            .annotate(count=Count("id"), revenue=Sum("price_paid"))
            .order_by("-revenue")[:10],
        },
    )


def health(request):
    from django.db import connection

    with connection.cursor() as cursor:
        cursor.execute("SELECT 1")
    return JsonResponse({"status": "ok"})


def how_it_works(request):
    return render(request, "store/how_it_works.html", {"support_email": settings.SUPPORT_EMAIL})
