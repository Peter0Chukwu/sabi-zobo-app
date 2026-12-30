"""Vendor and inventory writes shared by the custom operations interface."""

import uuid

from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction

from .models import AuditEvent, Inventory, Product, Vendor


def require_permission(actor, permission):
    if not actor.is_active or not actor.is_staff or not actor.has_perm(permission):
        raise PermissionDenied


@transaction.atomic
def change_vendor_status(actor, vendor_id, status, expected_status, reason):
    require_permission(actor, "store.change_vendor")
    vendor = Vendor.objects.select_for_update().get(pk=vendor_id)
    if status not in ("approved", "suspended"):
        raise ValidationError("Choose approval or suspension.")
    if vendor.status != expected_status:
        raise ValidationError("This vendor changed while you were reviewing it. Reload and retry.")
    if not reason.strip():
        raise ValidationError("A reason is required for the audit trail.")
    if vendor.status == status:
        return vendor
    before = vendor.status
    vendor.status = status
    vendor.save(update_fields=["status"])
    AuditEvent.objects.create(
        actor=actor,
        action=f"vendor.{status}",
        detail=f"Vendor {vendor.pk}: {before} → {status}; {reason.strip()}"[:255],
    )
    return vendor


@transaction.atomic
def adjust_inventory(
    actor, vendor_id, product_id, change, reason, expected_quantity=None, submission_id=None
):
    """Delta adjustments, not stale absolute totals. Product lock serializes allocation/checkout."""
    require_permission(actor, "store.change_inventory")
    if not isinstance(change, int) or change == 0 or abs(change) > 1000000:
        raise ValidationError("Enter a nonzero whole-unit change between -1,000,000 and 1,000,000.")
    if not reason.strip():
        raise ValidationError("A reason is required for the audit trail.")
    Product.objects.select_for_update().get(pk=product_id)
    vendor = Vendor.objects.select_for_update().get(pk=vendor_id)
    stock = (
        Inventory.objects.select_for_update().filter(vendor=vendor, product_id=product_id).first()
    )
    if stock is None:
        require_permission(actor, "store.add_inventory")
    prefix = (
        f"Receipt {actor.pk}/{product_id}/{vendor_id}/{uuid.UUID(str(submission_id))}; "
        if submission_id
        else ""
    )
    if (
        prefix
        and AuditEvent.objects.filter(
            action="inventory.adjusted", detail__startswith=prefix
        ).exists()
    ):
        return stock
    before = stock.quantity if stock else 0
    if expected_quantity is not None and expected_quantity != before:
        raise ValidationError(
            "Available stock changed while this form was open. Reload before retrying."
        )
    if change > 0 and vendor.status != "approved":
        raise ValidationError("Approve the vendor before allocating more stock.")
    after = before + change
    if not 0 <= after <= 2147483647:
        raise ValidationError(
            "This change would make available stock negative or exceed its limit."
        )
    if stock is None:
        stock = Inventory.objects.create(vendor=vendor, product_id=product_id, quantity=after)
    else:
        stock.quantity = after
        stock.save(update_fields=["quantity"])
    AuditEvent.objects.create(
        actor=actor,
        action="inventory.adjusted",
        detail=f"{prefix}Inventory {stock.pk}; vendor {vendor.pk}; product {product_id}; {before} → {after} ({change:+}); {reason.strip()}"[
            :255
        ],
    )
    return stock
