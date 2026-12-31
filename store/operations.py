"""Branded staff workspace. Every section enforces Django model permissions."""

from functools import wraps

from django.contrib import messages
from django.contrib.auth import get_user_model
from django.core.exceptions import PermissionDenied
from django.core.paginator import Paginator
from django.db import transaction
from django.db.models import Q
from django.shortcuts import get_object_or_404, redirect, render

from .admin import ProductAdminForm
from .models import AuditEvent, Inventory, Order, PayoutBatch, Product, Vendor, WalletTransaction
from .upload_errors import UPLOAD_ERRORS, report_upload_failure


def operator_required(permission):
    def decorate(view):
        @wraps(view)
        def wrapped(request, *args, **kwargs):
            if not request.user.is_authenticated:
                return redirect("login")
            if (
                not request.user.is_active
                or not request.user.is_staff
                or not request.user.has_perm(permission)
            ):
                raise PermissionDenied
            return view(request, *args, **kwargs)

        return wrapped

    return decorate


@operator_required("store.view_product")
def products(request):
    query = request.GET.get("q", "").strip()
    items = Product.objects.all().order_by("-created_at")
    if query:
        items = items.filter(Q(name__icontains=query) | Q(description__icontains=query))
    return render(
        request,
        "store/operations/products.html",
        {"products": Paginator(items, 20).get_page(request.GET.get("page")), "query": query},
    )


def product_edit(request, pk=None):
    permission = "store.change_product" if pk else "store.add_product"
    return operator_required(permission)(_product_edit)(request, pk)


def _product_edit(request, pk):
    product = get_object_or_404(Product, pk=pk) if pk else None
    form = ProductAdminForm(
        request.POST if request.method == "POST" else None,
        request.FILES if request.method == "POST" else None,
        instance=product,
    )
    if request.method == "POST" and form.is_valid():
        try:
            with transaction.atomic():
                product = form.save()
                AuditEvent.objects.create(
                    actor=request.user,
                    action="product.updated" if pk else "product.created",
                    detail=f"Product {product.pk}; published={product.is_active}",
                )
        except UPLOAD_ERRORS as exc:
            if not request.FILES.get("image"):
                raise
            report_upload_failure(exc)
            form.add_error(
                "image",
                "Image storage could not save the upload. Product changes were not saved. "
                "Check storage configuration and reselect the image before retrying.",
            )
        else:
            messages.success(request, "Product saved. Existing order rewards are unchanged.")
            return redirect("operations_products")
    return render(request, "store/operations/product_form.html", {"form": form, "product": product})


SECTIONS = {
    "vendors": (
        Vendor,
        "store.view_vendor",
        ["business_name", "city", "phone", "status"],
        "business_name",
    ),
    "inventory": (
        Inventory,
        "store.view_inventory",
        ["vendor", "product", "quantity"],
        "product__name",
    ),
    "orders": (
        Order,
        "store.view_order",
        ["id", "buyer", "product", "vendor", "price_paid", "status"],
        "buyer__username",
    ),
    "customers": (
        get_user_model(),
        "accounts.view_user",
        ["username", "email", "is_active", "date_joined"],
        "username",
    ),
    "payouts": (
        PayoutBatch,
        "store.view_payoutbatch",
        ["id", "user", "gross_amount", "commission_deducted", "net_amount", "status"],
        "user__username",
    ),
    "rewards": (
        WalletTransaction,
        "store.view_wallettransaction",
        ["id", "user", "type", "amount", "status"],
        "user__username",
    ),
    "activity": (
        AuditEvent,
        "store.view_auditevent",
        ["created_at", "actor", "action", "detail"],
        "detail",
    ),
}


def records(request, section):
    if section == "payouts":
        return redirect("operations_payouts")
    if section == "orders":
        return redirect("operations_orders")
    if section == "customers":
        return redirect("operations_customers")
    if section == "vendors":
        return redirect("operations_vendors")
    if section == "inventory":
        return redirect("operations_inventory")
    if section not in SECTIONS:
        from django.http import Http404

        raise Http404
    model, permission, fields, search = SECTIONS[section]

    @operator_required(permission)
    def show(request):
        query = request.GET.get("q", "").strip()
        items = model.objects.all().order_by("-pk")
        if query:
            items = items.filter(**{f"{search}__icontains": query})
        if section == "inventory":
            items = items.select_related("vendor", "product")
        elif section == "orders":
            items = items.select_related("buyer", "product", "vendor")
        elif section in ("payouts", "rewards", "vendors"):
            items = items.select_related("user")
        elif section == "activity":
            items = items.select_related("actor")
        page = Paginator(items, 25).get_page(request.GET.get("page"))
        rows = [[getattr(obj, field) for field in fields] for obj in page]
        return render(
            request,
            "store/operations/records.html",
            {
                "section": section,
                "query": query,
                "headings": [field.replace("_", " ").title() for field in fields],
                "rows": rows,
                "page": page,
            },
        )

    return show(request)


