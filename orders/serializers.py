from rest_framework import serializers

from accounts.models import Address, bd_phone_validator
from accounts.serializers import validate_area_chain
from core.utils import money
from locations.models import District, Division, Upazila
from reviews.models import REVIEWABLE_STATUSES, Review, SellerReview

from .models import Order, VendorOrder


# ---------------------------------------------------------------- Checkout input
class GuestAddressSerializer(serializers.Serializer):
    full_name = serializers.CharField(max_length=120)
    phone = serializers.CharField(max_length=11, validators=[bd_phone_validator])
    division = serializers.PrimaryKeyRelatedField(queryset=Division.objects.all())
    district = serializers.PrimaryKeyRelatedField(queryset=District.objects.all())
    upazila = serializers.PrimaryKeyRelatedField(queryset=Upazila.objects.all())
    area = serializers.CharField(max_length=120, required=False, allow_blank=True, default="")
    line1 = serializers.CharField(max_length=255)
    postcode = serializers.CharField(max_length=10, required=False, allow_blank=True, default="")

    def validate(self, attrs):
        validate_area_chain(attrs["division"], attrs["district"], attrs["upazila"])
        return attrs

    def as_address(self):
        """An unsaved Address, so the snapshot is built exactly like for saved addresses."""
        return Address(**self.validated_data)


class CheckoutSerializer(serializers.Serializer):
    address_id = serializers.IntegerField(required=False)
    address = GuestAddressSerializer(required=False)
    email = serializers.EmailField(required=False)
    payment_method = serializers.ChoiceField(choices=Order.PaymentMethod.choices)
    customer_note = serializers.CharField(required=False, allow_blank=True, max_length=500, default="")

    def validate(self, attrs):
        if "address_id" not in attrs and "address" not in attrs:
            raise serializers.ValidationError({"address": ["Choose a saved address or enter a new one."]})
        return attrs


class CancelSerializer(serializers.Serializer):
    vendor_order_id = serializers.IntegerField(required=False)
    reason = serializers.CharField(max_length=255, required=False, allow_blank=True, default="")


class ReturnItemSerializer(serializers.Serializer):
    order_item_id = serializers.IntegerField()
    quantity = serializers.IntegerField(min_value=1)


class ReturnSerializer(serializers.Serializer):
    vendor_order_id = serializers.IntegerField()
    items = ReturnItemSerializer(many=True, allow_empty=False)
    reason = serializers.CharField(max_length=2000)


class VendorOrderUpdateSerializer(serializers.Serializer):
    status = serializers.ChoiceField(choices=sorted(VendorOrder.VENDOR_ALLOWED), required=False)
    tracking_number = serializers.CharField(max_length=100, required=False, allow_blank=True)
    courier_name = serializers.CharField(max_length=60, required=False, allow_blank=True)
    note = serializers.CharField(max_length=255, required=False, allow_blank=True, default="")


# ---------------------------------------------------------------- Output
def timeline(vendor_order):
    return [{"status": log.to_status, "at": log.created_at, "note": log.note} for log in vendor_order.status_logs.all()]


def item_json(item, can_review=False):
    return {
        "id": item.id,
        "title_snapshot": item.display_name,
        "sku": item.sku_snapshot,
        "condition": item.condition_snapshot,
        "unit_price": money(item.unit_price),
        "regular_price": money(item.regular_price),
        "member_discount": money(item.member_discount),
        "quantity": item.quantity,
        "line_total": money(item.line_total),
        "product_slug": item.product.slug if item.product_id and item.product else None,
        "can_review": can_review,
    }


def return_json(ret):
    return {
        "id": ret.id,
        "vendor_order_id": ret.vendor_order_id,
        "status": ret.status,
        "reason": ret.reason,
        "refund_amount": money(ret.refund_amount),
        "items": [{"order_item_id": ri.order_item_id, "quantity": ri.quantity} for ri in ret.items.all()],
        "response_note": ret.response_note,
        "created_at": ret.created_at,
    }


