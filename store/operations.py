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
