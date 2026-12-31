"""Explicit, transactional business operations. Lock order: order → wallets → ledger."""

import math
import secrets
from decimal import Decimal

from django.conf import settings
from django.contrib.auth.hashers import check_password, make_password
from django.core.exceptions import ValidationError
from django.db import transaction
from django.utils import timezone

from .models import (
    AuditEvent,
    Inventory,
    Order,
    PayoutBatch,
    Product,
    Wallet,
    WalletTransaction,
)


def distance(lat1, lon1, lat2, lon2):
    a, b, c, d = map(math.radians, map(float, [lat1, lon1, lat2, lon2]))
    h = math.sin((c - a) / 2) ** 2 + math.cos(a) * math.cos(c) * math.sin((d - b) / 2) ** 2
    return 6371 * 2 * math.asin(min(1, math.sqrt(h)))


@transaction.atomic
def place_order(buyer, product_id, latitude, longitude):
    product = Product.objects.select_for_update().get(pk=product_id, is_active=True)
    if Order.objects.filter(buyer=buyer, status="pending").count() >= 3:
        raise ValidationError(
            "You already have three unpaid orders. Complete or cancel those before ordering again."
        )
    candidates = list(
        Inventory.objects.filter(
            product=product, quantity__gt=0, vendor__status="approved", vendor__user__is_active=True
        ).select_related("vendor")
    )
    candidates.sort(
        key=lambda s: (distance(latitude, longitude, s.vendor.latitude, s.vendor.longitude), s.pk)
    )
    stock = None
    for candidate in candidates:
        locked = Inventory.objects.select_for_update().select_related("vendor").get(pk=candidate.pk)
        if (
            locked.quantity > 0
            and locked.vendor.status == "approved"
            and locked.vendor.user.is_active
        ):
            stock = locked
            break
    if not stock:
        raise ValidationError(
            "This product is out of stock at our pickup locations. Please check back soon."
        )
    stock.quantity -= 1
    stock.save(update_fields=["quantity"])
    referral = (
        product.referral_amount
        if buyer.referred_by_id and buyer.referred_by_id != buyer.pk
        else Decimal(0)
    )
    order = Order.objects.create(
        buyer=buyer,
        product=product,
        vendor=stock.vendor,
        referrer_id=buyer.referred_by_id if referral else None,
        price_paid=product.price,
        production_cost=product.cost_price,
        buyer_reward=product.cashback_amount,
        referral_reward=referral,
        vendor_reward=product.vendor_amount,
        company_profit=product.profit - product.cashback_amount - referral - product.vendor_amount,
    )
    AuditEvent.objects.create(
        actor=buyer, action="order.created", detail=f"Order {order.pk}; vendor {stock.vendor_id}"
    )
    return order


@transaction.atomic
def confirm_payment(reference, data):
    order = Order.objects.select_for_update().get(paystack_reference=reference)
    if (
        data.get("status") != "success"
        or data.get("currency") != "NGN"
        or data.get("reference") != reference
        or data.get("amount") != int(order.price_paid * 100)
    ):
        raise ValidationError("Payment details do not match the order.")
    if order.status == "pending":
        order.status = "paid"
        order.save(update_fields=["status"])
        AuditEvent.objects.create(action="payment.confirmed", detail=f"Order {order.pk}")
    elif order.status not in ("paid", "delivered"):
        raise ValidationError(
            "Payment received for a closed order. Contact support for reconciliation."
        )
    return order


@transaction.atomic
def issue_pickup_code(order_id, buyer):
    order = Order.objects.select_for_update().get(pk=order_id, buyer=buyer, status="paid")
    code = secrets.token_hex(4).upper()
    order.pickup_code_hash = make_password(code)
    order.pickup_attempts = 0
    order.save(update_fields=["pickup_code_hash", "pickup_attempts"])
    return code


def locked_wallets(user_ids):
    ids = sorted(set(user_ids))
    for user_id in ids:
        Wallet.objects.get_or_create(user_id=user_id)
    return {
        w.user_id: w
        for w in Wallet.objects.select_for_update().filter(user_id__in=ids).order_by("user_id")
    }


def collect_order(order_id, vendor, code):
    # Persist failed attempts even when validation fails.
    error = None
    with transaction.atomic():
        order = Order.objects.select_for_update().get(pk=order_id, vendor=vendor)
        if vendor.status != "approved" or not vendor.user.is_active or order.status != "paid":
            raise ValidationError(
                "Only paid orders assigned to an approved vendor can be collected."
            )
        if order.pickup_attempts >= 10:
            raise ValidationError("Too many attempts. Ask the buyer to generate a new code.")
        if not order.pickup_code_hash or not check_password(code.upper(), order.pickup_code_hash):
            order.pickup_attempts += 1
            order.save(update_fields=["pickup_attempts"])
            error = "Incorrect pickup code."
        else:
            rewards = [
                (order.buyer_id, "cashback", order.buyer_reward),
                (vendor.user_id, "vendor", order.vendor_reward),
            ]
            if order.referrer_id:
                rewards.append((order.referrer_id, "referral", order.referral_reward))
            wallets = locked_wallets([uid for uid, _, amount in rewards if amount > 0])
            for uid, kind, amount in rewards:
                if amount <= 0:
                    continue
                WalletTransaction.objects.create(user_id=uid, order=order, type=kind, amount=amount)
                wallets[uid].pending_balance += amount
            for wallet in wallets.values():
                wallet.save(update_fields=["pending_balance"])
            order.status = "delivered"
            order.delivered_at = timezone.now()
            order.cashback_processed = True
            order.pickup_code_hash = ""
            order.save(
                update_fields=["status", "delivered_at", "cashback_processed", "pickup_code_hash"]
            )
            AuditEvent.objects.create(
                actor=vendor.user, action="order.collected", detail=f"Order {order.pk}"
            )
    if error:
        raise ValidationError(error)