def order_json(order, user=None, include_address=True):
    """GET orders/{number}/ and (without the address details) GET orders/track/."""
    parts = list(order.vendor_orders.all())
    item_ids = [i.pk for p in parts for i in p.items.all()]
    reviewed_items = set(Review.objects.filter(order_item_id__in=item_ids).values_list("order_item_id", flat=True))
    reviewed_parts = set(SellerReview.objects.filter(vendor_order__in=parts).values_list("vendor_order_id", flat=True))
    is_owner = user is not None and order.customer_id == user.pk

    address = order.shipping_address or {}
    if not include_address:
        address = {k: address.get(k) for k in ("upazila", "district", "division")}

    vendor_orders = []
    for part in parts:
        reviewable = is_owner and part.status in REVIEWABLE_STATUSES
        vendor_orders.append({
            "id": part.id,
            "store": {"name": part.vendor.store_name, "slug": part.vendor.slug},
            "status": part.status,
            "subtotal": money(part.subtotal),
            "shipping": money(part.shipping),
            "courier_name": part.courier_name,
            "tracking_number": part.tracking_number,
            "can_cancel": is_owner and part.can_cancel,
            "can_request_return": is_owner and part.can_request_return,
            "can_review_seller": reviewable and part.pk not in reviewed_parts,
            "items": [item_json(i, reviewable and i.pk not in reviewed_items and i.product_id is not None) for i in part.items.all()],
            "timeline": timeline(part),
        })
    return {
        "number": order.number,
        "created_at": order.created_at,
        "status": order.status,
        "payment_method": order.payment_method,
        "payment_status": order.payment_status,
        "shipping_address": address,
        "subtotal": money(order.subtotal + order.discount_total),  # before member savings
        "discount_total": money(order.discount_total),
        "shipping_total": money(order.shipping_total),
        "grand_total": money(order.grand_total),
        "is_member_order": order.is_member_order,
        "vendor_orders": vendor_orders,
    }


class OrderListSerializer(serializers.ModelSerializer):
    item_count = serializers.IntegerField(read_only=True)

    class Meta:
        model = Order
        fields = ["number", "created_at", "grand_total", "status", "payment_method", "payment_status", "item_count"]


class VendorOrderListSerializer(serializers.ModelSerializer):
    order_number = serializers.CharField(source="order.number", read_only=True)
    customer_name = serializers.SerializerMethodField()
    payment_method = serializers.CharField(source="order.payment_method", read_only=True)
    item_count = serializers.IntegerField(read_only=True)

    class Meta:
        model = VendorOrder
        fields = [
            "id", "order_number", "created_at", "status", "customer_name", "payment_method", "item_count",
            "subtotal", "shipping", "vendor_earning", "tracking_number",
        ]

    def get_customer_name(self, obj):
        return (obj.order.shipping_address or {}).get("full_name", "")


def vendor_order_json(part):
    order = part.order
    return {
        "id": part.id,
        "order_number": order.number,
        "created_at": part.created_at,
        "status": part.status,
        "payment_method": order.payment_method,
        "payment_status": order.payment_status,
        "customer_note": order.customer_note,
        "shipping_address": {**(order.shipping_address or {}), "phone": (order.shipping_address or {}).get("phone") or order.phone},
        "items": [item_json(i) for i in part.items.all()],
        "subtotal": money(part.subtotal),
        "discount_total": money(part.discount_total),
        "shipping": money(part.shipping),
        "commission_rate": money(part.commission_rate),
        "commission": money(part.commission),
        "vendor_earning": money(part.vendor_earning),
        "courier_name": part.courier_name,
        "tracking_number": part.tracking_number,
        "allowed_next": sorted(s for s in VendorOrder.VENDOR_ALLOWED if part.can_transition_to(s)),
        "timeline": timeline(part),
    }
