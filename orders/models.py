"""Orders: one customer Order, split into one VendorOrder per vendor (FR-27).

Money is always Decimal. Totals are calculated on the server at checkout and then frozen here,
together with snapshots of titles, prices and the shipping address (FR-30).
"""
import secrets
from datetime import timedelta
from decimal import ROUND_HALF_UP, Decimal

from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.validators import MinValueValidator
from django.db import models, transaction
from django.utils import timezone

from core.models import TimeStampedModel

from .signals import order_placed

ZERO = Decimal("0.00")
CENT = Decimal("0.01")
MONEY = dict(max_digits=12, decimal_places=2, default=ZERO, validators=[MinValueValidator(ZERO)])
ORDER_NUMBER_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"  # no 0/O/1/I, easy to read on the phone


def generate_order_number():
    """e.g. MV-2026-7K3Q9Z. Random, so it does not reveal how many orders the shop has."""
    year = timezone.now().year
    while True:
        code = "".join(secrets.choice(ORDER_NUMBER_ALPHABET) for _ in range(6))
        number = f"MV-{year}-{code}"
        if not Order.objects.filter(number=number).exists():
            return number


# ---------------------------------------------------------------- Order
class Order(TimeStampedModel):
    """What the customer sees: one checkout, possibly from several vendors."""

    class Status(models.TextChoices):
        PENDING_PAYMENT = "pending_payment", "Pending payment"
        PLACED = "placed", "Placed"  # paid by card, or cash on delivery confirmed
        COMPLETED = "completed", "Completed"  # every vendor part is completed/cancelled/refunded
        CANCELLED = "cancelled", "Cancelled"

    class PaymentMethod(models.TextChoices):
        CARD = "card", "Card (Stripe)"
        COD = "cod", "Cash on delivery"

    class PaymentStatus(models.TextChoices):
        UNPAID = "unpaid", "Unpaid"
        PAID = "paid", "Paid"
        FAILED = "failed", "Failed"
        PARTIALLY_REFUNDED = "partially_refunded", "Partially refunded"
        REFUNDED = "refunded", "Refunded"

    number = models.CharField(max_length=20, unique=True, editable=False)

    # Customer: a user, or a guest identified by email (plan.md 3.13)
    customer = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="orders"
    )
    email = models.EmailField(help_text="Order emails go here (the user's email, or the guest's)")
    phone = models.CharField(max_length=11)

    # Shipping address snapshot: names, not IDs (Address.as_snapshot())
    shipping_address = models.JSONField()
    delivery_zone = models.CharField(max_length=20)  # locations.Upazila.DeliveryZone value

    # Totals (frozen at checkout)
    subtotal = models.DecimalField(**MONEY, help_text="Sum of line totals (after member discounts)")
    discount_total = models.DecimalField(**MONEY, help_text="Member savings")
    shipping_total = models.DecimalField(**MONEY)
    grand_total = models.DecimalField(**MONEY)
    currency = models.CharField(max_length=3, default="bdt")

    is_member_order = models.BooleanField(default=False)
    member_discount_percent = models.DecimalField(max_digits=5, decimal_places=2, null=True, blank=True)

    status = models.CharField(max_length=20, choices=Status.choices, default=Status.PENDING_PAYMENT, db_index=True)
    payment_method = models.CharField(max_length=10, choices=PaymentMethod.choices, default=PaymentMethod.CARD)
    payment_status = models.CharField(
        max_length=20, choices=PaymentStatus.choices, default=PaymentStatus.UNPAID, db_index=True
    )
    paid_at = models.DateTimeField(null=True, blank=True)
    customer_note = models.TextField(blank=True)

    class Meta:
        ordering = ["-created_at"]
        indexes = [
            models.Index(fields=["customer", "-created_at"]),
            models.Index(fields=["email"]),
        ]
        constraints = [
            models.CheckConstraint(
                condition=models.Q(grand_total=models.F("subtotal") + models.F("shipping_total")),
                name="order_grand_total_matches",
            ),
        ]

    def __str__(self):
        return self.number

    def save(self, *args, **kwargs):
        if not self.number:
            self.number = generate_order_number()
        if self.email:
            self.email = self.email.lower()
        super().save(*args, **kwargs)

    @property
    def is_guest(self):
        return self.customer_id is None

    def recalculate_totals(self):
        """Sum the vendor parts. Call after creating the VendorOrders at checkout."""
        parts = self.vendor_orders.all()
        self.subtotal = sum((p.subtotal for p in parts), ZERO)
        self.discount_total = sum((p.discount_total for p in parts), ZERO)
        self.shipping_total = sum((p.shipping for p in parts), ZERO)
        self.grand_total = self.subtotal + self.shipping_total

    @transaction.atomic
    def mark_placed(self, paid=False):
        """Card payment succeeded (webhook) or a cash-on-delivery order was confirmed."""
        self.status = self.Status.PLACED
        if paid:
            self.payment_status = self.PaymentStatus.PAID
            self.paid_at = timezone.now()
        self.save(update_fields=["status", "payment_status", "paid_at", "updated_at"])
        next_status = VendorOrder.Status.PAID if paid else VendorOrder.Status.CONFIRMED
        for part in self.vendor_orders.filter(status=VendorOrder.Status.PENDING_PAYMENT):
            part.set_status(next_status, note="Payment received" if paid else "Cash on delivery")
        order_placed.send(sender=Order, order=self)

    def refresh_status(self):
        """Update the overall status from the vendor parts."""
        statuses = set(self.vendor_orders.values_list("status", flat=True))
        if statuses and statuses <= {VendorOrder.Status.CANCELLED}:
            self.status = self.Status.CANCELLED
        elif statuses and statuses <= VendorOrder.FINAL_STATUSES:
            self.status = self.Status.COMPLETED
        self.save(update_fields=["status", "updated_at"])


