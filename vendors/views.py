"""Open a store, store settings, Stripe Connect, public store page, admin approval (backend/api.md "vendors")."""
from django.shortcuts import get_object_or_404
from rest_framework.exceptions import ValidationError
from rest_framework.generics import ListAPIView, RetrieveAPIView, RetrieveUpdateAPIView
from rest_framework.parsers import FormParser, JSONParser, MultiPartParser
from rest_framework.permissions import AllowAny, IsAdminUser, IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from catalog.models import Product
from core.permissions import IsApprovedVendor, IsVendor

from django.conf import settings

from core.utils import money

from . import services
from .models import MarketplaceSettings, Vendor
from .serializers import (
    AdminVendorSerializer,
    CommissionSerializer,
    MarketplaceSettingsSerializer,
    PublicStoreSerializer,
    ReasonSerializer,
    VendorApplySerializer,
    VendorStoreSerializer,
)

PARSERS = [JSONParser, MultiPartParser, FormParser]


class SellerTermsView(APIView):
    """GET vendor/terms/ — what a new store gets now, shown before opening a store. Any logged-in user."""

    permission_classes = [IsAuthenticated]

    def get(self, request):
        return Response({
            "commission_rate": money(MarketplaceSettings.load().default_commission_rate),
            "listing_limit": settings.NEW_SELLER_LISTING_LIMIT,
            "orders_to_unlock": settings.NEW_SELLER_ORDERS_TO_UNLOCK,
            "return_window_days": settings.RETURN_WINDOW_DAYS,
            "auto_approve": settings.VENDOR_AUTO_APPROVE,
        })


class AdminSettingsView(APIView):
    """GET / PATCH admin/settings/  {default_commission_rate} — the platform commission (FR-34). 0 allowed."""

    permission_classes = [IsAdminUser]

    def get(self, request):
        return Response(MarketplaceSettingsSerializer(MarketplaceSettings.load()).data)

    def patch(self, request):
        serializer = MarketplaceSettingsSerializer(MarketplaceSettings.load(), data=request.data, partial=True)
        serializer.is_valid(raise_exception=True)
        serializer.save()
        return Response(serializer.data)


class AdminVendorCommissionView(APIView):
    """PATCH admin/vendors/{id}/commission/  {commission_rate: "5.00" | "0" | null} — null = use the platform rate."""

    permission_classes = [IsAdminUser]

    def patch(self, request, pk):
        vendor = get_object_or_404(Vendor, pk=pk)
        data = CommissionSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        vendor.commission_rate = data.validated_data["commission_rate"]
        vendor.save(update_fields=["commission_rate", "updated_at"])
        return Response(AdminVendorSerializer(vendor).data)


class VendorApplyView(APIView):
    """POST vendor/apply/ â€” any logged-in user without a store."""

    permission_classes = [IsAuthenticated]
    parser_classes = PARSERS

    def post(self, request):
        if hasattr(request.user, "vendor"):
            raise ValidationError({"detail": "You already have a store."})
        serializer = VendorApplySerializer(data=request.data, context={"request": request})
        serializer.is_valid(raise_exception=True)
        serializer.save(user=request.user)
        return Response(serializer.data, status=201)


class VendorStoreView(RetrieveUpdateAPIView):
    """GET / PATCH vendor/store/ â€” works for pending stores too, so they can see their status."""

    permission_classes = [IsVendor]
    serializer_class = VendorStoreSerializer
    parser_classes = PARSERS
    http_method_names = ["get", "patch", "options"]

    def get_object(self):
        return self.request.vendor


class StripeOnboardView(APIView):
    """POST vendor/stripe/onboard/ -> {url}"""

    permission_classes = [IsApprovedVendor]

    def post(self, request):
        return Response({"url": services.onboarding_link(request.vendor)})


class StripeStatusView(APIView):
    """GET vendor/stripe/status/ -> {stripe_account_id, payouts_enabled}"""

    permission_classes = [IsApprovedVendor]

    def get(self, request):
        vendor = services.refresh_payout_status(request.vendor)
        return Response({"stripe_account_id": vendor.stripe_account_id or None, "payouts_enabled": vendor.payouts_enabled})


class PublicStoreView(RetrieveAPIView):
    """GET stores/{slug}/ â€” approved stores only. Product count respects members-only rules."""

    permission_classes = [AllowAny]
    serializer_class = PublicStoreSerializer
    lookup_field = "slug"

    def get_queryset(self):
        return Vendor.objects.filter(status=Vendor.Status.APPROVED)

    def get_object(self):
        vendor = super().get_object()
        vendor.product_count = Product.objects.visible_to(self.request.user).filter(vendor=vendor).count()
        return vendor


# ---------------------------------------------------------------- Admin
class AdminVendorListView(ListAPIView):
    """GET admin/vendors/?status=pending"""

    permission_classes = [IsAdminUser]
    serializer_class = AdminVendorSerializer

    def get_queryset(self):
        qs = Vendor.objects.select_related("user")
        status = self.request.query_params.get("status")
        if status:
            if status not in Vendor.Status.values:
                raise ValidationError({"status": f"Use one of: {', '.join(Vendor.Status.values)}."})
            qs = qs.filter(status=status)
        return qs


class AdminVendorActionView(APIView):
    """POST admin/vendors/{id}/approve|reject|suspend/"""

    permission_classes = [IsAdminUser]
    vendor_action = None  # set in urls.py

    def post(self, request, pk):
        vendor = get_object_or_404(Vendor, pk=pk)
        if self.vendor_action == "approve":
            vendor.approve()
        else:
            data = ReasonSerializer(data=request.data)
            data.is_valid(raise_exception=True)
            getattr(vendor, self.vendor_action)(data.validated_data["reason"])
        return Response(AdminVendorSerializer(vendor).data)
