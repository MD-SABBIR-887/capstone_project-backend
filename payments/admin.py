from django.contrib import admin

from .models import Payment, Payout, Refund, WebhookEvent


class RefundInline(admin.TabularInline):
    model = Refund
    extra = 0
    fields = ["amount", "vendor_order", "status", "stripe_refund_id", "reason", "created_at"]
    readonly_fields = fields
    can_delete = False


@admin.register(Payment)
class PaymentAdmin(admin.ModelAdmin):
    list_display = ["order", "method", "status", "amount", "refunded_amount", "paid_at", "created_at"]
    list_filter = ["method", "status"]
    search_fields = ["order__number", "stripe_payment_intent_id", "stripe_charge_id"]
    # Stripe is the source of truth; webhooks update these.
    readonly_fields = [
        "order", "amount", "currency", "refunded_amount", "stripe_payment_intent_id", "stripe_charge_id",
        "paid_at", "created_at", "updated_at",
    ]
    inlines = [RefundInline]


@admin.register(Refund)
class RefundAdmin(admin.ModelAdmin):
    list_display = ["payment", "vendor_order", "amount", "status", "created_by", "created_at"]
    list_filter = ["status"]
    search_fields = ["payment__order__number", "stripe_refund_id", "reason"]
    raw_id_fields = ["payment", "vendor_order", "return_request", "created_by"]


@admin.register(Payout)
class PayoutAdmin(admin.ModelAdmin):
    list_display = ["vendor", "vendor_order", "amount", "method", "status", "paid_at", "created_at"]
    list_filter = ["status", "method"]
    search_fields = ["vendor__store_name", "vendor_order__order__number", "stripe_transfer_id", "reference"]
    raw_id_fields = ["vendor_order", "vendor"]
    readonly_fields = ["stripe_transfer_id", "paid_at", "created_at", "updated_at"]


@admin.register(WebhookEvent)
class WebhookEventAdmin(admin.ModelAdmin):
    list_display = ["type", "stripe_event_id", "source", "received_at", "processed_at", "attempts"]
    list_filter = ["source", "type"]
    search_fields = ["stripe_event_id", "type"]
    readonly_fields = [f.name for f in WebhookEvent._meta.fields]
