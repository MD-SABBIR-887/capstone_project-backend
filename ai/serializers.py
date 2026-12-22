from rest_framework import serializers

from catalog.models import Product
from core.membership import is_active_member, member_discount_percent

MAX_HISTORY = 10  # only the last few messages are sent (FR-48)


class ChatTurnSerializer(serializers.Serializer):
    role = serializers.ChoiceField(choices=["user", "model"])
    text = serializers.CharField(max_length=2000, trim_whitespace=True)


class ChatRequestSerializer(serializers.Serializer):
    message = serializers.CharField(max_length=500, trim_whitespace=True)
    history = ChatTurnSerializer(many=True, required=False, default=list)

    def validate_history(self, value):
        return value[-MAX_HISTORY:]


def product_cards(product_ids, user, request=None):
    """Small product cards for the chat box, in the order Gemini saw them. Uses visible_to again (FR-21)."""
    member = is_active_member(user)
    discount = member_discount_percent(user)
    products = {
        p.pk: p
        for p in Product.objects.visible_to(user)
        .filter(pk__in=product_ids)
        .select_related("vendor")
        .prefetch_related("images")
    }
    cards = []
    for pk in product_ids:
        p = products.get(pk)
        if p is None:
            continue
        image = next(iter(p.images.all()), None)
        image_url = image.image.url if image else None
        if image_url and request is not None:
            image_url = request.build_absolute_uri(image_url)
        cards.append(
            {
                "id": p.pk,
                "slug": p.slug,
                "title": p.title,
                "image": image_url,
                "your_price": str(p.unit_price(member, discount)),
                "rating_avg": str(p.rating_avg),
                "store": {"name": p.vendor.store_name, "slug": p.vendor.slug},
            }
        )
    return cards
