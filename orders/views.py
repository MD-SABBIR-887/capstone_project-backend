"""Checkout, customer orders, guest tracking and vendor order handling (backend/api.md "orders")."""
from django.core.exceptions import ValidationError as DjangoValidationError
from django.db import transaction
from django.db.models import Prefetch, Sum
from django.shortcuts import get_object_or_404
from rest_framework.exceptions import NotFound, ValidationError
from rest_framework.generics import ListAPIView
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.response import Response
from rest_framework.throttling import ScopedRateThrottle
from rest_framework.views import APIView

from accounts.models import Address
from cart.services import resolve_cart
from core.permissions import IsApprovedVendor
from payments import services as payment_services

from . import serializers as s
from . import services
from .models import Order, VendorOrder, VendorOrderStatusLog


def order_queryset():
    return Order.objects.prefetch_related(
        Prefetch(
            "vendor_orders",
            queryset=VendorOrder.objects.select_related("vendor").prefetch_related(
                "items__product", Prefetch("status_logs", queryset=VendorOrderStatusLog.objects.order_by("created_at", "id"))
            ),
        )
    )


# ---------------------------------------------------------------- Checkout
class CheckoutView(APIView):
    """POST checkout/ — logged-in user with address_id (or a new address), or guest with email + address."""

    permission_classes = [AllowAny]

    def post(self, request):
        data = s.CheckoutSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        data = data.validated_data
        user = request.user if request.user.is_authenticated else None

        if user is None and not data.get("email"):
            raise ValidationError({"email": ["Enter your email so we can send the order details."]})
        if "address_id" in data:
            if user is None:
                raise ValidationError({"address_id": ["Log in to use a saved address."]})
            address = Address.objects.select_related("division", "district", "upazila").filter(
                pk=data["address_id"], user=user
            ).first()
            if address is None:
                raise ValidationError({"address_id": ["Address not found."]})
        else:
            guest = s.GuestAddressSerializer(data=request.data.get("address"))
            guest.is_valid(raise_exception=True)
            address = guest.as_address()

        cart = resolve_cart(request, create=False)
        if cart is None:
            raise ValidationError({"detail": "Your cart is empty."})
        order, client_secret = services.checkout(
            cart, user,
            email=user.email if user else data["email"],
            phone=address.phone,
            address_snapshot=address.as_snapshot(),
            zone=address.upazila.delivery_zone,
            payment_method=data["payment_method"],
        )
        if data.get("customer_note"):
            order.customer_note = data["customer_note"]
            order.save(update_fields=["customer_note", "updated_at"])
        return Response(
            {
                "order_number": order.number,
                "grand_total": str(order.grand_total),
                "payment_method": order.payment_method,
                "status": order.status,
                "client_secret": client_secret,
            },
            status=201,
        )


# ---------------------------------------------------------------- Customer
class MyOrderListView(ListAPIView):
    """GET orders/"""

    permission_classes = [IsAuthenticated]
    serializer_class = s.OrderListSerializer

    def get_queryset(self):
        return (
            Order.objects.filter(customer=self.request.user)
            .annotate(item_count=Sum("vendor_orders__items__quantity"))
            .order_by("-created_at")  # GROUP BY queries drop Meta.ordering
        )


class MyOrderMixin:
    permission_classes = [IsAuthenticated]

    def get_order(self, request, number):
        return get_object_or_404(order_queryset(), number=number, customer=request.user)


class MyOrderDetailView(MyOrderMixin, APIView):
    """GET orders/{number}/"""

    def get(self, request, number):
        return Response(s.order_json(self.get_order(request, number), request.user))


class OrderCancelView(MyOrderMixin, APIView):
    """POST orders/{number}/cancel/  {vendor_order_id?, reason} — before shipping (FR-32)."""

    def post(self, request, number):
        order = self.get_order(request, number)
        data = s.CancelSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        data = data.validated_data
        parts = order.vendor_orders.all()
        if data.get("vendor_order_id"):
            part = parts.filter(pk=data["vendor_order_id"]).first()
            if part is None:
                raise ValidationError({"vendor_order_id": ["This part is not in the order."]})
            if not part.can_cancel:
                raise ValidationError({"detail": "This part has already shipped and cannot be cancelled."})
            targets = [part]
        else:
            targets = [p for p in parts if p.can_cancel]
            if not targets:
                raise ValidationError({"detail": "Nothing in this order can be cancelled any more."})
        warnings = [w for w in (services.cancel_vendor_order(p, request.user, data["reason"]) for p in targets) if w]
        order = self.get_order(request, number)
        return Response({**s.order_json(order, request.user), "warnings": warnings})


