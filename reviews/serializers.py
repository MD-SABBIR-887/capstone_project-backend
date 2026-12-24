from rest_framework import serializers

from core.utils import public_name

from .models import RATING_VALIDATORS, Review, SellerReview


class PublicReviewSerializer(serializers.ModelSerializer):
    """Shown to everyone: first name and last initial only."""

    customer_name = serializers.SerializerMethodField()

    class Meta:
        model = Review
        fields = ["id", "rating", "text", "customer_name", "created_at"]

    def get_customer_name(self, obj):
        return public_name(obj.customer)


class PublicSellerReviewSerializer(PublicReviewSerializer):
    class Meta(PublicReviewSerializer.Meta):
        model = SellerReview


class ReviewCreateSerializer(serializers.Serializer):
    order_item_id = serializers.IntegerField()
    rating = serializers.IntegerField(validators=RATING_VALIDATORS)
    text = serializers.CharField(max_length=2000, required=False, allow_blank=True, default="")


class SellerReviewCreateSerializer(serializers.Serializer):
    vendor_order_id = serializers.IntegerField()
    rating = serializers.IntegerField(validators=RATING_VALIDATORS)
    text = serializers.CharField(max_length=2000, required=False, allow_blank=True, default="")


class ReviewUpdateSerializer(serializers.ModelSerializer):
    class Meta:
        model = Review
        fields = ["rating", "text"]


class MyReviewSerializer(serializers.ModelSerializer):
    product_slug = serializers.CharField(source="product.slug", read_only=True)

    class Meta:
        model = Review
        fields = ["id", "product_slug", "order_item", "rating", "text", "is_hidden", "created_at", "updated_at"]


class AdminHideSerializer(serializers.Serializer):
    is_hidden = serializers.BooleanField()
    hidden_reason = serializers.CharField(max_length=255, required=False, allow_blank=True, default="")


class WishlistAddSerializer(serializers.Serializer):
    product_id = serializers.IntegerField()