# ---------------------------------------------------------------- VendorOrder
class VendorOrder(TimeStampedModel):
    """What one vendor sees and fulfils (FR-27, FR-28)."""

    class Status(models.TextChoices):
        PENDING_PAYMENT = "pending_payment", "Pending payment"
        PAID = "paid", "Paid"
        CONFIRMED = "confirmed", "Confirmed (cash on delivery)"
        PROCESSING = "processing", "Processing"
        SHIPPED = "shipped", "Shipped"
        DELIVERED = "delivered", "Delivered"
        COMPLETED = "completed", "Completed"
        CANCELLED = "cancelled", "Cancelled"
        REFUNDED = "refunded", "Refunded"

    # Allowed moves. "completed" is set by a scheduled job after the return window.
    TRANSITIONS = {
        Status.PENDING_PAYMENT: {Status.PAID, Status.CONFIRMED, Status.CANCELLED},
        Status.PAID: {Status.PROCESSING, Status.CANCELLED},
        Status.CONFIRMED: {Status.PROCESSING, Status.CANCELLED},
        Status.PROCESSING: {Status.SHIPPED, Status.CANCELLED},
        Status.SHIPPED: {Status.DELIVERED},
        Status.DELIVERED: {Status.COMPLETED, Status.REFUNDED},
        Status.COMPLETED: {Status.REFUNDED},
        Status.CANCELLED: set(),
        Status.REFUNDED: set(),
    }
    # Moves a vendor may make from the dashboard (PATCH vendor/orders/{id}/)
    VENDOR_ALLOWED = {Status.PROCESSING, Status.SHIPPED, Status.DELIVERED, Status.CANCELLED}
    CANCELLABLE = {Status.PENDING_PAYMENT, Status.PAID, Status.CONFIRMED, Status.PROCESSING}  # before shipping
    FINAL_STATUSES = {Status.COMPLETED, Status.CANCELLED, Status.REFUNDED}

    order = models.ForeignKey(Order, on_delete=models.CASCADE, related_name="vendor_orders")
    vendor = models.ForeignKey("vendors.Vendor", on_delete=models.PROTECT, related_name="orders")
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.PENDING_PAYMENT, db_index=True)

    # Money
    subtotal = models.DecimalField(**MONEY, help_text="Sum of this vendor's line totals")
    discount_total = models.DecimalField(**MONEY, help_text="Member savings on this vendor's items")
    shipping = models.DecimalField(**MONEY, help_text="Vendor's fee for the delivery zone")
    commission_rate = models.DecimalField(max_digits=5, decimal_places=2, default=ZERO, help_text="Percent, frozen")
    commission = models.DecimalField(**MONEY)
    vendor_earning = models.DecimalField(**MONEY, help_text="subtotal + shipping − commission (FR-35)")

    # Fulfilment
    courier_name = models.CharField(max_length=60, blank=True)
    tracking_number = models.CharField(max_length=100, blank=True)
    shipped_at = models.DateTimeField(null=True, blank=True)
    delivered_at = models.DateTimeField(null=True, blank=True)
    completed_at = models.DateTimeField(null=True, blank=True)
    cancelled_at = models.DateTimeField(null=True, blank=True)
    cancel_reason = models.CharField(max_length=255, blank=True)

    class Meta:
        ordering = ["-created_at"]
        indexes = [models.Index(fields=["vendor", "status"])]
        constraints = [
            models.UniqueConstraint(fields=["order", "vendor"], name="one_vendor_order_per_vendor"),
        ]

    def __str__(self):
        return f"{self.order.number} / {self.vendor}"

    # ---------- Money ----------
    def calculate_totals(self):
        """Fill subtotal, discount, commission and earning from the items. Shipping must already be set.

        Commission is taken on the item subtotal only (not on shipping).
        """
        items = self.items.all()
        self.subtotal = sum((i.line_total for i in items), ZERO)
        self.discount_total = sum((i.member_discount * i.quantity for i in items), ZERO)
        self.commission_rate = self.vendor.effective_commission_rate
        self.commission = (self.subtotal * self.commission_rate / Decimal("100")).quantize(CENT, ROUND_HALF_UP)
        self.vendor_earning = self.subtotal + self.shipping - self.commission

    # ---------- Status ----------
    def can_transition_to(self, new_status):
        return new_status in self.TRANSITIONS.get(self.status, set())

    @property
    def can_cancel(self):
        return self.status in self.CANCELLABLE

    @property
    def return_window_ends_at(self):
        if not self.delivered_at:
            return None
        return self.delivered_at + timedelta(days=settings.RETURN_WINDOW_DAYS)

    @property
    def can_request_return(self):
        ends = self.return_window_ends_at
        return self.status == self.Status.DELIVERED and ends is not None and timezone.now() <= ends

    @transaction.atomic
    def set_status(self, new_status, by=None, note=""):
        """Move to a new status, set its timestamp and write the timeline log. Raises ValidationError if not allowed."""
        if not self.can_transition_to(new_status):
            raise ValidationError(f"Cannot change status from '{self.status}' to '{new_status}'.")
        old = self.status
        self.status = new_status
        now = timezone.now()
        stamp = {
            self.Status.SHIPPED: "shipped_at",
            self.Status.DELIVERED: "delivered_at",
            self.Status.COMPLETED: "completed_at",
            self.Status.CANCELLED: "cancelled_at",
        }.get(new_status)
        if stamp:
            setattr(self, stamp, now)
        if new_status == self.Status.CANCELLED and note:
            self.cancel_reason = note[:255]
        self.save()
        VendorOrderStatusLog.objects.create(
            vendor_order=self, from_status=old, to_status=new_status, changed_by=by, note=note
        )
        if new_status in self.FINAL_STATUSES:
            self.order.refresh_status()


