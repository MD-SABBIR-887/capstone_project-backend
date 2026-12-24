"""Celery tasks that send the notification emails (FR-44).

Tasks take IDs (not objects) and load fresh data, so they work in a separate worker.
Failures are retried with back-off (network/email provider problems).
"""
from celery import shared_task

from .emails import send_email

RETRY = dict(autoretry_for=(Exception,), retry_backoff=True, retry_backoff_max=600, max_retries=5)


@shared_task(**RETRY)
def send_verification_email(user_id):
    from django.conf import settings

    from accounts.tokens import make_email_key
    from accounts.models import User

    user = User.objects.get(pk=user_id)
    if user.email_verified:
        return 0
    context = {"user": user, "key": make_email_key(user), "days": settings.EMAIL_VERIFY_DAYS}
    return send_email(user.email, "verify_email", context)


@shared_task(**RETRY)
def send_password_reset(user_id):
    from django.contrib.auth.tokens import default_token_generator
    from django.utils.encoding import force_bytes
    from django.utils.http import urlsafe_base64_encode

    from accounts.models import User

    user = User.objects.get(pk=user_id)
    context = {
        "user": user,
        "uid": urlsafe_base64_encode(force_bytes(user.pk)),
        "token": default_token_generator.make_token(user),
    }
    return send_email(user.email, "password_reset", context)


@shared_task(**RETRY)
def send_order_confirmation(order_id):
    from orders.models import Order

    order = Order.objects.prefetch_related("vendor_orders__items", "vendor_orders__vendor").get(pk=order_id)
    return send_email(order.email, "order_confirmation", {"order": order})


@shared_task(**RETRY)
def send_order_status_update(status_log_id):
    from orders.models import VendorOrderStatusLog

    log = VendorOrderStatusLog.objects.select_related("vendor_order__order", "vendor_order__vendor").get(pk=status_log_id)
    vendor_order = log.vendor_order
    return send_email(
        vendor_order.order.email,
        "order_status",
        {"order": vendor_order.order, "vendor_order": vendor_order, "status": vendor_order.get_status_display(), "log": log},
    )


@shared_task(**RETRY)
def send_vendor_new_order(vendor_order_id):
    from orders.models import VendorOrder

    vendor_order = VendorOrder.objects.select_related("order", "vendor__user").prefetch_related("items").get(pk=vendor_order_id)
    return send_email(vendor_order.vendor.user.email, "vendor_new_order", {"vendor_order": vendor_order})


@shared_task(**RETRY)
def send_vendor_status(vendor_id):
    from vendors.models import Vendor

    vendor = Vendor.objects.select_related("user").get(pk=vendor_id)
    return send_email(vendor.user.email, f"vendor_{vendor.status}", {"vendor": vendor})


@shared_task(**RETRY)
def send_subscription_update(subscription_id, event):
    """event: started | renewed | payment_failed | canceled"""
    from subscriptions.models import CustomerSubscription

    sub = CustomerSubscription.objects.select_related("user", "plan").get(pk=subscription_id)
    return send_email(sub.user.email, f"subscription_{event}", {"subscription": sub, "plan": sub.plan})


@shared_task(**RETRY)
def send_payout_sent(payout_id):
    from payments.models import Payout

    payout = Payout.objects.select_related("vendor__user", "vendor_order__order").get(pk=payout_id)
    return send_email(payout.vendor.user.email, "payout_sent", {"payout": payout})
