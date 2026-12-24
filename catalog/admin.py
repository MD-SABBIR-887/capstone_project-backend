from django.contrib import admin

from .models import Category, Product, ProductImage, ProductReport, ProductVariant


@admin.register(Category)
class CategoryAdmin(admin.ModelAdmin):
    list_display = ["name", "parent", "slug", "is_active", "position"]
    list_filter = ["is_active", "parent"]
    list_editable = ["is_active", "position"]
    search_fields = ["name", "slug"]
    prepopulated_fields = {"slug": ["name"]}
    autocomplete_fields = ["parent"]


class ProductVariantInline(admin.TabularInline):
    model = ProductVariant
    extra = 0


class ProductImageInline(admin.TabularInline):
    model = ProductImage
    extra = 0


@admin.register(Product)
class ProductAdmin(admin.ModelAdmin):
    list_display = ["title", "vendor", "category", "condition", "price", "member_price", "stock", "status", "visibility", "created_at"]
    list_filter = ["status", "condition", "visibility", "category", "vendor__status"]
    search_fields = ["title", "sku", "vendor__store_name"]
    readonly_fields = ["slug", "published_at", "rating_avg", "review_count", "sold_count", "created_at", "updated_at"]
    autocomplete_fields = ["vendor", "category"]
    list_select_related = ["vendor", "category"]
    inlines = [ProductVariantInline, ProductImageInline]


@admin.register(ProductReport)
class ProductReportAdmin(admin.ModelAdmin):
    list_display = ["product", "reason", "reporter", "status", "created_at"]
    list_filter = ["status", "reason"]
    list_editable = ["status"]
    search_fields = ["product__title", "reporter__email", "details"]
    autocomplete_fields = ["product", "reporter"]