@operator_required("store.view_vendor")
def vendor_list(request):
    query = request.GET.get("q", "").strip()
    status = request.GET.get("status", "")
    vendors = Vendor.objects.select_related("user").order_by("-created_at")
    if query:
        vendors = vendors.filter(
            Q(business_name__icontains=query)
            | Q(city__icontains=query)
            | Q(user__username__icontains=query)
        )
    if status in dict(Vendor.STATUS_CHOICES):
        vendors = vendors.filter(status=status)
    return render(
        request,
        "store/operations/vendors.html",
        {
            "vendors": Paginator(vendors, 20).get_page(request.GET.get("page")),
            "query": query,
            "status": status,
            "statuses": Vendor.STATUS_CHOICES,
        },
    )


@operator_required("store.view_vendor")
def vendor_detail(request, pk):
    from django.core.exceptions import ValidationError

    from .forms import VendorStatusForm
    from .vendor_management import change_vendor_status

    vendor = get_object_or_404(Vendor.objects.select_related("user"), pk=pk)
    if request.method == "POST" and not request.user.has_perm("store.change_vendor"):
        raise PermissionDenied
    form = VendorStatusForm(
        request.POST if request.method == "POST" else None,
        initial={
            "expected_status": vendor.status,
            "status": "approved" if vendor.status != "approved" else "suspended",
        },
    )
    if request.method == "POST" and form.is_valid():
        try:
            change_vendor_status(request.user, pk, **form.cleaned_data)
        except ValidationError as exc:
            form.add_error(None, exc)
        else:
            messages.success(
                request, "Vendor status updated. Existing paid orders are not reassigned."
            )
            return redirect("operations_vendor_detail", pk=pk)
    return render(
        request,
        "store/operations/vendor_detail.html",
        {
            "vendor": vendor,
            "form": form,
            "inventory": Inventory.objects.filter(vendor=vendor).select_related("product"),
            "paid_orders": Order.objects.filter(vendor=vendor, status="paid").count(),
        },
    )


@operator_required("store.view_inventory")
def inventory_list(request):
    query = request.GET.get("q", "").strip()
    items = Inventory.objects.select_related("vendor", "product").order_by(
        "vendor__business_name", "product__name"
    )
    if query:
        items = items.filter(
            Q(vendor__business_name__icontains=query) | Q(product__name__icontains=query)
        )
    return render(
        request,
        "store/operations/inventory.html",
        {"inventory": Paginator(items, 25).get_page(request.GET.get("page")), "query": query},
    )


@operator_required("store.change_inventory")
def inventory_adjust(request, pk):
    from django.core.exceptions import ValidationError

    from .forms import InventoryAdjustmentForm
    from .vendor_management import adjust_inventory

    stock = get_object_or_404(Inventory.objects.select_related("vendor", "product"), pk=pk)
    form = InventoryAdjustmentForm(
        request.POST if request.method == "POST" else None,
        initial={"expected_quantity": stock.quantity},
    )
    if request.method == "POST" and form.is_valid():
        try:
            adjust_inventory(request.user, stock.vendor_id, stock.product_id, **form.cleaned_data)
        except ValidationError as exc:
            form.add_error(None, exc)
        else:
            messages.success(request, "Stock adjustment recorded.")
            return redirect("operations_inventory")
    return render(
        request,
        "store/operations/stock_form.html",
        {"form": form, "title": "Adjust available stock", "stock": stock},
    )


@operator_required("store.add_inventory")
@operator_required("store.change_inventory")
def inventory_allocate(request):
    from django.core.exceptions import ValidationError

    from .forms import StockAllocationForm
    from .vendor_management import adjust_inventory

    form = StockAllocationForm(request.POST if request.method == "POST" else None)
    if request.method == "POST" and form.is_valid():
        data = form.cleaned_data
        try:
            adjust_inventory(
                request.user,
                data["vendor"].pk,
                data["product"].pk,
                data["quantity"],
                data["reason"],
                submission_id=data["submission_id"],
            )
        except ValidationError as exc:
            form.add_error(None, exc)
        else:
            messages.success(
                request, "Stock received and allocated. Available units have been increased."
            )
            return redirect("operations_inventory")
    return render(
        request,
        "store/operations/stock_form.html",
        {"form": form, "title": "Allocate received stock"},
    )


@operator_required("store.view_order")
def order_list(request):
    query = request.GET.get("q", "").strip()
    status = request.GET.get("status", "")
    items = Order.objects.select_related("buyer", "product", "vendor").order_by("-created_at")
    if query:
        conditions = (
            Q(buyer__username__icontains=query)
            | Q(paystack_reference__icontains=query)
            | Q(product__name__icontains=query)
        )
        if query.isdigit():
            conditions |= Q(pk=int(query))
        items = items.filter(conditions)
    if status in dict(Order.STATUS_CHOICES):
        items = items.filter(status=status)
    return render(
        request,
        "store/operations/orders.html",
        {
            "orders": Paginator(items, 25).get_page(request.GET.get("page")),
            "query": query,
            "status": status,
            "statuses": Order.STATUS_CHOICES,
        },
    )


