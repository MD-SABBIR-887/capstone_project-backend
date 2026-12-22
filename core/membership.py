"""Membership check shared by catalog, cart and checkout (plan.md "Core rule: who sees a product").

The rule itself lives in subscriptions.models.CustomerSubscription.grants_benefits:
active/trialing until the period ends, or past_due until the grace period ends (FR-18, FR-19).
"""


def get_active_subscription(user):
    """Return the user's subscription if it currently gives member benefits, else None."""
    if user is None or not getattr(user, "is_authenticated", False):
        return None
    sub = getattr(user, "subscription", None)  # missing reverse 1:1 raises AttributeError -> None
    if sub is not None and sub.grants_benefits:
        return sub
    return None


def is_active_member(user):
    return get_active_subscription(user) is not None


def member_discount_percent(user):
    """The plan's member discount for this user, or None for non-members."""
    sub = get_active_subscription(user)
    return sub.member_discount_percent if sub else None
