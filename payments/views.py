"""Stripe webhooks, vendor earnings and admin refunds (backend/api.md "payments")."""
import json
import logging
from decimal import Decimal

import stripe
from django.conf import settings
from django.db import IntegrityError, transaction
from django.shortcuts import get_object_or_404
from django.utils.decorators import method_decorator
from django.views.decorators.csrf import csrf_exempt
from rest_framework import serializers
from rest_framework.exceptions import ValidationError
from rest_framework.permissions import AllowAny, IsAdminUser
from rest_framework.response import Response
from rest_framework.views import APIView

from core.permissions import IsApprovedVendor
from core.utils import money
from orders.models import Order, VendorOrder

from . import services, webhooks
from .models import Payout, WebhookEvent

log = logging.getLogger(__name__)
MAX_PAYOUTS_LISTED = 100


# ---------------------------------------------------------------- Webhooks
@method_decorator(csrf_exempt, name="dispatch")
class StripeWebhookView(APIView):
    """POST payments/webhook/ — signature checked with STRIPE_WEBHOOK_SECRET; each event ID handled once (FR-37)."""

    permission_classes = [AllowAny]
    authentication_classes = []
    throttle_classes = []
    source = WebhookEvent.Source.PLATFORM

    def secret(self):
        return settings.STRIPE_WEBHOOK_SECRET

    def handlers(self):
        return webhooks.PLATFORM_HANDLERS

    def post(self, request):
        payload = request.body
        secret = self.secret()
        if not secret:
            return Response({"detail": "Webhooks are not configured."}, status=503)
        try:
            stripe.Webhook.construct_event(payload, request.headers.get("Stripe-Signature", ""), secret)
        except (ValueError, stripe.SignatureVerificationError):
            return Response({"detail": "Invalid signature."}, status=400)
        event = json.loads(payload)

        try:
            record, _ = WebhookEvent.objects.get_or_create(
                stripe_event_id=event["id"],
                defaults={"type": event["type"], "source": self.source, "payload": event},
            )
        except IntegrityError:  # the same event arrived twice at the same moment
            return Response({})
        if record.is_processed:
            return Response({})

        handler = self.handlers().get(event["type"])
        if handler is None:  # an event we do not use: remember it and say OK
            record.mark_processed()
            return Response({})
        try:
            with transaction.atomic():
                handler(event["data"]["object"])
        except Exception as exc:  # 500 so Stripe sends it again later
            log.exception("Stripe webhook %s (%s) failed", event["id"], event["type"])
            record.mark_failed(exc)
            return Response({"detail": "Event could not be processed."}, status=500)
        record.mark_processed()
        return Response({})


class StripeConnectWebhookView(StripeWebhookView):
    """POST payments/connect-webhook/ — events from connected (vendor) accounts."""

    source = WebhookEvent.Source.CONNECT

    def secret(self):
        return settings.STRIPE_CONNECT_WEBHOOK_SECRET

    def handlers(self):
        return webhooks.CONNECT_HANDLERS


# ---------------------------------------------------------------- Vendor earnings
class VendorEarningsView(APIView):
    """GET vendor/earnings/"""

    permission_classes = [IsApprovedVendor]

    def get(self, request):
        vendor = request.vendor
        pending, paid_out = services.vendor_earnings(vendor)
        on_hold = None
        if not vendor.payouts_enabled:
            on_hold = "Connect your payout account."
        payouts = Payout.objects.filter(vendor=vendor).select_related("vendor_order__order")[:MAX_PAYOUTS_LISTED]
        return Response({
            "pending": money(pending),
            "paid_out": money(paid_out),
            "on_hold_reason": on_hold,
            "payouts": [
                {
                    "id": p.id,
                    "vendor_order_id": p.vendor_order_id,
                    "order_number": p.vendor_order.order.number,
                    "amount": money(p.amount),
                    "method": p.method,
                    "status": p.status,
                    "stripe_transfer_id": p.stripe_transfer_id,
                    "created_at": p.created_at,
                    "paid_at": p.paid_at,
                }
                for p in payouts
            ],
        })


# ---------------------------------------------------------------- Admin refunds
class RefundSerializer(serializers.Serializer):
    vendor_order_id = serializers.IntegerField(required=False)
    amount = serializers.DecimalField(max_digits=12, decimal_places=2, min_value=Decimal("0.01"), required=False)
    reason = serializers.CharField(max_length=255, required=False, allow_blank=True, default="")


class AdminRefundView(APIView):
    """POST admin/orders/{number}/refund/  {vendor_order_id?, amount?, reason} — omit amount for a full refund."""

    permission_classes = [IsAdminUser]

    def post(self, request, number):
        order = get_object_or_404(Order, number=number)
        data = RefundSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        data = data.validated_data

        payment = services.card_payment(order)
        if payment is None:
            raise ValidationError({"detail": "This order has no successful card payment to refund. Refund cash-on-delivery orders by hand."})

        part = None
        if data.get("vendor_order_id"):
            part = order.vendor_orders.filter(pk=data["vendor_order_id"]).first()
            if part is None:
                raise ValidationError({"vendor_order_id": ["This part is not in the order."]})
            full = min(services.vendor_order_charge(part), payment.refundable_amount)
        else:
            full = payment.refundable_amount
        amount = data.get("amount") or full
        if amount > full:
            raise ValidationError({"amount": [f"At most {money(full)} can be refunded here."]})

        refund = services.refund(payment, amount, vendor_order=part, reason=data["reason"], by=request.user)

        # A fully refunded, delivered part becomes "refunded" (its timeline shows it).
        if part is not None and services.vendor_order_charge(part) <= 0 and part.can_transition_to(VendorOrder.Status.REFUNDED):
            part.set_status(VendorOrder.Status.REFUNDED, by=request.user, note=data["reason"] or "Refunded")

        payment.refresh_from_db()
        return Response({
            "id": refund.id,
            "order_number": order.number,
            "vendor_order_id": part.id if part else None,
            "amount": money(refund.amount),
            "status": refund.status,
            "stripe_refund_id": refund.stripe_refund_id,
            "payment_refunded_total": money(payment.refunded_amount),
        }, status=201)
