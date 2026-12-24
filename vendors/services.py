"""New-seller limits (FR-6) and Stripe Connect onboarding (FR-7)."""
from django.conf import settings

from core.stripe_client import call, get_stripe


def completed_order_count(vendor):
    return vendor.orders.filter(status="completed").count()  # orders.VendorOrder.Status.COMPLETED


def listing_limit(vendor):
    """Max active (published) listings, or None when the seller has no limit any more.

    New sellers may publish NEW_SELLER_LISTING_LIMIT products until NEW_SELLER_ORDERS_TO_UNLOCK orders are completed.
    """
    if completed_order_count(vendor) >= settings.NEW_SELLER_ORDERS_TO_UNLOCK:
        return None
    return settings.NEW_SELLER_LISTING_LIMIT


def active_listings(vendor, exclude_pk=None):
    qs = vendor.products.filter(status="published")  # catalog.Product.Status.PUBLISHED
    if exclude_pk:
        qs = qs.exclude(pk=exclude_pk)
    return qs.count()


# ---------------------------------------------------------------- Stripe Connect
def onboarding_link(vendor):
    """Create the Express account on first use, then return a fresh Account Link URL."""
    stripe = get_stripe()
    if not vendor.stripe_account_id:
        account = call(
            stripe.Account.create,
            type="express",
            email=vendor.user.email,
            business_profile={"name": vendor.store_name},
            capabilities={"transfers": {"requested": True}},
            metadata={"vendor_id": vendor.pk},
        )
        vendor.stripe_account_id = account["id"]
        vendor.save(update_fields=["stripe_account_id", "updated_at"])
    link = call(
        stripe.AccountLink.create,
        account=vendor.stripe_account_id,
        refresh_url=f"{settings.FRONTEND_URL}/vendor/payouts?refresh=1",
        return_url=f"{settings.FRONTEND_URL}/vendor/payouts?done=1",
        type="account_onboarding",
    )
    return link["url"]


def refresh_payout_status(vendor):
    """Ask Stripe whether payouts are enabled (the account.updated webhook does the same)."""
    if not vendor.stripe_account_id:
        return vendor
    stripe = get_stripe()
    account = call(stripe.Account.retrieve, vendor.stripe_account_id)
    enabled = bool(account.get("payouts_enabled"))
    if enabled != vendor.payouts_enabled:
        vendor.payouts_enabled = enabled
        vendor.save(update_fields=["payouts_enabled", "updated_at"])
    return vendor
