"""Permission-checked operational actions; never initiate a provider refund."""

from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.db import transaction

from .models import AuditEvent, Order
from .services import close_order
from .vendor_management import require_permission


@transaction.atomic
def manage_order(
    actor, order_id, action, expected_status, reason, confirmed=False, provider_reference=""
):
    require_permission(actor, "store.change_order")
    order = Order.objects.select_for_update().get(pk=order_id)
    if not reason.strip():
        raise ValidationError("A reason is required.")
    if order.status != expected_status:
        raise ValidationError("Order status changed. Reload and review before retrying.")
    if action == "cancel":
        if order.status != "pending" or order.payment_started_at is not None:
            raise ValidationError(
                "Only orders where payment never started can be cancelled here. Reconcile initialized payments with Paystack first."
            )
        close_order(order.pk, actor)
    elif action == "record_refund":
        if not confirmed or not provider_reference.strip():
            raise ValidationError(
                "Confirm the refund completed outside this app and provide its provider reference."
            )
        close_order(order.pk, actor, refunded=True)
    else:
        raise ValidationError("Unsupported action.")
    AuditEvent.objects.create(
        actor=actor,
        action=f"order.review.{action}",
        detail=f"Order {order.pk}; reference {provider_reference.strip()}; {reason.strip()}"[:255],
    )


@transaction.atomic
def change_customer_access(actor, user_id, active, expected_active, reason):
    require_permission(actor, "accounts.change_user")
    user = get_user_model().objects.select_for_update().get(pk=user_id)
    if user.pk == actor.pk or user.is_staff or user.is_superuser:
        raise ValidationError(
            "Staff, superuser and your own account cannot be changed from customer controls."
        )
    if not reason.strip():
        raise ValidationError("A reason is required.")
    if user.is_active != expected_active:
        raise ValidationError("Account access changed. Reload before retrying.")
    if user.is_active == active:
        return
    user.is_active = active
    user.save(update_fields=["is_active"])
    AuditEvent.objects.create(
        actor=actor,
        action="customer.activated" if active else "customer.deactivated",
        detail=f"User {user.pk}; {reason.strip()}"[:255],
    )
