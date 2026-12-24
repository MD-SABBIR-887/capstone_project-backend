"""Refunds (FR-36), cash-on-delivery collection and vendor earnings (FR-35)."""
from decimal import Decimal

from django.db import transaction
from django.db.models import F, Sum
from django.db.models.functions import Coalesce
from django.utils import timezone
from rest_framework.exceptions import ValidationError

from core.stripe_client import StripeFailed, call, get_stripe, to_minor

from .models import Payment, Payout, Refund

ZERO = Decimal("0.00")
# VendorOrder statuses that count as a sale (same list as dashboard.services.SOLD)
SOLD = ["paid", "confirmed", "processing", "shipped", "delivered", "completed"]


def card_payment(order):
    return order.payments.filter(method=Payment.Method.CARD, status=Payment.Status.SUCCEEDED).first()


def vendor_order_charge(vendor_order):
    """What the customer paid for this vendor's part: items + shipping, minus what was already refunded."""
    refunded = vendor_order.refunds.filter(status=Refund.Status.SUCCEEDED).aggregate(v=Coalesce(Sum("amount"), ZERO))["v"]
    return max(vendor_order.subtotal + vendor_order.shipping - refunded, ZERO)


def update_order_payment_status(payment):
    order = payment.order
    if payment.refunded_amount <= 0:
        return
    order.payment_status = (
        order.PaymentStatus.REFUNDED if payment.refunded_amount >= payment.amount else order.PaymentStatus.PARTIALLY_REFUNDED
    )
    order.save(update_fields=["payment_status", "updated_at"])


def refund(payment, amount, vendor_order=None, reason="", by=None, return_request=None):
    """Refund `amount` of a card payment through Stripe and record it. Raises a 400/502/503 API error on failure."""
    amount = Decimal(amount).quantize(Decimal("0.01"))
    if amount <= 0:
        raise ValidationError({"amount": ["The amount must be more than 0."]})
    if amount > payment.refundable_amount:
        raise ValidationError({"amount": [f"At most {payment.refundable_amount} can be refunded."]})
    stripe = get_stripe()
    record = Refund.objects.create(
        payment=payment, vendor_order=vendor_order, return_request=return_request,
        amount=amount, reason=reason[:255], created_by=by,
    )
    try:
        result = call(
            stripe.Refund.create,
            payment_intent=payment.stripe_payment_intent_id,
            amount=to_minor(amount),
            metadata={"order_number": payment.order.number, "refund_id": record.pk},
        )
    except StripeFailed:
        record.status = Refund.Status.FAILED
        record.save(update_fields=["status", "updated_at"])
        raise
    with transaction.atomic():
        record.stripe_refund_id = result["id"]
        record.status = Refund.Status.SUCCEEDED if result.get("status") in ("succeeded", "pending") else Refund.Status.PENDING
        record.save(update_fields=["stripe_refund_id", "status", "updated_at"])
        Payment.objects.filter(pk=payment.pk).update(refunded_amount=F("refunded_amount") + amount)
        payment.refresh_from_db()
        update_order_payment_status(payment)
    return record


def mark_cod_collected(order):
    """When every live part of a cash-on-delivery order is delivered, the cash is in: mark the payment paid."""
    if order.payment_method != order.PaymentMethod.COD or order.payment_status == order.PaymentStatus.PAID:
        return
    live = order.vendor_orders.exclude(status__in=["cancelled", "refunded"])
    if not live.exists() or live.exclude(status__in=["delivered", "completed"]).exists():
        return
    payment = order.payments.filter(method=Payment.Method.COD).first()
    if payment:
        payment.amount = sum((vo.subtotal + vo.shipping for vo in live), ZERO)
        payment.save(update_fields=["amount", "updated_at"])
        payment.mark_succeeded()
    order.payment_status = order.PaymentStatus.PAID
    order.paid_at = timezone.now()
    order.save(update_fields=["payment_status", "paid_at", "updated_at"])


def vendor_earnings(vendor):
    from orders.models import VendorOrder

    paid_out = Payout.objects.filter(vendor=vendor, status=Payout.Status.PAID).aggregate(
        v=Coalesce(Sum(F("amount") - F("reversed_amount")), ZERO)
    )["v"]
    pending = (
        VendorOrder.objects.filter(vendor=vendor, status__in=SOLD)
        .exclude(payouts__status=Payout.Status.PAID)
        .aggregate(v=Coalesce(Sum("vendor_earning"), ZERO))["v"]
    )
    return pending, paid_out
