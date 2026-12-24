"""Membership plans and the customer's subscription (backend/api.md "subscriptions").

Stripe tells us about changes through payments/webhook/; these views only start Checkout / the Portal and read.
"""
from rest_framework.exceptions import ValidationError
from rest_framework.generics import ListAPIView
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from core.membership import is_active_member

from . import services
from .models import CustomerSubscription, SubscriptionPlan
from .serializers import CheckoutSerializer, PlanSerializer


class PlanListView(ListAPIView):
    """GET plans/"""

    permission_classes = [AllowAny]
    authentication_classes = []
    pagination_class = None
    serializer_class = PlanSerializer
    queryset = SubscriptionPlan.objects.filter(is_active=True)


class SubscriptionCheckoutView(APIView):
    """POST subscriptions/checkout/  {plan_id} -> {url}"""

    permission_classes = [IsAuthenticated]

    def post(self, request):
        serializer = CheckoutSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        plan = serializer.validated_data["plan"]
        current = CustomerSubscription.objects.filter(user=request.user).first()
        if current and current.status in CustomerSubscription.ACTIVE_STATUSES:
            raise ValidationError({"detail": "You already have a membership. Use the billing portal to change it."})
        if not plan.stripe_price_id:
            raise ValidationError({"plan_id": ["This plan is not connected to Stripe yet."]})
        return Response({"url": services.checkout_url(request.user, plan)})


class MySubscriptionView(APIView):
    """GET subscriptions/me/ — {status: null, is_member: false} when the user never subscribed."""

    permission_classes = [IsAuthenticated]

    def get(self, request):
        sub = CustomerSubscription.objects.filter(user=request.user).select_related("plan").first()
        if sub is None:
            return Response({"plan": None, "status": None, "is_member": False})
        return Response({
            "plan": {"id": sub.plan_id, "name": sub.plan.name, "interval": sub.plan.interval},
            "status": sub.status,
            "current_period_end": sub.current_period_end,
            "trial_end": sub.trial_end,
            "cancel_at_period_end": sub.cancel_at_period_end,
            "grace_ends_at": sub.grace_ends_at,
            "is_member": is_active_member(request.user),
        })


class BillingPortalView(APIView):
    """POST subscriptions/portal/ -> {url}"""

    permission_classes = [IsAuthenticated]

    def post(self, request):
        if not request.user.stripe_customer_id:
            raise ValidationError({"detail": "You have no billing account yet. Subscribe to a plan first."})
        return Response({"url": services.portal_url(request.user)})
