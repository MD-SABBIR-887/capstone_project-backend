from rest_framework import serializers

from core.utils import absolute_url, money
from vendors import services as vendor_services

from .models import Category, Product, ProductImage, ProductReport, ProductVariant


def _active_variants(product):
    """Uses the prefetched list when the view made one (to_attr='active_variants')."""
    if hasattr(product, "active_variants"):
        return product.active_variants
    return list(product.variants.filter(is_active=True))


def product_in_stock(product):
    variants = _active_variants(product)
    if variants:
        return any(v.stock > 0 for v in variants)
    return product.stock > 0


def first_image_url(product, request):
    image = next(iter(product.images.all()), None)
    return absolute_url(request, image.image) if image else None


# ---------------------------------------------------------------- Categories
class CategoryTreeSerializer(serializers.ModelSerializer):
    children = serializers.SerializerMethodField()

    class Meta:
        model = Category
        fields = ["id", "name", "slug", "children"]

    def get_children(self, obj):
        by_parent = self.context["by_parent"]
        return CategoryTreeSerializer(by_parent.get(obj.pk, []), many=True, context=self.context).data


# ---------------------------------------------------------------- Buyer views
class BuyerContextMixin:
    """Context: request, member (bool), discount (percent or None), wishlist_ids (set)."""

    def your_price(self, obj):
        return money(obj.unit_price(self.context.get("member", False), self.context.get("discount")))


class ProductCardSerializer(BuyerContextMixin, serializers.ModelSerializer):
    """One item in GET products/, the wishlist and other product lists."""

    image = serializers.SerializerMethodField()
    your_price = serializers.SerializerMethodField()
    in_stock = serializers.SerializerMethodField()
    store = serializers.SerializerMethodField()

    class Meta:
        model = Product
        fields = [
            "id", "slug", "title", "image", "price", "member_price", "your_price", "visibility", "condition",
            "rating_avg", "review_count", "in_stock", "store",
        ]

    def get_image(self, obj):
        return first_image_url(obj, self.context.get("request"))

    def get_your_price(self, obj):
        return self.your_price(obj)

    def get_in_stock(self, obj):
        return product_in_stock(obj)

    def get_store(self, obj):
        return {"name": obj.vendor.store_name, "slug": obj.vendor.slug}


class ImageSerializer(serializers.ModelSerializer):
    class Meta:
        model = ProductImage
        fields = ["id", "image", "alt_text", "position"]
        extra_kwargs = {"alt_text": {"required": False}, "position": {"required": False}}

    def to_representation(self, instance):
        data = super().to_representation(instance)
        data["image"] = absolute_url(self.context.get("request"), instance.image)
        return data


class ProductDetailSerializer(ProductCardSerializer):
    category = serializers.SerializerMethodField()
    stock = serializers.SerializerMethodField()
    images = ImageSerializer(many=True, read_only=True)
    variants = serializers.SerializerMethodField()
    in_wishlist = serializers.SerializerMethodField()

    class Meta(ProductCardSerializer.Meta):
        fields = [
            "id", "slug", "title", "description", "category", "price", "member_price", "your_price", "visibility",
            "condition", "condition_note",
            "stock", "sku", "rating_avg", "review_count", "in_stock", "images", "variants", "store", "in_wishlist",
        ]

    def get_category(self, obj):
        return {"name": obj.category.name, "slug": obj.category.slug}

    def get_stock(self, obj):
        variants = _active_variants(obj)
        return sum(v.stock for v in variants) if variants else obj.stock

    def get_variants(self, obj):
        member, discount = self.context.get("member", False), self.context.get("discount")
        return [
            {
                "id": v.id,
                "name": v.name,
                "price": money(v.price),
                "member_price": money(v.member_price),
                "your_price": money(v.unit_price(member, discount)),
                "stock": v.stock,
            }
            for v in _active_variants(obj)
        ]

    def get_store(self, obj):
        return {"name": obj.vendor.store_name, "slug": obj.vendor.slug, "rating_avg": money(obj.vendor.rating_avg)}

    def get_in_wishlist(self, obj):
        return obj.pk in self.context.get("wishlist_ids", set())


