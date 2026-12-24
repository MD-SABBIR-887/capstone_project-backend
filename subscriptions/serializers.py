from rest_framework import serializers

from .models import SubscriptionPlan


class PlanSerializer(serializers.ModelSerializer):
    class Meta:
        model = SubscriptionPlan
        fields = ["id", "name", "slug", "description", "interval", "price", "currency", "member_discount_percent",
                  "trial_days", "benefits"]


class CheckoutSerializer(serializers.Serializer):
    plan_id = serializers.PrimaryKeyRelatedField(
        queryset=SubscriptionPlan.objects.filter(is_active=True), source="plan",
        error_messages={"does_not_exist": "This plan is not available."},
    )
