import uuid
from decimal import Decimal

from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models
from django.db.models import F, Q


def reference():
    return f"zobo-{uuid.uuid4().hex}"


def validate_product_image(file):
    if file.size > 5 * 1024 * 1024:
        raise ValidationError("Product images must be 5 MB or smaller.")


class Product(models.Model):
    name = models.CharField(max_length=100)
    description = models.TextField(blank=True)
    image = models.ImageField(
        upload_to="products/%Y/%m/",
        blank=True,
        validators=[validate_product_image],
        help_text="Optional JPEG, PNG or WebP, up to 5 MB.",
    )
    price = models.DecimalField("selling / listing price", max_digits=10, decimal_places=2)
    cost_price = models.DecimalField(max_digits=10, decimal_places=2)
    # Retained for historical audit only. New orders use the agreed fixed split.
    cashback_percent = models.DecimalField(
        max_digits=5, decimal_places=2, default=0, editable=False
    )
    referral_percent = models.DecimalField(
        max_digits=5, decimal_places=2, default=0, editable=False
    )
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=Q(price__gt=0, cost_price__gte=0, price__gte=F("cost_price")),
                name="valid_product_prices",
            ),
        ]

    @property
    def profit(self):
        return self.price - self.cost_price

    @property
    def cashback_amount(self):
        # Calculate the pool first to avoid losing kobo on the agreed thirds.
        return (self.vendor_amount * Decimal(".70")).quantize(Decimal(".01"))

    @property
    def referral_amount(self):
        return (self.profit / 3).quantize(Decimal(".01")) - self.cashback_amount

    @property
    def vendor_amount(self):
        return (self.profit / 3).quantize(Decimal(".01"))

    @property
    def seller_take_home(self):
        return self.profit - self.cashback_amount - self.referral_amount - self.vendor_amount

    def __str__(self):
        return self.name


class Vendor(models.Model):
    STATUS_CHOICES = [
        ("pending", "Awaiting approval"),
        ("approved", "Approved"),
        ("suspended", "Suspended"),
    ]
    user = models.OneToOneField(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="vendor"
    )
    business_name = models.CharField(max_length=150)
    address = models.CharField(max_length=255)
    city = models.CharField(max_length=100)
    phone = models.CharField(max_length=20)
    latitude = models.DecimalField(
        max_digits=9, decimal_places=6, validators=[MinValueValidator(-90), MaxValueValidator(90)]
    )
    longitude = models.DecimalField(
        max_digits=9, decimal_places=6, validators=[MinValueValidator(-180), MaxValueValidator(180)]
    )
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default="pending")
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return self.business_name


class Inventory(models.Model):
    vendor = models.ForeignKey(Vendor, on_delete=models.PROTECT)
    product = models.ForeignKey(Product, on_delete=models.PROTECT)
    quantity = models.PositiveIntegerField(
        default=0, help_text="Unreserved units available at this pickup location"
    )

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["vendor", "product"], name="one_inventory_per_vendor_product"
            )
        ]

    def __str__(self):
        return f"{self.vendor}: {self.product} ({self.quantity})"


class Order(models.Model):
    STATUS_CHOICES = [
        ("pending", "Awaiting payment"),
        ("paid", "Ready for pickup"),
        ("delivered", "Collected"),
        ("cancelled", "Cancelled"),
        ("refunded", "Refunded"),
    ]
    buyer = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="orders"
    )
    product = models.ForeignKey(Product, on_delete=models.PROTECT)
    vendor = models.ForeignKey(Vendor, null=True, blank=True, on_delete=models.PROTECT)
    referrer = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="referred_orders",
    )
    price_paid = models.DecimalField(max_digits=10, decimal_places=2)
    production_cost = models.DecimalField(max_digits=10, decimal_places=2, default=0)
    buyer_reward = models.DecimalField(max_digits=10, decimal_places=2, default=0)
    referral_reward = models.DecimalField(max_digits=10, decimal_places=2, default=0)
    vendor_reward = models.DecimalField(max_digits=10, decimal_places=2, default=0)
    company_profit = models.DecimalField(max_digits=10, decimal_places=2, default=0)
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default="pending")
    paystack_reference = models.CharField(max_length=100, default=reference, blank=True)
    payment_started_at = models.DateTimeField(null=True, blank=True)
    pickup_code_hash = models.CharField(max_length=128, blank=True)
    pickup_attempts = models.PositiveSmallIntegerField(default=0)
    delivered_at = models.DateTimeField(null=True, blank=True)
    cashback_processed = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["paystack_reference"],
                condition=~Q(paystack_reference=""),
                name="unique_payment_reference",
            )
        ]

    def __str__(self):
        return f"Order #{self.pk} — {self.buyer} — {self.status}"


