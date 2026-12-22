from django.contrib import admin

from .models import District, Division, Upazila


@admin.register(Division)
class DivisionAdmin(admin.ModelAdmin):
    list_display = ["name", "bn_name", "slug"]
    search_fields = ["name", "bn_name"]


@admin.register(District)
class DistrictAdmin(admin.ModelAdmin):
    list_display = ["name", "bn_name", "division"]
    list_filter = ["division"]
    search_fields = ["name", "bn_name"]


@admin.register(Upazila)
class UpazilaAdmin(admin.ModelAdmin):
    list_display = ["name", "district", "kind", "delivery_zone"]
    list_filter = ["kind", "delivery_zone", "district__division"]
    list_editable = ["delivery_zone"]
    search_fields = ["name", "bn_name", "district__name"]
