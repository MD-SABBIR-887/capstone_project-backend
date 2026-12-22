"""Payments: customer charges, refunds, vendor payouts and Stripe webhook de-duplication (FR-33 to FR-37)."""
from decimal import Decimal

from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.validators import MinValueValidator
from django.db import models
from django.db.models import F, Q
from django.utils import timezone

from core.models import TimeStampedModel

ZERO = Decimal("0.00")
MONEY = dict(max_digits=12, decimal_places=2, validators=[MinValueValidator(ZERO)])


# ---------------------------------------------------------------- Payment
class Payment(TimeStampedModel):
    """One charge for a whole Order (FR-33). Card payments mirror a Stripe PaymentIntent;
    cash-on-delivery payments are recorded when the courier collects the cash."""

    class Method(models.TextChoices):
        CARD = "card", "Card (Stripe)"
        COD = "cod", "Cash on delivery"

    class Status(models.TextChoices):
        PENDING = "pending", "Pending"  # PaymentIntent created / COD not collected yet
        PROCESSING = "processing", "Processing"
        SUCCEEDED = "succeeded", "Succeeded"
        FAILED = "failed", "Failed"
        CANCELED = "canceled", "Canceled"

    order = models.ForeignKey("orders.Order", on_delete=models.PROTECT, related_name="payments")
    method = models.CharField(max_length=10, choices=Method.choices, default=Method.CARD)
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.PENDING, db_index=True)

    amount = models.DecimalField(**MONEY)
    currency = models.CharField(max_length=3, default="bdt")
    refunded_amount = models.DecimalField(**MONEY, default=ZERO)

    stripe_payment_intent_id = models.CharField(max_length=255, unique=True, null=True, blank=True)
    stripe_charge_id = models.CharField(max_length=255, blank=True)
    failure_message = models.CharField(max_length=255, blank=True)
    paid_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at"]
        constraints = [
            models.CheckConstraint(condition=Q(refunded_amount__lte=F("amount")), name="payment_refund_lte_amount"),
        ]

    def __str__(self):
        return f"{self.get_method_display()} {self.amount} {self.currency.upper()} for {self.order} ({self.status})"

    @property
    def refundable_amount(self):
        if self.status != self.Status.SUCCEEDED:
            return ZERO
        return self.amount - self.refunded_amount

    @property
    def is_fully_refunded(self):
        return self.status == self.Status.SUCCEEDED and self.refunded_amount >= self.amount

    def mark_succeeded(self, charge_id=""):
        self.status = self.Status.SUCCEEDED
        self.paid_at = self.paid_at or timezone.now()
        if charge_id:
            self.stripe_charge_id = charge_id
        self.save(update_fields=["status", "paid_at", "stripe_charge_id", "updated_at"])

    def mark_failed(self, message=""):
        self.status = self.Status.FAILED
        self.failure_message = message[:255]
        self.save(update_fields=["status", "failure_message", "updated_at"])


# ---------------------------------------------------------------- Refund
class Refund(TimeStampedModel):
    """A full or partial refund of a Payment (FR-36), usually for one vendor's part of the order."""

    class Status(models.TextChoices):
        PENDING = "pending", "Pending"
        SUCCEEDED = "succeeded", "Succeeded"
        FAILED = "failed", "Failed"

    payment = models.ForeignKey(Payment, on_delete=models.PROTECT, related_name="refunds")
    vendor_order = models.ForeignKey(
        "orders.VendorOrder", on_delete=models.PROTECT, null=True, blank=True, related_name="refunds"
    )
    return_request = models.ForeignKey(
        "orders.ReturnRequest", on_delete=models.SET_NULL, null=True, blank=True, related_name="refunds"
    )
    amount = models.DecimalField(max_digits=12, decimal_places=2, validators=[MinValueValidator(Decimal("0.01"))])
    reason = models.CharField(max_length=255, blank=True)
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.PENDING, db_index=True)
    stripe_refund_id = models.CharField(max_length=255, unique=True, null=True, blank=True)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="+"
    )

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return f"Refund {self.amount} of {self.payment.order} ({self.status})"

    def clean(self):
        if self.payment_id and self.amount and self._state.adding and self.amount > self.payment.refundable_amount:
            raise ValidationError({"amount": f"At most {self.payment.refundable_amount} can be refunded."})
        if self.vendor_order_id and self.payment_id and self.vendor_order.order_id != self.payment.order_id:
            raise ValidationError({"vendor_order": "This vendor order is not part of the paid order."})


