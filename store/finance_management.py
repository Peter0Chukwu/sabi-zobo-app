"""Audited custom finance entry points; existing payout services own provider state."""

from django.core.exceptions import ValidationError
from django.db import transaction

from .models import AuditEvent, PayoutBatch
from .payouts import check_status, reject_payout, send_payout
from .vendor_management import require_permission


def review_payout(actor, payout_id, action, expected_status, reason, confirmed):
    require_permission(actor, "store.change_payoutbatch")
    if not confirmed or not reason.strip():
        raise ValidationError("Confirm your review and provide an audit reason.")
    with transaction.atomic():
        batch = PayoutBatch.objects.select_for_update().get(pk=payout_id)
        if batch.status != expected_status:
            raise ValidationError("Payout changed. Reload and review before retrying.")
        if action in ("send", "reject"):
            if batch.status != "pending":
                raise ValidationError(
                    "Only pending payouts can be sent or rejected. Never resend an uncertain transfer."
                )
            if batch.paystack_transfer_code:
                raise ValidationError(
                    "A provider transfer code exists. Reconcile with Paystack; do not resend or reject."
                )
        elif action == "check":
            if batch.status != "approved":
                raise ValidationError(
                    "Only submitted/uncertain payouts can be checked here. Preparing payouts require manual reconciliation."
                )
        else:
            raise ValidationError("Unsupported action.")
        AuditEvent.objects.create(
            actor=actor,
            action=f"payout.review.{action}",
            detail=f"Payout {batch.pk}; status {batch.status}; {reason.strip()}"[:255],
        )
        if action == "reject":
            return (
                "Pending payout rejected; reserved rewards restored."
                if reject_payout(batch)
                else "No change: payout is no longer pending."
            )
    # Do not hold database transactions across provider calls. send_payout claims
    # pending rows atomically; check_status never sends a transfer.
    outcome = send_payout(batch) if action == "send" else check_status(batch)
    AuditEvent.objects.create(
        actor=actor, action=f"payout.result.{action}", detail=f"Payout {batch.pk}; {outcome}"[:255]
    )
    return outcome
