from decimal import Decimal

from rest_framework import serializers

from core.utils import absolute_url, money

from . import services
from .models import MarketplaceSettings, Vendor


class ImageUrlMixin:
    image_fields = ("logo", "banner")

    def to_representation(self, instance):
        data = super().to_representation(instance)
        request = self.context.get("request")
        for name in self.image_fields:
            if name in data:
                data[name] = absolute_url(request, getattr(instance, name))
        return data


class VendorApplySerializer(ImageUrlMixin, serializers.ModelSerializer):
    """POST vendor/apply/ — only store_name is required (FR-5)."""

    logo = serializers.ImageField(required=False)

    class Meta:
        model = Vendor
        fields = ["id", "store_name", "slug", "logo", "status", "payouts_enabled"]
        read_only_fields = ["id", "slug", "status", "payouts_enabled"]


class VendorStoreSerializer(ImageUrlMixin, serializers.ModelSerializer):
    """GET / PATCH vendor/store/"""

    logo = serializers.ImageField(required=False, allow_null=True)
    banner = serializers.ImageField(required=False, allow_null=True)
    commission_rate = serializers.SerializerMethodField()  # read-only: only the admin sets commission
    commission_source = serializers.SerializerMethodField()
    listing_limit = serializers.SerializerMethodField()
    active_listings = serializers.SerializerMethodField()

    class Meta:
        model = Vendor
        fields = [
            "id", "store_name", "slug", "logo", "banner", "description", "status", "status_reason",
            "shipping_fee_inside_dhaka", "shipping_fee_sub_dhaka", "shipping_fee_outside_dhaka",
            "payouts_enabled", "commission_rate", "commission_source", "rating_avg", "listing_limit", "active_listings",
        ]
        read_only_fields = ["id", "slug", "status", "status_reason", "payouts_enabled", "rating_avg"]
        extra_kwargs = {
            "shipping_fee_inside_dhaka": {"min_value": 0},
            "shipping_fee_sub_dhaka": {"min_value": 0},
            "shipping_fee_outside_dhaka": {"min_value": 0},
        }

    def get_commission_rate(self, obj):
        return money(obj.effective_commission_rate)

    def get_commission_source(self, obj):
        """"store" = the admin set a rate for this store; "platform" = the platform rate applies."""
        return "store" if obj.has_own_commission else "platform"

    def get_listing_limit(self, obj):
        return services.listing_limit(obj)

    def get_active_listings(self, obj):
        return services.active_listings(obj)


class PublicStoreSerializer(ImageUrlMixin, serializers.ModelSerializer):
    """GET stores/{slug}/"""

    product_count = serializers.IntegerField(read_only=True)
    joined = serializers.DateTimeField(source="created_at", format="%Y-%m-%d", read_only=True)

    class Meta:
        model = Vendor
        fields = ["store_name", "slug", "logo", "banner", "description", "rating_avg", "review_count", "product_count", "joined"]


class AdminVendorSerializer(serializers.ModelSerializer):
    owner_email = serializers.EmailField(source="user.email", read_only=True)
    commission_rate = serializers.DecimalField(max_digits=5, decimal_places=2, read_only=True, allow_null=True)
    effective_commission_rate = serializers.SerializerMethodField()

    class Meta:
        model = Vendor
        fields = [
            "id", "store_name", "slug", "owner_email", "status", "status_reason", "payouts_enabled",
            "commission_rate", "effective_commission_rate", "created_at",
        ]

    def get_effective_commission_rate(self, obj):
        return money(obj.effective_commission_rate)


class ReasonSerializer(serializers.Serializer):
    reason = serializers.CharField(max_length=255, required=False, allow_blank=True, default="")


class CommissionSerializer(serializers.Serializer):
    """PATCH admin/vendors/{id}/commission/ — a number (0 allowed) or null for the platform rate."""

    commission_rate = serializers.DecimalField(
        max_digits=5, decimal_places=2, min_value=Decimal("0"), max_value=Decimal("100"), allow_null=True,
    )


class MarketplaceSettingsSerializer(serializers.ModelSerializer):
    class Meta:
        model = MarketplaceSettings
        fields = ["default_commission_rate", "updated_at"]
        read_only_fields = ["updated_at"]
        extra_kwargs = {"default_commission_rate": {"min_value": Decimal("0"), "max_value": Decimal("100")}}
