"""The price rule as a database expression, so lists can filter and sort by the price THIS user pays.

Non-members pay `price`. Members pay `member_price` when set, else `price` minus the plan's member discount
(same rule as catalog.models.member_unit_price).
"""
from decimal import Decimal

from django.db.models import DecimalField, ExpressionWrapper, F, Value
from django.db.models.functions import Coalesce, Round

from core.membership import is_active_member, member_discount_percent

PRICE_FIELD = DecimalField(max_digits=10, decimal_places=2)


def buyer_pricing(user):
    """(is_member, discount_percent) for the current user."""
    member = is_active_member(user)
    return member, (member_discount_percent(user) if member else None)


def with_your_price(qs, member, discount):
    """Annotate `your_price_db` on a Product queryset."""
    if not member:
        return qs.annotate(your_price_db=F("price"))
    factor = (Decimal("100") - Decimal(str(discount or 0))) / Decimal("100")
    discounted = Round(ExpressionWrapper(F("price") * Value(factor), output_field=PRICE_FIELD), 2)
    return qs.annotate(your_price_db=Coalesce(F("member_price"), discounted, output_field=PRICE_FIELD))
