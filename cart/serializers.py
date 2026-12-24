from rest_framework import serializers

from .models import MAX_QUANTITY_PER_ITEM


class AddItemSerializer(serializers.Serializer):
    product_id = serializers.IntegerField()
    variant_id = serializers.IntegerField(required=False, allow_null=True)
    quantity = serializers.IntegerField(min_value=1, max_value=MAX_QUANTITY_PER_ITEM, default=1)


class QuantitySerializer(serializers.Serializer):
    quantity = serializers.IntegerField(min_value=0, max_value=MAX_QUANTITY_PER_ITEM)


class MergeSerializer(serializers.Serializer):
    cart_token = serializers.UUIDField()
