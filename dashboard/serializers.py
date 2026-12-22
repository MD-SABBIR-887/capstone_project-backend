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
        return {"id": p.id, "slug": p.slug, "title": p.title, "store": p.vendor.store_name, "status": p.status}