class Wallet(models.Model):
    user = models.OneToOneField(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="wallet"
    )
    pending_balance = models.DecimalField(max_digits=10, decimal_places=2, default=0)
    available_balance = models.DecimalField(max_digits=10, decimal_places=2, default=0)

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=Q(pending_balance__gte=0, available_balance__gte=0),
                name="nonnegative_wallet",
            )
        ]

    def __str__(self):
        return f"{self.user}'s wallet"


class WalletTransaction(models.Model):
    TYPE_CHOICES = [
        ("cashback", "Cashback"),
        ("referral", "Referral commission"),
        ("vendor", "Vendor commission"),
        ("withdrawal", "Withdrawal"),
        ("reversal", "Reversal"),
    ]
    STATUS_CHOICES = [
        ("pending", "On hold"),
        ("available", "Available"),
        ("processing", "Payout processing"),
        ("paid_out", "Paid out"),
        ("reversed", "Reversed"),
    ]
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="wallet_transactions"
    )
    order = models.ForeignKey(Order, on_delete=models.PROTECT, null=True, blank=True)
    payout = models.ForeignKey(
        "PayoutBatch", on_delete=models.PROTECT, null=True, blank=True, related_name="transactions"
    )
    type = models.CharField(max_length=20, choices=TYPE_CHOICES)
    amount = models.DecimalField(max_digits=10, decimal_places=2)
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default="pending")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["order", "type"],
                condition=Q(type__in=["cashback", "referral", "vendor"]),
                name="one_reward_per_order_type",
            ),
            models.CheckConstraint(condition=Q(amount__gt=0), name="positive_ledger_amount"),
        ]

    def __str__(self):
        return f"{self.type} — {self.amount} — {self.user}"


class PayoutBatch(models.Model):
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="payouts"
    )
    gross_amount = models.DecimalField(max_digits=10, decimal_places=2)
    commission_deducted = models.DecimalField(max_digits=10, decimal_places=2)
    net_amount = models.DecimalField(max_digits=10, decimal_places=2)
    status = models.CharField(max_length=20, default="pending")
    bank_code = models.CharField(max_length=10, blank=True)
    account_number = models.CharField(max_length=10, blank=True)
    account_name = models.CharField(max_length=150, blank=True)
    paystack_transfer_code = models.CharField(max_length=100, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    paid_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["user"],
                condition=Q(status__in=["pending", "preparing", "approved"]),
                name="one_open_payout_per_user",
            ),
            models.CheckConstraint(
                condition=Q(gross_amount__gt=0, net_amount__gt=0, commission_deducted__gte=0)
                & Q(gross_amount=F("net_amount") + F("commission_deducted")),
                name="valid_payout_totals",
            ),
        ]

    def __str__(self):
        return f"Payout to {self.user} — ₦{self.net_amount}"


class AuditEvent(models.Model):
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL)
    action = models.CharField(max_length=100)
    detail = models.CharField(max_length=255)
    created_at = models.DateTimeField(auto_now_add=True)


class RequestLimit(models.Model):
    key = models.CharField(max_length=64, unique=True)
    window = models.BigIntegerField(default=0)
    count = models.PositiveIntegerField(default=0)
