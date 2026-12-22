"""Read-only report queries for the vendor dashboard (FR-41) and the admin reports (FR-42).

The dashboard has no tables of its own: it only reads other apps' data.
"""
from datetime import timedelta
from decimal import Decimal

from django.conf import settings
from django.db.models import Count, F, Q, Sum
from django.db.models.functions import Coalesce, TruncDate
from django.utils import timezone

from catalog.models import Product, ProductVariant
from orders.models import Order, OrderItem, VendorOrder
from payments.models import Payout, Refund
from subscriptions.models import CustomerSubscription
from vendors.models import Vendor

ZERO = Decimal("0.00")
LOW_STOCK_THRESHOLD = 5
PERIODS = {"7d": 7, "30d": 30, "90d": 90, "all": None}

S = VendorOrder.Status
# Vendor orders that count as a sale (money received or COD confirmed, not cancelled/refunded)
SOLD = [S.PAID, S.CONFIRMED, S.PROCESSING, S.SHIPPED, S.DELIVERED, S.COMPLETED]


def money(value):
    return str((value or ZERO).quantize(Decimal("0.01")))


def _since(period):
    days = PERIODS.get(period, 30)
    return timezone.now() - timedelta(days=days) if days else None


# ---------------------------------------------------------------- Vendor
def vendor_stats(vendor, period="30d"):
    since = _since(period)
    sold = VendorOrder.objects.filter(vendor=vendor, status__in=SOLD)
    if since:
        sold = sold.filter(created_at__gte=since)

    totals = sold.aggregate(
        sales=Coalesce(Sum("subtotal"), ZERO),
        orders=Count("id"),
    )
    orders_to_ship = VendorOrder.objects.filter(
        vendor=vendor, status__in=[S.PAID, S.CONFIRMED, S.PROCESSING]
    ).count()

    # Earnings (all time): paid out = paid payouts minus reversals; pending = sold orders not paid out yet
    paid_out = Payout.objects.filter(vendor=vendor, status=Payout.Status.PAID).aggregate(
        v=Coalesce(Sum(F("amount") - F("reversed_amount")), ZERO)
    )["v"]
    pending = (
        VendorOrder.objects.filter(vendor=vendor, status__in=SOLD)
        .exclude(payouts__status=Payout.Status.PAID)
        .aggregate(v=Coalesce(Sum("vendor_earning"), ZERO))["v"]
    )

    low_products = (
        Product.objects.filter(vendor=vendor, status=Product.Status.PUBLISHED, stock__lte=LOW_STOCK_THRESHOLD)
        .exclude(variants__is_active=True)
        .values("id", "title", "stock")[:20]
    )
    low_variants = ProductVariant.objects.filter(
        product__vendor=vendor, product__status=Product.Status.PUBLISHED, is_active=True, stock__lte=LOW_STOCK_THRESHOLD
    ).values("id", "product_id", "product__title", "name", "stock")[:20]

    items = OrderItem.objects.filter(vendor_order__in=sold)
    top_products = (
        items.values("product_id", "title_snapshot")
        .annotate(sold=Sum("quantity"), revenue=Sum("line_total"))
        .order_by("-sold")[:5]
    )
    by_day = (
        sold.annotate(date=TruncDate("created_at"))
        .values("date")
        .annotate(total=Sum("subtotal"), orders=Count("id"))
        .order_by("date")
    )

    return {
        "period": period if period in PERIODS else "30d",
        "sales_total": money(totals["sales"]),
        "order_count": totals["orders"],
        "orders_to_ship": orders_to_ship,
        "earnings": {"pending": money(pending), "paid_out": money(paid_out)},
        "payouts_enabled": vendor.payouts_enabled,
        "low_stock": [
            *({"product_id": p["id"], "title": p["title"], "variant": None, "stock": p["stock"]} for p in low_products),
            *(
                {"product_id": v["product_id"], "title": v["product__title"], "variant": v["name"], "stock": v["stock"]}
                for v in low_variants
            ),
        ],
        "top_products": [
            {"product_id": t["product_id"], "title": t["title_snapshot"], "sold": t["sold"], "revenue": money(t["revenue"])}
            for t in top_products
        ],
        "sales_by_day": [{"date": d["date"].isoformat(), "total": money(d["total"]), "orders": d["orders"]} for d in by_day],
        "rating_avg": money(vendor.rating_avg),
        "review_count": vendor.review_count,
    }


# ---------------------------------------------------------------- Admin
def active_subscriber_count():
    now = timezone.now()
    CS = CustomerSubscription.Status
    grace_start = now - timedelta(days=settings.MEMBERSHIP_GRACE_DAYS)
    return CustomerSubscription.objects.filter(
        Q(status__in=[CS.ACTIVE, CS.TRIALING], current_period_end__gt=now)
        | Q(status=CS.PAST_DUE, past_due_since__gt=grace_start)
    ).count()


def admin_report(date_from, date_to):
    """date_from / date_to are dates (inclusive)."""
    orders = Order.objects.filter(
        created_at__date__gte=date_from, created_at__date__lte=date_to, status__in=[Order.Status.PLACED, Order.Status.COMPLETED]
    )
    sold_parts = VendorOrder.objects.filter(order__in=orders, status__in=SOLD)
    refunds = Refund.objects.filter(
        status=Refund.Status.SUCCEEDED, created_at__date__gte=date_from, created_at__date__lte=date_to
    )
    return {
        "from": date_from.isoformat(),
        "to": date_to.isoformat(),
        "gmv": money(orders.aggregate(v=Coalesce(Sum("grand_total"), ZERO))["v"]),
        "orders": orders.count(),
        "member_orders": orders.filter(is_member_order=True).count(),
        "commission_earned": money(sold_parts.aggregate(v=Coalesce(Sum("commission"), ZERO))["v"]),
        "refunds_total": money(refunds.aggregate(v=Coalesce(Sum("amount"), ZERO))["v"]),
        "active_subscribers": active_subscriber_count(),
        "new_vendors": Vendor.objects.filter(created_at__date__gte=date_from, created_at__date__lte=date_to).count(),
        "vendors_pending": Vendor.objects.filter(status=Vendor.Status.PENDING).count(),
        "payouts_pending": money(
            Payout.objects.filter(status=Payout.Status.PENDING).aggregate(v=Coalesce(Sum("amount"), ZERO))["v"]
        ),
    }
