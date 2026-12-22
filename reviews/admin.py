from django.contrib import admin

from .models import Review, SellerReview, Wishlist


class HideMixin:
    """Bulk hide/show actions. They save one by one so the rating signals run."""

    actions = ["hide_selected", "show_selected"]

    @admin.action(description="Hide selected reviews")
    def hide_selected(self, request, queryset):
        for review in queryset:
            review.is_hidden = True
            review.save(update_fields=["is_hidden", "updated_at"])

    @admin.action(description="Show selected reviews")
    def show_selected(self, request, queryset):
        for review in queryset:
            review.is_hidden = False
            review.save(update_fields=["is_hidden", "updated_at"])


@admin.register(Review)
class ReviewAdmin(HideMixin, admin.ModelAdmin):
    list_display = ["product", "customer", "rating", "is_hidden", "created_at"]
    list_filter = ["rating", "is_hidden"]
    search_fields = ["product__title", "customer__email", "text"]
    raw_id_fields = ["product", "customer", "order_item"]


@admin.register(SellerReview)
class SellerReviewAdmin(HideMixin, admin.ModelAdmin):
    list_display = ["vendor", "customer", "rating", "is_hidden", "created_at"]
    list_filter = ["rating", "is_hidden"]
    search_fields = ["vendor__store_name", "customer__email", "text"]
    raw_id_fields = ["vendor_order", "vendor", "customer"]


@admin.register(Wishlist)
class WishlistAdmin(admin.ModelAdmin):
    list_display = ["user", "product", "created_at"]
    search_fields = ["user__email", "product__title"]
    raw_id_fields = ["user", "product"]
