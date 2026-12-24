from rest_framework import serializers

from catalog.models import ProductReport


class ProductReportSerializer(serializers.ModelSerializer):
    product = serializers.SerializerMethodField()
    reporter_email = serializers.EmailField(source="reporter.email", default=None, read_only=True)

    class Meta:
        model = ProductReport
        fields = ["id", "product", "reason", "details", "reporter_email", "status", "admin_note", "created_at"]

    def get_product(self, obj):
        p = obj.product
        return {
            "id": p.id, "slug": p.slug, "title": p.title, "status": p.status, "condition": p.condition,
            "store": p.vendor.store_name, "store_slug": p.vendor.slug, "vendor_id": p.vendor_id,
            "vendor_status": p.vendor.status,
        }


class ReportUpdateSerializer(serializers.Serializer):
    """PATCH admin/reports/listings/{id}/ — close a report, optionally hiding the listing."""

    status = serializers.ChoiceField(choices=ProductReport.Status.choices, required=False)
    admin_note = serializers.CharField(max_length=2000, required=False, allow_blank=True)
    hide_product = serializers.BooleanField(required=False, default=False)
