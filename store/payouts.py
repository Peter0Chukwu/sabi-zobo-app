"""Payouts use immutable bank snapshots and stable provider references.

An uncertain transfer is NEVER automatically retried or returned to the wallet.
"""

from django.db import transaction
from django.utils import timezone

from .models import AuditEvent, PayoutBatch, Wallet, WalletTransaction
from .payments import PaymentError, paystack


def payout_reference(batch):
    return f"zobo-payout-{batch.pk:010d}"


@transaction.atomic
def restore_funds(batch, new_status):
    b = PayoutBatch.objects.select_for_update().get(pk=batch.pk)
    if b.status not in ("pending", "approved"):
        return False
    # Approved restoration is only called after a provider-confirmed terminal failure.
    wallet = Wallet.objects.select_for_update().get(user=b.user)
    wallet.available_balance += b.gross_amount
    wallet.save(update_fields=["available_balance"])
    WalletTransaction.objects.filter(payout=b, status="processing").update(
        status="available", payout=None
    )
    b.status = new_status
    b.save(update_fields=["status"])
    AuditEvent.objects.create(action="payout.restored", detail=f"Payout {b.pk}: {new_status}")
    return True


@transaction.atomic
def reject_payout(batch):
    b = PayoutBatch.objects.select_for_update().get(pk=batch.pk)
    if b.status != "pending":
        return False
    return restore_funds(b, "rejected")


@transaction.atomic
def mark_paid(batch):
    b = PayoutBatch.objects.select_for_update().get(pk=batch.pk)
    if b.status != "approved":
        return False
    WalletTransaction.objects.filter(payout=b, status="processing").update(status="paid_out")
    b.status = "paid"
    b.paid_at = timezone.now()
    b.save(update_fields=["status", "paid_at"])
    AuditEvent.objects.create(action="payout.paid", detail=f"Payout {b.pk}")
    return True


def send_payout(batch):
    with transaction.atomic():
        b = PayoutBatch.objects.select_for_update().get(pk=batch.pk)
        if b.status != "pending":
            return "Skipped: payout is not pending."
        if not (b.bank_code and b.account_number and b.account_name):
            return "Bank snapshot missing. Reject and recreate this payout after checking bank details."
        b.status = "preparing"
        b.save(update_fields=["status"])
    try:
        recipient = paystack(
            "POST",
            "transferrecipient",
            json={
                "type": "nuban",
                "name": b.account_name,
                "account_number": b.account_number,
                "bank_code": b.bank_code,
                "currency": "NGN",
            },
        )
        recipient_code = recipient["recipient_code"]
    except (PaymentError, KeyError):
        PayoutBatch.objects.filter(pk=b.pk, status="preparing").update(status="pending")
        return "Recipient setup failed; no transfer submitted. Safe to retry."
    with transaction.atomic():
        claimed = PayoutBatch.objects.filter(pk=b.pk, status="preparing").update(status="approved")
        if not claimed:
            return "Payout claim changed; nothing submitted."
    try:
        data = paystack(
            "POST",
            "transfer",
            json={
                "source": "balance",
                "amount": int(b.net_amount * 100),
                "recipient": recipient_code,
                "reference": payout_reference(b),
                "reason": "Sabi Zobo rewards",
            },
        )
    except PaymentError:
        return "Transfer outcome uncertain. Funds remain reserved; use Check status. Do not resend manually."
    PayoutBatch.objects.filter(pk=b.pk).update(paystack_transfer_code=data.get("transfer_code", ""))
    if data.get("status") == "success":
        mark_paid(b)
        return "Transfer confirmed."
    if data.get("status") in ("failed", "reversed"):
        restore_funds(b, "failed")
        return "Transfer failed; funds restored."
    return "Transfer pending (or OTP required). Check Paystack and refresh status."


def check_status(batch):
    try:
        data = paystack("GET", f"transfer/verify/{payout_reference(batch)}")
    except PaymentError:
        return "Could not confirm transfer. Funds stay reserved; reconcile with Paystack before any manual recovery."
    if (
        data.get("reference") != payout_reference(batch)
        or data.get("amount") != int(batch.net_amount * 100)
        or data.get("currency") != "NGN"
    ):
        return "Provider details mismatch; manual reconciliation required."
    if data.get("status") == "success":
        return "Confirmed paid." if mark_paid(batch) else "No state change: payout is not approved."
    if data.get("status") in ("failed", "reversed"):
        restore_funds(batch, "failed")
        return "Failure confirmed; reserved funds restored if eligible."
    return "Still awaiting provider settlement."
