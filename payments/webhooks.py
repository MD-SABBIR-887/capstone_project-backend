"""What each Stripe event does (backend/api.md "payments"). Handlers get the event as a plain dict.

Every handler must be safe to run twice: Stripe can send the same event again, and WebhookEvent only skips
events that were processed successfully.
"""
import logging

from django.db import transaction

from core.stripe_client import call, from_minor, get_stripe
from orders.models import Order
from orders.services import reserve_stock
from subscriptions.models import CustomerSubscription
from subscriptions.services import sync_subscription
from vendors.models import Vendor

from .models import Payment
from .services import update_order_payment_status

log = logging.getLogger(__name__)


def _payment_for_intent(intent):
    return Payment.objects.select_related("order").filter(stripe_payment_intent_id=intent["id"]).first()


# ---------------------------------------------------------------- Order payments
@transaction.atomic
def payment_intent_succeeded(obj):
    payment = _payment_for_intent(obj)
    if payment is None:
        log.warning("payment_intent.succeeded for unknown intent %s", obj["id"])
        return
    order = Order.objects.select_for_update().get(pk=payment.order_id)
    if payment.status != Payment.Status.SUCCEEDED:
        payment.mark_succeeded(charge_id=obj.get("latest_charge") or "")
    if order.status == Order.Status.PENDING_PAYMENT:
        reserve_stock(order)
        order.mark_placed(paid=True)  # vendor parts -> paid, emails go out


def payment_intent_failed(obj):
    payment = _payment_for_intent(obj)
    if payment is None or payment.status == Payment.Status.SUCCEEDED:
        return
    error = obj.get("last_payment_error") or {}
    payment.mark_failed(error.get("message") or "Payment failed")
    order = payment.order
    if order.payment_status == Order.PaymentStatus.UNPAID:
        order.payment_status = Order.PaymentStatus.FAILED
        order.save(update_fields=["payment_status", "updated_at"])


def charge_refunded(obj):
    intent_id = obj.get("payment_intent")
    payment = Payment.objects.select_related("order").filter(stripe_payment_intent_id=intent_id).first() if intent_id else None
    if payment is None:
        return
    payment.refunded_amount = min(from_minor(obj.get("amount_refunded")), payment.amount)
    payment.save(update_fields=["refunded_amount", "updated_at"])
    update_order_payment_status(payment)


# ---------------------------------------------------------------- Subscriptions
def _retrieve_subscription(sub_id):
    stripe = get_stripe()
    return call(stripe.Subscription.retrieve, sub_id)


def _invoice_subscription_id(invoice):
    """Older API versions: invoice.subscription. Newer: invoice.parent.subscription_details.subscription."""
    sub = invoice.get("subscription")
    if not sub:
        details = ((invoice.get("parent") or {}).get("subscription_details") or {})
        sub = details.get("subscription")
    return sub.get("id") if isinstance(sub, dict) else sub


def checkout_session_completed(obj):
    if obj.get("mode") != "subscription" or not obj.get("subscription"):
        return
    data = _retrieve_subscription(obj["subscription"])
    # The session knows the user and plan even if the subscription metadata is missing.
    data.setdefault("metadata", {})
    data["metadata"].setdefault("user_id", obj.get("client_reference_id") or (obj.get("metadata") or {}).get("user_id"))
    data["metadata"].setdefault("plan_id", (obj.get("metadata") or {}).get("plan_id"))
    sync_subscription(data)


def subscription_changed(obj):
    sync_subscription(obj)


def invoice_paid(obj):
    sub_id = _invoice_subscription_id(obj)
    if sub_id:
        sync_subscription(_retrieve_subscription(sub_id))


def invoice_payment_failed(obj):
    sub_id = _invoice_subscription_id(obj)
    if not sub_id:
        return
    try:
        sync_subscription(_retrieve_subscription(sub_id))
    except Exception:  # could not ask Stripe: at least start the grace period (FR-19)
        log.exception("Could not fetch subscription %s; marking it past_due", sub_id)
        sub = CustomerSubscription.objects.filter(stripe_subscription_id=sub_id).first()
        if sub and sub.status != CustomerSubscription.Status.PAST_DUE:
            sub.status = CustomerSubscription.Status.PAST_DUE
            sub.save()


# ---------------------------------------------------------------- Connect
def account_updated(obj):
    enabled = bool(obj.get("payouts_enabled"))
    Vendor.objects.filter(stripe_account_id=obj["id"]).exclude(payouts_enabled=enabled).update(payouts_enabled=enabled)


PLATFORM_HANDLERS = {
    "payment_intent.succeeded": payment_intent_succeeded,
    "payment_intent.payment_failed": payment_intent_failed,
    "charge.refunded": charge_refunded,
    "checkout.session.completed": checkout_session_completed,
    "customer.subscription.created": subscription_changed,
    "customer.subscription.updated": subscription_changed,
    "customer.subscription.deleted": subscription_changed,
    "invoice.paid": invoice_paid,
    "invoice.payment_failed": invoice_payment_failed,
}
CONNECT_HANDLERS = {
    "account.updated": account_updated,
}
