"""Dashboard endpoints (backend/api.md "dashboard")."""
from datetime import date, timedelta

from rest_framework.exceptions import ValidationError
from rest_framework.generics import ListAPIView
from rest_framework.permissions import IsAdminUser
from rest_framework.response import Response
from rest_framework.views import APIView

from django.db import transaction
from django.shortcuts import get_object_or_404

from catalog.models import Product, ProductReport
from core.permissions import IsApprovedVendor

from . import services
from .serializers import ProductReportSerializer, ReportUpdateSerializer


class VendorStatsView(APIView):
    """GET vendor/stats/?period=7d|30d|90d|all"""

    permission_classes = [IsApprovedVendor]

    def get(self, request):
        period = request.query_params.get("period", "30d")
        if period not in services.PERIODS:
            raise ValidationError({"period": f"Use one of: {', '.join(services.PERIODS)}."})
        return Response(services.vendor_stats(request.vendor, period))


class AdminReportView(APIView):
    """GET admin/reports/?from=YYYY-MM-DD&to=YYYY-MM-DD  (default: last 30 days)"""

    permission_classes = [IsAdminUser]

    def get(self, request):
        today = date.today()
        try:
            date_to = date.fromisoformat(request.query_params.get("to", today.isoformat()))
            date_from = date.fromisoformat(request.query_params.get("from", (date_to - timedelta(days=29)).isoformat()))
        except ValueError:
            raise ValidationError({"detail": "Dates must look like 2026-12-31."})
        if date_from > date_to:
            raise ValidationError({"from": "'from' must be on or before 'to'."})
        return Response(services.admin_report(date_from, date_to))


class AdminReportedListingUpdateView(APIView):
    """PATCH admin/reports/listings/{id}/  {status: actioned|dismissed|open, admin_note, hide_product}

    hide_product=true archives the product (buyers stop seeing it) and closes every open report on it as "actioned".
    """

    permission_classes = [IsAdminUser]

    def patch(self, request, pk):
        report = get_object_or_404(ProductReport.objects.select_related("product__vendor", "reporter"), pk=pk)
        data = ReportUpdateSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        data = data.validated_data
        with transaction.atomic():
            if data["hide_product"]:
                product = report.product
                if product.status != Product.Status.ARCHIVED:
                    product.status = Product.Status.ARCHIVED
                    product.save(update_fields=["status", "updated_at"])
                ProductReport.objects.filter(product=product, status=ProductReport.Status.OPEN).exclude(pk=report.pk).update(
                    status=ProductReport.Status.ACTIONED
                )
                report.status = ProductReport.Status.ACTIONED
            if "status" in data:
                report.status = data["status"]
            if "admin_note" in data:
                report.admin_note = data["admin_note"]
            report.save()
        report.refresh_from_db()
        return Response(ProductReportSerializer(report).data)


class AdminReportedListingsView(ListAPIView):
    """GET admin/reports/listings/?status=open|actioned|dismissed"""

    permission_classes = [IsAdminUser]
    serializer_class = ProductReportSerializer

    def get_queryset(self):
        qs = ProductReport.objects.select_related("product__vendor", "reporter")
        status = self.request.query_params.get("status")
        if status:
            if status not in ProductReport.Status.values:
                raise ValidationError({"status": f"Use one of: {', '.join(ProductReport.Status.values)}."})
            qs = qs.filter(status=status)
        return qs
