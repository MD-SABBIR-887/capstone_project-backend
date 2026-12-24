"""Find the request's cart and price it on the server (FR-23). Checkout uses the same pricing."""
import uuid
from dataclasses import dataclass
from decimal import Decimal

from catalog.models import Product
from catalog.pricing import buyer_pricing
from core.utils import absolute_url, money
from locations.models import Upazila

from .models import Cart

ZERO = Decimal("0.00")
DEFAULT_ZONE = Upazila.DeliveryZone.OUTSIDE_DHAKA  # highest fee: a safe estimate until an address is chosen


def resolve_cart(request, create=True):
    """Logged-in user -> their cart. Guest -> the cart named by the X-Cart-Token header (or a new one)."""
    if request.user.is_authenticated:
        cart, _ = Cart.objects.get_or_create(user=request.user)
        return cart
    token = request.headers.get("X-Cart-Token")
    if token:
        try:
            cart = Cart.objects.filter(token=uuid.UUID(token), user__isnull=True).first()
        except ValueError:
            cart = None
        if cart:
            return cart
    return Cart.objects.create() if create else None


def guess_zone(request):
    zone = request.query_params.get("zone")
    if zone in Upazila.DeliveryZone.values:
        return zone
    if request.user.is_authenticated:
        address = request.user.addresses.filter(is_default=True).select_related("upazila").first()
        if address:
            return address.upazila.delivery_zone
    return DEFAULT_ZONE


@dataclass
class Line:
    item: object
    product: object
    variant: object
    quantity: int
    unit_price: Decimal
    regular_price: Decimal

    @property
    def line_total(self):
        return self.unit_price * self.quantity

    @property
    def discount(self):
        return max(self.regular_price - self.unit_price, ZERO) * self.quantity


def price_cart(cart, user, fix=True):
    """Re-check every item against the catalog and price it for this user.

    Items that are no longer visible (FR-21) or are sold out are removed; quantities above the stock are reduced.
    With fix=False nothing is changed in the database (used to detect changes at checkout).
    Returns (lines, warnings).
    """
    member, discount = buyer_pricing(user)
    items = list(cart.items.select_related("product__vendor", "variant").prefetch_related("product__images", "product__variants"))
    visible = set(
        Product.objects.visible_to(user).filter(pk__in=[i.product_id for i in items]).values_list("pk", flat=True)
    )
    lines, warnings = [], []
    for item in items:
        product, variant = item.product, item.variant
        name = f"{product.title} — {variant.name}" if variant else product.title
        has_variants = any(v.is_active for v in product.variants.all())
        if product.pk not in visible or (variant and not variant.is_active) or (variant is None and has_variants):
            warnings.append(f"'{name}' is no longer available and was removed.")
            if fix:
                item.delete()
            continue
        available = variant.stock if variant else product.stock
        if available <= 0:
            warnings.append(f"'{name}' is sold out and was removed.")
            if fix:
                item.delete()
            continue
        quantity = item.quantity
        if quantity > available:
            warnings.append(f"Only {available} left of '{name}' — quantity reduced.")
            quantity = available
            if fix:
                item.quantity = available
                item.save(update_fields=["quantity", "updated_at"])
        source = variant or product
        lines.append(Line(item, product, variant, quantity, source.unit_price(member, discount), source.price))
    return lines, warnings


def group_by_vendor(lines, zone):
    groups = {}
    for line in lines:
        groups.setdefault(line.product.vendor_id, {"vendor": line.product.vendor, "lines": []})["lines"].append(line)
    for group in groups.values():
        group["subtotal"] = sum((l.line_total for l in group["lines"]), ZERO)
        group["discount"] = sum((l.discount for l in group["lines"]), ZERO)
        group["shipping"] = group["vendor"].shipping_fee_for(zone)
    return list(groups.values())


def cart_payload(cart, request, zone=None, warnings=None):
    """The full cart response (GET cart/ and every cart change)."""
    user = request.user
    lines, found = price_cart(cart, user)
    warnings = [*(warnings or []), *found]
    zone = zone or guess_zone(request)
    groups = group_by_vendor(lines, zone)
    member, _ = buyer_pricing(user)

    def item_json(line):
        image = next(iter(line.product.images.all()), None)
        return {
            "id": line.item.id,
            "product": {
                "id": line.product.id, "slug": line.product.slug, "title": line.product.title,
                "image": absolute_url(request, image.image) if image else None,
                "condition": line.product.condition,
            },
            "variant": {"id": line.variant.id, "name": line.variant.name} if line.variant else None,
            "quantity": line.quantity,
            "unit_price": money(line.unit_price),
            "regular_price": money(line.regular_price),
            "line_total": money(line.line_total),
            "in_stock": True,
        }

    subtotal = sum((g["subtotal"] for g in groups), ZERO)
    shipping = sum((g["shipping"] for g in groups), ZERO)
    return {
        "cart_token": str(cart.token),
        "delivery_zone": zone,
        "groups": [
            {
                "store": {"name": g["vendor"].store_name, "slug": g["vendor"].slug},
                "items": [item_json(l) for l in g["lines"]],
                "subtotal": money(g["subtotal"]),
                "shipping": money(g["shipping"]),
            }
            for g in groups
        ],
        "item_count": sum(l.quantity for l in lines),
        "subtotal": money(subtotal),
        "discount_total": money(sum((g["discount"] for g in groups), ZERO)),
        "shipping_total": money(shipping),
        "grand_total": money(subtotal + shipping),
        "is_member_pricing": member,
        "warnings": warnings,
    }
