from django.contrib import admin

from .models import Cart, CartItem


class CartItemInline(admin.TabularInline):
    model = CartItem
    extra = 0
    autocomplete_fields = ["product"]
    raw_id_fields = ["variant"]


@admin.register(Cart)
class CartAdmin(admin.ModelAdmin):
    list_display = ["__str__", "user", "item_count", "updated_at"]
    search_fields = ["user__email", "token"]
    readonly_fields = ["token", "created_at", "updated_at"]
    autocomplete_fields = ["user"]
    inlines = [CartItemInline]