class ProductReportCreateSerializer(serializers.ModelSerializer):
    class Meta:
        model = ProductReport
        fields = ["id", "reason", "details", "status", "created_at"]
        read_only_fields = ["id", "status", "created_at"]


# ---------------------------------------------------------------- Vendor views
class VendorVariantSerializer(serializers.ModelSerializer):
    price = serializers.SerializerMethodField()
    member_price = serializers.SerializerMethodField()

    class Meta:
        model = ProductVariant
        fields = [
            "id", "name", "sku", "price_override", "member_price_override", "price", "member_price",
            "stock", "is_active", "position",
        ]

    def get_price(self, obj):
        return money(obj.price)

    def get_member_price(self, obj):
        return money(obj.member_price)

    def validate(self, attrs):
        product = self.context["product"]
        name = attrs.get("name", getattr(self.instance, "name", None))
        clash = product.variants.filter(name=name)
        if self.instance:
            clash = clash.exclude(pk=self.instance.pk)
        if clash.exists():
            raise serializers.ValidationError({"name": ["This product already has a variant with this name."]})

        # Check the member price against the price this variant will have.
        variant = ProductVariant(product=product)
        if self.instance:
            variant.price_override = self.instance.price_override
            variant.member_price_override = self.instance.member_price_override
        for field in ("price_override", "member_price_override"):
            if field in attrs:
                setattr(variant, field, attrs[field])
        if variant.member_price is not None and variant.member_price > variant.price:
            raise serializers.ValidationError(
                {"member_price_override": ["Member price cannot be higher than the normal price."]}
            )
        return attrs


class VendorProductSerializer(serializers.ModelSerializer):
    """GET/POST/PATCH vendor/products/ — required: title, price, stock, category (plan.md 3.12)."""

    category = serializers.PrimaryKeyRelatedField(queryset=Category.objects.filter(is_active=True))
    images = ImageSerializer(many=True, read_only=True)
    variants = VendorVariantSerializer(many=True, read_only=True)
    stock = serializers.IntegerField(min_value=0)

    class Meta:
        model = Product
        fields = [
            "id", "slug", "title", "description", "category", "price", "member_price", "stock", "sku",
            "condition", "condition_note",
            "visibility", "status", "published_at", "rating_avg", "review_count", "sold_count",
            "images", "variants", "created_at", "updated_at",
        ]
        read_only_fields = ["id", "slug", "published_at", "rating_avg", "review_count", "sold_count", "created_at", "updated_at"]

    def validate_sku(self, value):
        vendor = self.context["vendor"]
        if value:
            clash = Product.objects.filter(vendor=vendor, sku=value)
            if self.instance:
                clash = clash.exclude(pk=self.instance.pk)
            if clash.exists():
                raise serializers.ValidationError("You already have a product with this SKU.")
        return value

    def validate(self, attrs):
        vendor = self.context["vendor"]
        price = attrs.get("price", getattr(self.instance, "price", None))
        member_price = attrs.get("member_price", getattr(self.instance, "member_price", None))
        if member_price is not None and price is not None and member_price > price:
            raise serializers.ValidationError({"member_price": ["Member price cannot be higher than the normal price."]})

        new_status = attrs.get("status", getattr(self.instance, "status", Product.Status.DRAFT))
        was_published = self.instance is not None and self.instance.status == Product.Status.PUBLISHED
        if new_status == Product.Status.PUBLISHED and not was_published:
            if not vendor.is_approved:
                raise serializers.ValidationError(
                    {"status": ["Your store must be approved before you can publish products."]}
                )
            limit = vendor_services.listing_limit(vendor)
            if limit is not None and vendor_services.active_listings(vendor) >= limit:
                raise serializers.ValidationError(
                    {"status": [f"New sellers can have {limit} active listings. Complete more orders to list more."]}
                )
        return attrs
