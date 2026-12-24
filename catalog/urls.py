from django.urls import path

from . import views

product_list = views.VendorProductViewSet.as_view({"get": "list", "post": "create"})
product_detail = views.VendorProductViewSet.as_view({"get": "retrieve", "patch": "partial_update", "delete": "destroy"})
variant_create = views.VendorVariantViewSet.as_view({"post": "create"})
variant_detail = views.VendorVariantViewSet.as_view({"patch": "partial_update", "delete": "destroy"})
image_create = views.VendorImageViewSet.as_view({"post": "create"})
image_detail = views.VendorImageViewSet.as_view({"patch": "partial_update", "delete": "destroy"})

urlpatterns = [
    path("categories/", views.CategoryTreeView.as_view(), name="category-tree"),
    path("products/", views.ProductListView.as_view(), name="product-list"),
    path("products/<slug:slug>/", views.ProductDetailView.as_view(), name="product-detail"),
    path("products/<slug:slug>/report/", views.ProductReportView.as_view(), name="product-report"),
    # Vendor (import/export before <int:pk> for readability; int converter would not match them anyway)
    path("vendor/products/import/", views.VendorProductImportView.as_view(), name="vendor-product-import"),
    path("vendor/products/export/", views.VendorProductExportView.as_view(), name="vendor-product-export"),
    path("vendor/products/", product_list, name="vendor-product-list"),
    path("vendor/products/<int:pk>/", product_detail, name="vendor-product-detail"),
    path("vendor/products/<int:product_id>/variants/", variant_create, name="vendor-variant-create"),
    path("vendor/products/<int:product_id>/variants/<int:variant_id>/", variant_detail, name="vendor-variant-detail"),
    path("vendor/products/<int:product_id>/images/", image_create, name="vendor-image-create"),
    path("vendor/products/<int:product_id>/images/<int:image_id>/", image_detail, name="vendor-image-detail"),
]
