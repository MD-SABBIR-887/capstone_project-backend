from django.contrib import admin

from .models import CustomerSubscription, SubscriptionPlan


@admin.register(SubscriptionPlan)
class SubscriptionPlanAdmin(admin.ModelAdmin):
    list_display = ["name", "interval", "price", "currency", "member_discount_percent", "trial_days", "is_active", "position"]
    list_filter = ["interval", "is_active"]
    list_editable = ["is_active", "position"]
    search_fields = ["name", "stripe_price_id"]
    readonly_fields = ["slug", "created_at", "updated_at"]


@admin.register(CustomerSubscription)
class CustomerSubscriptionAdmin(admin.ModelAdmin):
    list_display = ["user", "plan", "status", "current_period_end", "cancel_at_period_end", "is_member"]
    list_filter = ["status", "plan", "cancel_at_period_end"]
    search_fields = ["user__email", "stripe_subscription_id"]
    autocomplete_fields = ["user"]
    list_select_related = ["user", "plan"]
    # Stripe is the source of truth; webhooks keep these fields in sync.
    readonly_fields = [
        "stripe_subscription_id", "current_period_start", "current_period_end", "trial_end",
        "canceled_at", "past_due_since", "created_at", "updated_at",
    ]

    @admin.display(boolean=True, description="Member now")
    def is_member(self, obj):
        return obj.grants_benefits
