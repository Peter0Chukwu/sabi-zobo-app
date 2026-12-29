from django import forms
from django.conf import settings
from django.contrib import admin, messages
from django.core.exceptions import ValidationError
from django.shortcuts import redirect
from django.template.loader import render_to_string
from django.utils.safestring import mark_safe

from .models import (
    AuditEvent,
    Inventory,
    Order,
    PayoutBatch,
    Product,
    Vendor,
    Wallet,
    WalletTransaction,
)
from .payouts import check_status, reject_payout, send_payout
from .services import close_order
from .upload_errors import UPLOAD_ERRORS, report_upload_failure

admin.site.site_header = "Sabi Zobo · Operations"
admin.site.site_title = "Sabi Zobo"
admin.site.index_title = "Store, partners & finance"


class ReadOnlyAdmin(admin.ModelAdmin):
    def get_readonly_fields(self, request, obj=None):
        return [f.name for f in self.model._meta.fields]

    def has_add_permission(self, request):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


class ProductAdminForm(forms.ModelForm):
    class Meta:
        model = Product
        fields = ["name", "description", "image", "price", "cost_price", "is_active"]

    def clean_image(self):
        image = self.cleaned_data.get("image")
        if (
            self.files.get("image")
            and not settings.DEBUG
            and settings.MEDIA_STORAGE_BACKEND == "local"
        ):
            raise forms.ValidationError(
                "Image uploads are not configured for this hosted site. Configure Supabase Storage first, "
                "or remove the image to save the product without one."
            )
        if (
            image
            and getattr(image, "image", None)
            and image.image.format not in ("JPEG", "PNG", "WEBP")
        ):
            raise forms.ValidationError("Use a JPEG, PNG or WebP image.")
        return image


@admin.register(Product)
class ProductAdmin(admin.ModelAdmin):
    def changeform_view(self, request, object_id=None, form_url="", extra_context=None):
        try:
            return super().changeform_view(request, object_id, form_url, extra_context)
        except UPLOAD_ERRORS as exc:
            if not request.FILES.get("image"):
                raise
            report_upload_failure(exc)
            self.message_user(
                request,
                "Image storage could not save the upload. Product changes were not saved. "
                "Check storage configuration and reselect the image before retrying.",
                level=messages.ERROR,
            )
            return redirect(request.path)

    list_display = ["name", "price", "cost_price", "is_active"]
    form = ProductAdminForm
    readonly_fields = ["reward_breakdown"]
    fields = [
        "name",
        "description",
        "image",
        "cost_price",
        "price",
        "reward_breakdown",
        "is_active",
    ]

    @admin.display(description="Automatically calculated rewards")
    def reward_breakdown(self, obj):
        return mark_safe(render_to_string("admin/store/product/reward_breakdown.html"))

    class Media:
        js = ["store/product-rewards.js"]

    list_filter = ["is_active"]
    search_fields = ["name"]


@admin.action(description="Approve selected vendor applications")
def approve_vendors(modeladmin, request, queryset):
    for vendor in queryset.exclude(status="approved"):
        vendor.status = "approved"
        vendor.save(update_fields=["status"])
        AuditEvent.objects.create(
            actor=request.user, action="vendor.approved", detail=f"Vendor {vendor.pk}"
        )


@admin.action(description="Suspend selected vendors (existing paid pickups need support)")
def suspend_vendors(modeladmin, request, queryset):
    for vendor in queryset:
        vendor.status = "suspended"
        vendor.save(update_fields=["status"])
        AuditEvent.objects.create(
            actor=request.user, action="vendor.suspended", detail=f"Vendor {vendor.pk}"
        )


@admin.register(Vendor)
class VendorAdmin(admin.ModelAdmin):
    list_display = ["business_name", "user", "city", "phone", "status"]
    list_filter = ["status", "city"]
    search_fields = ["business_name", "user__username", "city"]
    readonly_fields = ["status", "created_at"]
    actions = [approve_vendors, suspend_vendors]