# ---------------------------------------------------------------- OrderItem
class OrderItem(TimeStampedModel):
    """One line, with a snapshot of what the customer bought and paid (FR-30)."""

    vendor_order = models.ForeignKey(VendorOrder, on_delete=models.CASCADE, related_name="items")
    product = models.ForeignKey("catalog.Product", on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    variant = models.ForeignKey(
        "catalog.ProductVariant", on_delete=models.SET_NULL, null=True, blank=True, related_name="+"
    )

    title_snapshot = models.CharField(max_length=200)
    variant_name_snapshot = models.CharField(max_length=100, blank=True)
    sku_snapshot = models.CharField(max_length=64, blank=True)
    condition_snapshot = models.CharField(max_length=20, default="new", help_text="catalog.Product.Condition at purchase")

    regular_price = models.DecimalField(**MONEY, help_text="Normal price per unit at purchase time")
    unit_price = models.DecimalField(**MONEY, help_text="Price actually charged per unit")
    member_discount = models.DecimalField(**MONEY, help_text="regular_price − unit_price, per unit")
    quantity = models.PositiveIntegerField(validators=[MinValueValidator(1)])
    line_total = models.DecimalField(**MONEY, help_text="unit_price × quantity")

    class Meta:
        ordering = ["id"]
        constraints = [
            models.CheckConstraint(condition=models.Q(quantity__gte=1), name="order_item_quantity_gte_1"),
        ]

    def __str__(self):
        return f"{self.quantity} × {self.display_name}"

    @property
    def display_name(self):
        return f"{self.title_snapshot} — {self.variant_name_snapshot}" if self.variant_name_snapshot else self.title_snapshot

    def save(self, *args, **kwargs):
        self.member_discount = max(self.regular_price - self.unit_price, ZERO)
        self.line_total = self.unit_price * self.quantity
        super().save(*args, **kwargs)


# ---------------------------------------------------------------- Timeline
class VendorOrderStatusLog(models.Model):
    """Every status change, for the order tracking timeline (plan.md 3.13)."""

    vendor_order = models.ForeignKey(VendorOrder, on_delete=models.CASCADE, related_name="status_logs")
    from_status = models.CharField(max_length=20, blank=True)
    to_status = models.CharField(max_length=20)
    changed_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    note = models.CharField(max_length=255, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["created_at", "id"]

    def __str__(self):
        return f"{self.vendor_order}: {self.from_status or '—'} → {self.to_status}"


# ---------------------------------------------------------------- Returns
class ReturnRequest(TimeStampedModel):
    """A customer asks to return items after delivery, within the return window (FR-32)."""

    class Status(models.TextChoices):
        REQUESTED = "requested", "Requested"
        APPROVED = "approved", "Approved"
        REJECTED = "rejected", "Rejected"
        RECEIVED = "received", "Item received by vendor"
        REFUNDED = "refunded", "Refunded"

    vendor_order = models.ForeignKey(VendorOrder, on_delete=models.CASCADE, related_name="return_requests")
    customer = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="return_requests"
    )
    reason = models.TextField()
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.REQUESTED, db_index=True)
    refund_amount = models.DecimalField(**MONEY)
    response_note = models.TextField(blank=True, help_text="Vendor/admin reply to the customer")
    resolved_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return f"Return for {self.vendor_order} ({self.status})"

    def calculate_refund(self):
        """Refund = sum of returned quantity × unit price paid (shipping is not refunded)."""
        self.refund_amount = sum((ri.quantity * ri.order_item.unit_price for ri in self.items.all()), ZERO)


class ReturnRequestItem(models.Model):
    return_request = models.ForeignKey(ReturnRequest, on_delete=models.CASCADE, related_name="items")
    order_item = models.ForeignKey(OrderItem, on_delete=models.PROTECT, related_name="return_items")
    quantity = models.PositiveIntegerField(validators=[MinValueValidator(1)])

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["return_request", "order_item"], name="one_line_per_item_per_return"),
        ]

    def __str__(self):
        return f"{self.quantity} × {self.order_item.display_name}"

    def clean(self):
        if self.order_item_id and self.return_request_id:
            if self.order_item.vendor_order_id != self.return_request.vendor_order_id:
                raise ValidationError({"order_item": "This item is not part of the vendor order."})
            if self.quantity and self.quantity > self.order_item.quantity:
                raise ValidationError({"quantity": "You cannot return more than you bought."})
