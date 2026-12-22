"""Dashboard endpoints (backend/api.md "dashboard")."""
from datetime import date, timedelta

from rest_framework.exceptions import ValidationError
from rest_framework.generics import ListAPIView
from rest_framework.permissions import IsAdminUser
from rest_framework.response import Response
from rest_framework.views import APIView

from catalog.models import ProductReport
from core.permissions import IsApprovedVendor

from . import services
from .serializers import ProductReportSerializer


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
