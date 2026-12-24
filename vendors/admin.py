from django.contrib import admin

from .models import MarketplaceSettings, Vendor


@admin.register(MarketplaceSettings)
class MarketplaceSettingsAdmin(admin.ModelAdmin):
    """One row of platform settings: the commission rate for every store without its own rate (FR-34)."""

    list_display = ["__str__", "default_commission_rate", "updated_at"]
    fields = ["default_commission_rate", "updated_at"]
    readonly_fields = ["updated_at"]

    def has_add_permission(self, request):
        return not MarketplaceSettings.objects.exists()

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(Vendor)
class VendorAdmin(admin.ModelAdmin):
    list_display = ["store_name", "user", "status", "payouts_enabled", "commission_rate", "rating_avg", "created_at"]
    list_filter = ["status", "payouts_enabled"]
    list_editable = ["commission_rate"]
    search_fields = ["store_name", "slug", "user__email"]
    readonly_fields = ["slug", "approved_at", "rating_avg", "review_count", "created_at", "updated_at"]
    autocomplete_fields = ["user"]
    actions = ["approve_vendors", "suspend_vendors", "no_commission", "use_platform_commission"]

    fieldsets = (
        (None, {"fields": ("user", "store_name", "slug", "logo", "banner", "description")}),
        ("Approval", {"fields": ("status", "status_reason", "approved_at")}),
        ("Payouts & commission", {
            "fields": ("stripe_account_id", "payouts_enabled", "commission_rate"),
            "description": "Commission: leave empty to use the platform rate (Marketplace settings). 0 = no commission.",
        }),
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

    @admin.action(description="Set 0% commission for selected stores")
    def no_commission(self, request, queryset):
        queryset.update(commission_rate=0)

    @admin.action(description="Use the platform commission rate for selected stores")
    def use_platform_commission(self, request, queryset):
        queryset.update(commission_rate=None)
