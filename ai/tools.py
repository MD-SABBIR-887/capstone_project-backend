"""The 3 tools Gemini may call (plan.md FR-49). They only read our database.

build_tools(user) returns plain Python functions bound to the current user, so search_products respects
members-only rules (visible_to). The google-genai SDK reads each function's name, type hints and docstring
to describe it to Gemini, then runs it when Gemini asks (automatic function calling).

Rules: no default argument values (Gemini rejects them in declarations), no personal data in results (FR-52).
"""
from decimal import Decimal
from statistics import median

from django.db.models import Q

from catalog.models import Category, Product
from core.membership import is_active_member, member_discount_percent
from reviews.models import SellerReview
from vendors.models import Vendor

MAX_PRODUCTS = 5
MAX_REVIEW_TEXTS = 30
PRICE_SAMPLE = 500


def _keyword_filter(keywords):
    """Every word must appear in the title or description."""
    q = Q()
    for word in (keywords or "").split()[:8]:
        q &= Q(title__icontains=word) | Q(description__icontains=word)
    return q


def _category_ids(category):
    if not category:
        return None
    cat = Category.objects.filter(is_active=True).filter(Q(slug__iexact=category) | Q(name__iexact=category)).first()
    if cat is None:
        cat = Category.objects.filter(is_active=True, name__icontains=category).first()
    return cat.descendant_ids() if cat else []


def _money(value):
    return float(Decimal(value).quantize(Decimal("0.01")))


def build_tools(user):
    """Return (tools, found_product_ids). found_product_ids collects the products shown to Gemini, in order."""
    member = is_active_member(user)
    discount = member_discount_percent(user)
    found_product_ids = []

    def search_products(keywords: str, category: str, max_price: float, condition: str) -> dict:
        """Search the shop's products that this customer is allowed to see.

        Args:
            keywords: Words describing the product, e.g. "cotton t-shirt". Use "" to search by category only.
            category: Category name, e.g. "Clothing". Use "" for any category.
            max_price: Highest price in taka. Use 0 for no limit.
            condition: "new" for new items only, "used" for second-hand items only, or "" for both.

        Returns:
            Up to 5 products with id, title, price, condition (new or a used grade), rating and store name.
        """
        qs = Product.objects.visible_to(user).select_related("vendor").filter(_keyword_filter(keywords))
        if condition == "new":
            qs = qs.filter(condition=Product.Condition.NEW)
        elif condition == "used":
            qs = qs.filter(condition__in=Product.USED_CONDITIONS)
        cat_ids = _category_ids(category)
        if cat_ids is not None:
            qs = qs.filter(category_id__in=cat_ids)
        products = []
        for p in qs.order_by("-sold_count", "-rating_avg", "-created_at")[:50]:
            price = p.unit_price(member, discount)
            if max_price and price > Decimal(str(max_price)):
                continue
            products.append(p)
            if len(products) == MAX_PRODUCTS:
                break
        for p in products:
            if p.pk not in found_product_ids:
                found_product_ids.append(p.pk)
        return {
            "count": len(products),
            "products": [
                {
                    "id": p.pk,
                    "title": p.title,
                    "price": _money(p.unit_price(member, discount)),
                    "condition": p.get_condition_display(),
                    "rating": float(p.rating_avg),
                    "review_count": p.review_count,
                    "store": p.vendor.store_name,
                    "in_stock": p.in_stock,
                }
                for p in products
            ],
        }

    def get_seller_reviews(store_name: str) -> dict:
        """Get what buyers say about a store (seller).

        Args:
            store_name: The store's name, e.g. "Rahim Fashion".

        Returns:
            The store's average rating (1-5), number of reviews and up to 30 recent review texts.
        """
        stores = Vendor.objects.filter(status=Vendor.Status.APPROVED)
        vendor = stores.filter(store_name__iexact=store_name).first() or stores.filter(
            store_name__icontains=store_name
        ).first()
        if vendor is None:
            return {"found": False, "message": f"No store called '{store_name}'."}
        reviews = SellerReview.objects.filter(vendor=vendor, is_hidden=False).order_by("-created_at")
        return {
            "found": True,
            "store": vendor.store_name,
            "average_rating": float(vendor.rating_avg),
            "review_count": vendor.review_count,
            # Only rating and text: no customer names (FR-52)
            "recent_reviews": [
                {"rating": r.rating, "text": r.text[:300]} for r in reviews[:MAX_REVIEW_TEXTS] if r.text
            ],
        }

    def get_price_range(keywords: str, category: str, condition: str) -> dict:
        """Get the price range of similar products in the shop, to help a seller choose a price.

        Args:
            keywords: Words describing the product, e.g. "cotton t-shirt".
            category: Category name. Use "" for any category.
            condition: "new" or "used" to compare with the same kind of items (used ones sell for less), or "".

        Returns:
            Number of similar products and their lowest, typical (median) and highest price in taka.
        """
        qs = Product.objects.visible_to(user).filter(_keyword_filter(keywords))
        if condition == "new":
            qs = qs.filter(condition=Product.Condition.NEW)
        elif condition == "used":
            qs = qs.filter(condition__in=Product.USED_CONDITIONS)
        cat_ids = _category_ids(category)
        if cat_ids is not None:
            qs = qs.filter(category_id__in=cat_ids)
        prices = list(qs.values_list("price", flat=True)[:PRICE_SAMPLE])
        if not prices:
            return {"count": 0, "message": "No similar products found."}
        return {
            "count": len(prices),
            "lowest": _money(min(prices)),
            "typical": _money(median(prices)),
            "highest": _money(max(prices)),
        }

    return [search_products, get_seller_reviews, get_price_range], found_product_ids