@operator_required("store.view_order")
def order_review(request, pk):
    from django.core.exceptions import ValidationError

    from .forms import OrderManagementForm
    from .order_management import manage_order

    order = get_object_or_404(
        Order.objects.select_related("buyer", "product", "vendor", "referrer"), pk=pk
    )
    if request.method == "POST" and not request.user.has_perm("store.change_order"):
        raise PermissionDenied
    form = OrderManagementForm(
        request.POST if request.method == "POST" else None,
        initial={"expected_status": order.status},
    )
    if request.method == "POST" and form.is_valid():
        try:
            manage_order(request.user, pk, **form.cleaned_data)
        except ValidationError as exc:
            form.add_error(None, exc)
        else:
            messages.success(
                request, "Order record updated. No provider refund was sent by this action."
            )
            return redirect("operations_order_review", pk=pk)
    return render(
        request,
        "store/operations/order_review.html",
        {
            "order": order,
            "form": form,
            "rewards": WalletTransaction.objects.filter(order=order)
            .select_related("user")
            .order_by("pk"),
        },
    )


@operator_required("accounts.view_user")
def customer_list(request):
    query = request.GET.get("q", "").strip()
    users = (
        get_user_model().objects.filter(is_staff=False, is_superuser=False).order_by("-date_joined")
    )
    if query:
        users = users.filter(Q(username__icontains=query) | Q(email__icontains=query))
    return render(
        request,
        "store/operations/customers.html",
        {"customers": Paginator(users, 25).get_page(request.GET.get("page")), "query": query},
    )


@operator_required("accounts.view_user")
def customer_review(request, pk):
    from django.core.exceptions import ValidationError

    from .forms import CustomerAccessForm
    from .order_management import change_customer_access

    user = get_object_or_404(get_user_model(), pk=pk, is_staff=False, is_superuser=False)
    if request.method == "POST" and not request.user.has_perm("accounts.change_user"):
        raise PermissionDenied
    form = CustomerAccessForm(
        request.POST if request.method == "POST" else None,
        initial={
            "expected_active": "yes" if user.is_active else "no",
            "active": "no" if user.is_active else "yes",
        },
    )
    if request.method == "POST" and form.is_valid():
        try:
            change_customer_access(request.user, user.pk, **form.cleaned_data)
        except ValidationError as exc:
            form.add_error(None, exc)
        else:
            messages.success(
                request,
                "Account access updated. Existing orders and financial records were retained.",
            )
            return redirect("operations_customer_review", pk=pk)
    return render(
        request,
        "store/operations/customer_review.html",
        {
            "customer": user,
            "form": form,
            "referral_count": user.referrals.count(),
            "orders": Paginator(
                user.orders.select_related("product").order_by("-created_at"), 15
            ).get_page(request.GET.get("page")),
        },
    )


@operator_required("store.view_payoutbatch")
def payout_list(request):
    query = request.GET.get("q", "").strip()
    status = request.GET.get("status", "")
    items = PayoutBatch.objects.select_related("user").order_by("-created_at")
    if query:
        filters = Q(user__username__icontains=query)
        if query.isdigit():
            filters |= Q(pk=int(query))
        items = items.filter(filters)
    statuses = ["pending", "preparing", "approved", "paid", "failed", "rejected"]
    if status in statuses:
        items = items.filter(status=status)
    return render(
        request,
        "store/operations/payouts.html",
        {
            "payouts": Paginator(items, 25).get_page(request.GET.get("page")),
            "query": query,
            "status": status,
            "statuses": statuses,
        },
    )


@operator_required("store.view_payoutbatch")
def payout_review(request, pk):
    from django.conf import settings
    from django.core.exceptions import ValidationError

    from .finance_management import review_payout
    from .forms import PayoutReviewForm
    from .payouts import payout_reference

    batch = get_object_or_404(PayoutBatch.objects.select_related("user"), pk=pk)
    if request.method == "POST" and not request.user.has_perm("store.change_payoutbatch"):
        raise PermissionDenied
    form = PayoutReviewForm(
        request.POST if request.method == "POST" else None,
        initial={
            "expected_status": batch.status,
            "action": "check" if batch.status == "approved" else "send",
        },
    )
    if request.method == "POST" and form.is_valid():
        try:
            outcome = review_payout(request.user, pk, **form.cleaned_data)
        except ValidationError as exc:
            form.add_error(None, exc)
        else:
            messages.info(request, outcome)
            return redirect("operations_payout_review", pk=pk)
    key = getattr(settings, "PAYSTACK_SECRET_KEY", "")
    mode = (
        "Test"
        if key.startswith("sk_test_")
        else (
            "LIVE — transfers use real money"
            if key.startswith("sk_live_")
            else "Not configured / unrecognized"
        )
    )
    return render(
        request,
        "store/operations/payout_review.html",
        {
            "batch": batch,
            "form": form,
            "reference": payout_reference(batch),
            "bank_tail": batch.account_number[-4:] if batch.account_number else "Missing",
            "mode": mode,
            "credits": WalletTransaction.objects.filter(payout=batch)
            .select_related("user")
            .order_by("pk"),
        },
    )