@transaction.atomic
def release_reward(tx_id, cutoff):
    candidate = WalletTransaction.objects.get(pk=tx_id)
    order = (
        Order.objects.select_for_update().get(pk=candidate.order_id) if candidate.order_id else None
    )
    wallet = Wallet.objects.select_for_update().get(user_id=candidate.user_id)
    tx = WalletTransaction.objects.select_for_update().get(pk=tx_id)
    if (
        tx.type not in ("cashback", "referral", "vendor")
        or tx.status != "pending"
        or tx.created_at > cutoff
        or (order and order.status != "delivered")
    ):
        return False
    wallet.pending_balance -= tx.amount
    wallet.available_balance += tx.amount
    wallet.save(update_fields=["pending_balance", "available_balance"])
    tx.status = "available"
    tx.save(update_fields=["status"])
    return True


@transaction.atomic
def close_order(order_id, actor, refunded=False):
    """Record an externally confirmed refund; never claims to refund Paystack itself.

    Paid-out/reserved rewards must be reconciled before refund recording; no silent debt.
    Physical returned stock is deliberately not restocked automatically.
    """
    order = Order.objects.select_for_update().get(pk=order_id)
    if order.status in ("cancelled", "refunded"):
        return
    if not refunded and order.status != "pending":
        raise ValidationError("Only unpaid orders may be cancelled.")
    if refunded and order.status not in ("paid", "delivered"):
        raise ValidationError("Only paid/collected orders can be recorded as refunded.")
    users = list(WalletTransaction.objects.filter(order=order).values_list("user_id", flat=True))
    wallets = locked_wallets(users)
    txs = list(WalletTransaction.objects.select_for_update().filter(order=order).order_by("pk"))
    if any(tx.status in ("processing", "paid_out") for tx in txs):
        raise ValidationError(
            "Rewards are reserved or paid out. Reconcile the payout before recording this refund."
        )
    for tx in txs:
        wallet = wallets[tx.user_id]
        if tx.status == "pending":
            wallet.pending_balance -= tx.amount
        elif tx.status == "available":
            wallet.available_balance -= tx.amount
        else:
            continue
        tx.status = "reversed"
        tx.save(update_fields=["status"])
    for wallet in wallets.values():
        wallet.save(update_fields=["pending_balance", "available_balance"])
    if not refunded and order.vendor_id:
        stock = Inventory.objects.select_for_update().get(
            vendor=order.vendor, product=order.product
        )
        stock.quantity += 1
        stock.save(update_fields=["quantity"])
    order.status = "refunded" if refunded else "cancelled"
    order.save(update_fields=["status"])
    AuditEvent.objects.create(
        actor=actor, action=f"order.{order.status}", detail=f"Order {order.pk}"
    )


@transaction.atomic
def reserve_payout(user_id, minimum=None, commission_pct=None, dry_run=False):
    minimum = Decimal(str(settings.MINIMUM_PAYOUT_AMOUNT)) if minimum is None else minimum
    commission_pct = (
        Decimal(str(settings.PAYOUT_COMMISSION_PERCENT))
        if commission_pct is None
        else commission_pct
    )
    if minimum <= 0 or not 0 <= commission_pct < 100:
        raise ValidationError("Invalid payout minimum or commission.")
    wallet = Wallet.objects.select_for_update().select_related("user").get(user_id=user_id)
    user = wallet.user
    if wallet.available_balance < minimum or not (
        user.bank_code and user.account_number and user.account_name
    ):
        return None
    if PayoutBatch.objects.filter(
        user=user, status__in=["pending", "preparing", "approved"]
    ).exists():
        return None
    gross = wallet.available_balance
    txs = WalletTransaction.objects.filter(user=user, status="available")
    if sum(txs.values_list("amount", flat=True), Decimal(0)) != gross:
        raise ValidationError(f"Ledger mismatch for user {user.pk}; reconcile before payout.")
    commission = (gross * commission_pct / 100).quantize(Decimal(".01"))
    if dry_run:
        return {"gross": gross, "commission": commission, "net": gross - commission}
    batch = PayoutBatch.objects.create(
        user=user,
        gross_amount=gross,
        commission_deducted=commission,
        net_amount=gross - commission,
        bank_code=user.bank_code,
        account_number=user.account_number,
        account_name=user.account_name,
    )
    txs.update(status="processing", payout=batch)
    wallet.available_balance = 0
    wallet.save(update_fields=["available_balance"])
    AuditEvent.objects.create(action="payout.reserved", detail=f"Payout {batch.pk}; user {user.pk}")
    return batch
