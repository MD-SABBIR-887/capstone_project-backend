from django.contrib import admin

from .models import Order, OrderItem, ReturnRequest, ReturnRequestItem, VendorOrder, VendorOrderStatusLog


class VendorOrderInline(admin.TabularInline):
    model = VendorOrder
    extra = 0
    fields = ["vendor", "status", "subtotal", "shipping", "commission", "vendor_earning", "tracking_number"]
    readonly_fields = fields
    show_change_link = True
    can_delete = False


@admin.register(Order)
class OrderAdmin(admin.ModelAdmin):
    list_display = ["number", "email", "status", "payment_method", "payment_status", "grand_total", "is_member_order", "created_at"]
    list_filter = ["status", "payment_method", "payment_status", "is_member_order", "delivery_zone"]
    search_fields = ["number", "email", "phone", "customer__email"]
    readonly_fields = [
        "number", "customer", "subtotal", "discount_total", "shipping_total", "grand_total",
        "member_discount_percent", "paid_at", "created_at", "updated_at",
    ]
    inlines = [VendorOrderInline]
    date_hierarchy = "created_at"


class OrderItemInline(admin.TabularInline):
    model = OrderItem
    extra = 0
    fields = ["title_snapshot", "variant_name_snapshot", "regular_price", "unit_price", "quantity", "line_total"]
    readonly_fields = fields
    can_delete = False


class StatusLogInline(admin.TabularInline):
    model = VendorOrderStatusLog
    extra = 0
    fields = ["created_at", "from_status", "to_status", "changed_by", "note"]
    readonly_fields = fields
    can_delete = False


@admin.register(VendorOrder)
class VendorOrderAdmin(admin.ModelAdmin):
    list_display = ["__str__", "vendor", "status", "subtotal", "shipping", "commission", "vendor_earning", "created_at"]
    list_filter = ["status", "vendor"]
    search_fields = ["order__number", "vendor__store_name", "tracking_number"]
    # Change the status with VendorOrder.set_status() (API), so the timeline is written.
    readonly_fields = [
        "order", "vendor", "status", "subtotal", "discount_total", "shipping", "commission_rate", "commission",
        "vendor_earning", "shipped_at", "delivered_at", "completed_at", "cancelled_at", "created_at", "updated_at",
    ]
    inlines = [OrderItemInline, StatusLogInline]


class ReturnRequestItemInline(admin.TabularInline):
    model = ReturnRequestItem
    extra = 0
    raw_id_fields = ["order_item"]


@admin.register(ReturnRequest)
class ReturnRequestAdmin(admin.ModelAdmin):
    list_display = ["vendor_order", "customer", "status", "refund_amount", "created_at"]
    list_filter = ["status"]
    search_fields = ["vendor_order__order__number", "customer__email", "reason"]
    raw_id_fields = ["vendor_order", "customer"]
    inlines = [ReturnRequestItemInline]
