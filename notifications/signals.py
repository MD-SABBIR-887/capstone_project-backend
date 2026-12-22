"""When to send which email (FR-44). Other apps do not call notifications; we listen to their signals.

Every task is queued with transaction.on_commit, so no email goes out for a change that was rolled back,
and the worker always finds the saved row.
"""
from django.db import transaction
from django.db.models.signals import post_save, pre_save
from django.dispatch import receiver

from orders.models import VendorOrder, VendorOrderStatusLog
from orders.signals import order_placed
from payments.models import Payout
from subscriptions.models import CustomerSubscription
from vendors.models import Vendor

from . import tasks

# Statuses the customer hears about (paid/confirmed are covered by the order confirmation email).
CUSTOMER_STATUS_EMAILS = {
    VendorOrder.Status.PROCESSING,
    VendorOrder.Status.SHIPPED,
    VendorOrder.Status.DELIVERED,
    VendorOrder.Status.CANCELLED,
    VendorOrder.Status.REFUNDED,
}
NEW_ORDER_STATUSES = {VendorOrder.Status.PAID, VendorOrder.Status.CONFIRMED}


def queue(task, *args):
    transaction.on_commit(lambda: task.delay(*args))


def remember_old(sender, instance, fields):
    """Store the saved values of `fields` on the instance, to detect changes in post_save."""
    if instance.pk is None:
        instance._old = {}
        return
    instance._old = sender.objects.filter(pk=instance.pk).values(*fields).first() or {}


# ---------------------------------------------------------------- Orders
@receiver(order_placed)
def on_order_placed(sender, order, **kwargs):
    queue(tasks.send_order_confirmation, order.pk)


@receiver(post_save, sender=VendorOrderStatusLog)
def on_vendor_order_status(sender, instance, created, raw=False, **kwargs):
    if not created or raw:
        return
    if instance.to_status in NEW_ORDER_STATUSES:
        queue(tasks.send_vendor_new_order, instance.vendor_order_id)
    elif instance.to_status in CUSTOMER_STATUS_EMAILS:
        queue(tasks.send_order_status_update, instance.pk)


# ---------------------------------------------------------------- Vendors
@receiver(pre_save, sender=Vendor)
def vendor_pre_save(sender, instance, raw=False, **kwargs):
    if not raw:
        remember_old(sender, instance, ["status"])


@receiver(post_save, sender=Vendor)
def on_vendor_status(sender, instance, created, raw=False, **kwargs):
    if raw:
        return
    if created or getattr(instance, "_old", {}).get("status") != instance.status:
        queue(tasks.send_vendor_status, instance.pk)


# ---------------------------------------------------------------- Subscriptions
@receiver(pre_save, sender=CustomerSubscription)
def subscription_pre_save(sender, instance, raw=False, **kwargs):
    if not raw:
        remember_old(sender, instance, ["status", "current_period_end"])


@receiver(post_save, sender=CustomerSubscription)
def on_subscription_change(sender, instance, created, raw=False, **kwargs):
    if raw:
        return
    S = CustomerSubscription.Status
    old = getattr(instance, "_old", {})
    old_status, new_status = old.get("status"), instance.status
    active = (S.ACTIVE, S.TRIALING)

    event = None
    if new_status in active and old_status not in active:
        event = "started"
    elif new_status == S.ACTIVE and old_status == S.ACTIVE and old.get("current_period_end") != instance.current_period_end:
        event = "renewed"
    elif new_status == S.PAST_DUE and old_status != S.PAST_DUE:
        event = "payment_failed"
    elif new_status == S.CANCELED and old_status != S.CANCELED:
        event = "canceled"
    if event:
        queue(tasks.send_subscription_update, instance.pk, event)


# ---------------------------------------------------------------- Payouts
@receiver(pre_save, sender=Payout)
def payout_pre_save(sender, instance, raw=False, **kwargs):
    if not raw:
        remember_old(sender, instance, ["status"])


@receiver(post_save, sender=Payout)
def on_payout_paid(sender, instance, created, raw=False, **kwargs):
    if raw:
        return
    if instance.status == Payout.Status.PAID and getattr(instance, "_old", {}).get("status") != Payout.Status.PAID:
        queue(tasks.send_payout_sent, instance.pk)
