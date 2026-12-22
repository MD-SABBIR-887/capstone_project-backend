from django.contrib import admin

from .models import Vendor


@admin.register(Vendor)
class VendorAdmin(admin.ModelAdmin):
    list_display = ["store_name", "user", "status", "payouts_enabled", "commission_rate", "rating_avg", "created_at"]
    list_filter = ["status", "payouts_enabled"]
    search_fields = ["store_name", "slug", "user__email"]
    readonly_fields = ["slug", "approved_at", "rating_avg", "review_count", "created_at", "updated_at"]
    autocomplete_fields = ["user"]
    actions = ["approve_vendors", "suspend_vendors"]

    fieldsets = (
        (None, {"fields": ("user", "store_name", "slug", "logo", "banner", "description")}),
        ("Approval", {"fields": ("status", "status_reason", "approved_at")}),
        ("Payouts & commission", {"fields": ("stripe_account_id", "payouts_enabled", "commission_rate")}),
        ("Shipping fees", {"fields": ("shipping_fee_inside_dhaka", "shipping_fee_sub_dhaka", "shipping_fee_outside_dhaka")}),
        ("Ratings", {"fields": ("rating_avg", "review_count")}),
        ("Dates", {"fields": ("created_at", "updated_at")}),
    )

    @admin.action(description="Approve selected stores")
    def approve_vendors(self, request, queryset):
        for vendor in queryset:
            vendor.approve()

    @admin.action(description="Suspend selected stores (hides their products)")
    def suspend_vendors(self, request, queryset):
        for vendor in queryset:
            vendor.suspend("Suspended by admin.")