class OrderReturnView(MyOrderMixin, APIView):
    """POST orders/{number}/return/  {vendor_order_id, items:[{order_item_id, quantity}], reason}"""

    def post(self, request, number):
        order = self.get_order(request, number)
        data = s.ReturnSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        data = data.validated_data
        part = order.vendor_orders.filter(pk=data["vendor_order_id"]).first()
        if part is None:
            raise ValidationError({"vendor_order_id": ["This part is not in the order."]})
        ret = services.create_return(part, request.user, data["items"], data["reason"])
        return Response(s.return_json(ret), status=201)


class OrderTrackView(APIView):
    """GET orders/track/?number=MV-2026-7K3Q9Z&email=guest@example.com — public, without the address details."""

    permission_classes = [AllowAny]
    authentication_classes = []
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "auth"

    def get(self, request):
        number = (request.query_params.get("number") or "").strip().upper()
        email = (request.query_params.get("email") or "").strip().lower()
        if not number or not email:
            raise ValidationError({"detail": "Enter the order number and the email used for the order."})
        order = order_queryset().filter(number=number, email=email).first()
        if order is None:
            raise NotFound("No order matches this number and email.")
        return Response(s.order_json(order, include_address=False))


# ---------------------------------------------------------------- Vendor
class VendorOrderListView(ListAPIView):
    """GET vendor/orders/?status=paid"""

    permission_classes = [IsApprovedVendor]
    serializer_class = s.VendorOrderListSerializer

    def get_queryset(self):
        qs = (
            VendorOrder.objects.filter(vendor=self.request.vendor)
            .exclude(status=VendorOrder.Status.PENDING_PAYMENT)  # unpaid card orders are not the vendor's business yet
            .select_related("order")
            .annotate(item_count=Sum("items__quantity"))
            .order_by("-created_at")
        )
        status = self.request.query_params.get("status")
        if status:
            if status not in VendorOrder.Status.values:
                raise ValidationError({"status": f"Use one of: {', '.join(VendorOrder.Status.values)}."})
            qs = qs.filter(status=status)
        return qs


class VendorOrderDetailView(APIView):
    """GET / PATCH vendor/orders/{id}/  PATCH {status, tracking_number, courier_name}"""

    permission_classes = [IsApprovedVendor]

    def get_part(self, request, pk):
        qs = VendorOrder.objects.select_related("order", "vendor").prefetch_related("items__product", "status_logs")
        return get_object_or_404(
            qs.exclude(status=VendorOrder.Status.PENDING_PAYMENT), pk=pk, vendor=request.vendor
        )

    def get(self, request, pk):
        return Response(s.vendor_order_json(self.get_part(request, pk)))

    def patch(self, request, pk):
        part = self.get_part(request, pk)
        data = s.VendorOrderUpdateSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        data = data.validated_data

        fields = [f for f in ("tracking_number", "courier_name") if f in data]
        for f in fields:
            setattr(part, f, data[f])
        new_status = data.get("status")
        if new_status and new_status != part.status:
            if not part.can_transition_to(new_status):
                raise ValidationError({"status": [f"Cannot change status from '{part.status}' to '{new_status}'."]})
        with transaction.atomic():
            if fields:
                part.save(update_fields=[*fields, "updated_at"])
            if new_status and new_status != part.status:
                if new_status == VendorOrder.Status.CANCELLED:
                    services.cancel_vendor_order(part, request.user, data["note"] or "Cancelled by the seller")
                else:
                    try:
                        part.set_status(new_status, by=request.user, note=data["note"])
                    except DjangoValidationError as exc:
                        raise ValidationError({"status": exc.messages})
                    if new_status == VendorOrder.Status.DELIVERED:
                        payment_services.mark_cod_collected(part.order)
        return Response(s.vendor_order_json(self.get_part(request, pk)))