@admin.register(Inventory)
class InventoryAdmin(admin.ModelAdmin):
    list_display = ["vendor", "product", "quantity"]
    list_filter = ["product", "vendor__city"]
    search_fields = ["vendor__business_name", "product__name"]

    def get_readonly_fields(self, request, obj=None):
        return ["vendor", "product"] if obj else []

    def save_model(self, request, obj, form, change):
        # Serialize stock adjustments with reservations; admin saves must not lose concurrent sales.
        from django.core.exceptions import PermissionDenied
        from django.db import transaction

        with transaction.atomic():
            if change:
                current = Inventory.objects.select_for_update().get(pk=obj.pk)
                if current.quantity != form.initial["quantity"]:
                    raise PermissionDenied("Stock changed during editing. Reload and retry.")
            super().save_model(request, obj, form, change)
            AuditEvent.objects.create(
                actor=request.user,
                action="inventory.updated",
                detail=f"Inventory {obj.pk}; unreserved quantity {obj.quantity}",
            )


@admin.action(description="Record externally confirmed refund (no provider refund is sent)")
def record_refund(modeladmin, request, queryset):
    for order in queryset:
        try:
            close_order(order.pk, request.user, refunded=True)
            modeladmin.message_user(request, f"Order {order.pk}: refund recorded.")
        except ValidationError as exc:
            modeladmin.message_user(request, "; ".join(exc.messages), level=messages.ERROR)


@admin.action(description="Cancel unpaid order ONLY after verifying no payment at Paystack")
def cancel_unpaid(modeladmin, request, queryset):
    from .payments import PaymentError, paystack

    # Provider ambiguity must never release stock. Manual reconciliation is required if verification fails.
    for order in queryset.filter(status="pending"):
        try:
            data = paystack("GET", f"transaction/verify/{order.paystack_reference}")
            if data.get("status") not in ("failed", "abandoned"):
                modeladmin.message_user(
                    request,
                    f"Order {order.pk}: not confirmed unpaid; retained.",
                    level=messages.WARNING,
                )
                continue
            close_order(order.pk, request.user)
        except (PaymentError, ValidationError):
            modeladmin.message_user(
                request,
                f"Order {order.pk}: retained; verify and reconcile with provider.",
                level=messages.WARNING,
            )


@admin.register(Order)
class OrderAdmin(ReadOnlyAdmin):
    list_display = ["id", "buyer", "product", "vendor", "price_paid", "status", "created_at"]
    list_filter = ["status", "vendor", "created_at"]
    search_fields = ["buyer__username", "paystack_reference"]
    actions = [record_refund, cancel_unpaid]
    exclude = ["pickup_code_hash"]

    def get_readonly_fields(self, request, obj=None):
        return [f.name for f in self.model._meta.fields if f.name != "pickup_code_hash"]


@admin.register(Wallet)
class WalletAdmin(ReadOnlyAdmin):
    list_display = ["user", "pending_balance", "available_balance"]
    search_fields = ["user__username"]


@admin.register(WalletTransaction)
class LedgerAdmin(ReadOnlyAdmin):
    list_display = ["id", "user", "order", "type", "amount", "status", "created_at"]
    list_filter = ["type", "status", "created_at"]
    search_fields = ["user__username"]


@admin.action(description="Approve and send payouts via Paystack")
def approve_and_send(modeladmin, request, queryset):
    for batch in queryset:
        modeladmin.message_user(request, f"Payout {batch.pk}: {send_payout(batch)}")
        AuditEvent.objects.create(
            actor=request.user, action="payout.send_requested", detail=f"Payout {batch.pk}"
        )


@admin.action(description="Check Paystack transfer status")
def refresh_status(modeladmin, request, queryset):
    for batch in queryset.filter(status="approved"):
        modeladmin.message_user(request, f"Payout {batch.pk}: {check_status(batch)}")


@admin.action(description="Reject pending payout and restore funds")
def reject_payouts(modeladmin, request, queryset):
    for batch in queryset:
        if reject_payout(batch):
            AuditEvent.objects.create(
                actor=request.user, action="payout.rejected", detail=f"Payout {batch.pk}"
            )


@admin.register(PayoutBatch)
class PayoutAdmin(ReadOnlyAdmin):
    list_display = [
        "id",
        "user",
        "gross_amount",
        "commission_deducted",
        "net_amount",
        "status",
        "created_at",
    ]
    list_filter = ["status"]
    actions = [approve_and_send, refresh_status, reject_payouts]


@admin.register(AuditEvent)
class AuditAdmin(ReadOnlyAdmin):
    list_display = ["created_at", "actor", "action", "detail"]
    list_filter = ["action"]
    search_fields = ["detail"]