# ---------------------------------------------------------------- Payout
class Payout(TimeStampedModel):
    """Money sent to a vendor for a completed VendorOrder (FR-35).

    Stripe Connect transfer by default. "manual" is for bank/bKash payouts where Stripe Connect is not
    available to vendors (plan.md open decision 2).
    """

    class Method(models.TextChoices):
        STRIPE = "stripe", "Stripe transfer"
        MANUAL = "manual", "Manual (bank / mobile wallet)"

    class Status(models.TextChoices):
        PENDING = "pending", "Pending"
        PAID = "paid", "Paid"
        FAILED = "failed", "Failed"
        REVERSED = "reversed", "Reversed"

    vendor_order = models.ForeignKey("orders.VendorOrder", on_delete=models.PROTECT, related_name="payouts")
    vendor = models.ForeignKey("vendors.Vendor", on_delete=models.PROTECT, related_name="payouts")
    amount = models.DecimalField(**MONEY)
    currency = models.CharField(max_length=3, default="bdt")
    method = models.CharField(max_length=10, choices=Method.choices, default=Method.STRIPE)
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.PENDING, db_index=True)

    stripe_transfer_id = models.CharField(max_length=255, unique=True, null=True, blank=True)
    reference = models.CharField(max_length=100, blank=True, help_text="Bank / bKash transaction ID for manual payouts")
    reversed_amount = models.DecimalField(**MONEY, default=ZERO)
    failure_reason = models.CharField(max_length=255, blank=True)
    paid_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at"]
        indexes = [models.Index(fields=["vendor", "status"])]
        constraints = [
            # Never pay the same vendor order twice: only one live (pending/paid) payout each.
            models.UniqueConstraint(
                fields=["vendor_order"],
                condition=Q(status__in=["pending", "paid"]),
                name="one_live_payout_per_vendor_order",
            ),
            models.CheckConstraint(condition=Q(reversed_amount__lte=F("amount")), name="payout_reversal_lte_amount"),
        ]

    def __str__(self):
        return f"Payout {self.amount} to {self.vendor} ({self.status})"

    def clean(self):
        if self.vendor_order_id and self.vendor_id and self.vendor_order.vendor_id != self.vendor_id:
            raise ValidationError({"vendor": "The payout vendor must match the vendor order."})

    def mark_paid(self, transfer_id="", reference=""):
        self.status = self.Status.PAID
        self.paid_at = timezone.now()
        if transfer_id:
            self.stripe_transfer_id = transfer_id
        if reference:
            self.reference = reference
        self.save(update_fields=["status", "paid_at", "stripe_transfer_id", "reference", "updated_at"])


# ---------------------------------------------------------------- Webhooks
class WebhookEvent(models.Model):
    """Every Stripe event we received. The unique event ID makes handling idempotent (FR-37):
    a repeated event is found here and skipped."""

    class Source(models.TextChoices):
        PLATFORM = "platform", "Platform account"
        CONNECT = "connect", "Connected accounts"

    stripe_event_id = models.CharField(max_length=255, unique=True)
    type = models.CharField(max_length=100, db_index=True)
    source = models.CharField(max_length=10, choices=Source.choices, default=Source.PLATFORM)
    payload = models.JSONField(help_text="The raw event, for debugging and replays")
    received_at = models.DateTimeField(auto_now_add=True)
    processed_at = models.DateTimeField(null=True, blank=True)
    attempts = models.PositiveSmallIntegerField(default=0)
    error = models.TextField(blank=True)

    class Meta:
        ordering = ["-received_at"]

    def __str__(self):
        return f"{self.type} ({self.stripe_event_id})"

    @property
    def is_processed(self):
        return self.processed_at is not None

    def mark_processed(self):
        self.processed_at = timezone.now()
        self.error = ""
        self.save(update_fields=["processed_at", "error"])

    def mark_failed(self, error):
        self.attempts += 1
        self.error = str(error)[:5000]
        self.save(update_fields=["attempts", "error"])
