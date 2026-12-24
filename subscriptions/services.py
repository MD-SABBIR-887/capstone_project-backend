"""Stripe Billing: Checkout (subscription mode), the Customer Portal, and syncing subscriptions from webhooks."""
from datetime import datetime, timezone as dt_timezone

from django.conf import settings

from core.stripe_client import call, get_stripe

from .models import CustomerSubscription, SubscriptionPlan


def get_or_create_customer(user):
    stripe = get_stripe()
    if not user.stripe_customer_id:
        customer = call(
            stripe.Customer.create,
            email=user.email,
            name=user.get_full_name() or None,
            metadata={"user_id": user.pk},
        )
        user.stripe_customer_id = customer["id"]
        user.save(update_fields=["stripe_customer_id"])
    return user.stripe_customer_id


def checkout_url(user, plan):
    stripe = get_stripe()
    params = dict(
        mode="subscription",
        customer=get_or_create_customer(user),
        line_items=[{"price": plan.stripe_price_id, "quantity": 1}],
        client_reference_id=str(user.pk),
        metadata={"user_id": user.pk, "plan_id": plan.pk},
        subscription_data={"metadata": {"user_id": user.pk, "plan_id": plan.pk}},
        success_url=f"{settings.FRONTEND_URL}/membership/success?session_id={{CHECKOUT_SESSION_ID}}",
        cancel_url=f"{settings.FRONTEND_URL}/membership",
    )
    if plan.trial_days:
        params["subscription_data"]["trial_period_days"] = plan.trial_days
    return call(stripe.checkout.Session.create, **params)["url"]


def portal_url(user):
    stripe = get_stripe()
    session = call(
        stripe.billing_portal.Session.create,
        customer=get_or_create_customer(user),
        return_url=f"{settings.FRONTEND_URL}/account/membership",
    )
    return session["url"]


# ---------------------------------------------------------------- Webhook sync
def _ts(value):
    return datetime.fromtimestamp(value, tz=dt_timezone.utc) if value else None


def sync_subscription(data):
    """Create or update the CustomerSubscription from a Stripe subscription object (a plain dict).

    Newer Stripe API versions keep current_period_* on the subscription item, older ones on the subscription.
    Returns the CustomerSubscription, or None when the user cannot be found.
    """
    from accounts.models import User

    items = (data.get("items") or {}).get("data") or [{}]
    item = items[0]
    price_id = (item.get("price") or {}).get("id")
    metadata = data.get("metadata") or {}

    sub = CustomerSubscription.objects.filter(stripe_subscription_id=data["id"]).select_related("user").first()
    user = sub.user if sub else None
    if user is None and metadata.get("user_id"):
        user = User.objects.filter(pk=metadata["user_id"]).first()
    if user is None and data.get("customer"):
        user = User.objects.filter(stripe_customer_id=data["customer"]).first()
    if user is None:
        return None

    plan = SubscriptionPlan.objects.filter(stripe_price_id=price_id).first() if price_id else None
    if plan is None and metadata.get("plan_id"):
        plan = SubscriptionPlan.objects.filter(pk=metadata["plan_id"]).first()

    if sub is None:
        sub = CustomerSubscription.objects.filter(user=user).first()
    if sub is None:
        if plan is None:
            return None
        sub = CustomerSubscription(user=user, plan=plan)

    if plan is not None:
        sub.plan = plan
    sub.stripe_subscription_id = data["id"]
    sub.status = data.get("status") or sub.status
    sub.current_period_start = _ts(data.get("current_period_start") or item.get("current_period_start"))
    sub.current_period_end = _ts(data.get("current_period_end") or item.get("current_period_end"))
    sub.trial_end = _ts(data.get("trial_end"))
    sub.cancel_at_period_end = bool(data.get("cancel_at_period_end"))
    if data.get("canceled_at"):
        sub.canceled_at = _ts(data["canceled_at"])
    sub.save()
    return sub
