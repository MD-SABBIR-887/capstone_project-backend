from django.urls import path

from . import views

urlpatterns = [
    path("vendor/terms/", views.SellerTermsView.as_view(), name="vendor-terms"),
    path("vendor/apply/", views.VendorApplyView.as_view(), name="vendor-apply"),
    path("vendor/store/", views.VendorStoreView.as_view(), name="vendor-store"),
    path("vendor/stripe/onboard/", views.StripeOnboardView.as_view(), name="vendor-stripe-onboard"),
    path("vendor/stripe/status/", views.StripeStatusView.as_view(), name="vendor-stripe-status"),
    path("stores/<slug:slug>/", views.PublicStoreView.as_view(), name="store-detail"),
    path("admin/vendors/", views.AdminVendorListView.as_view(), name="admin-vendor-list"),
    path("admin/vendors/<int:pk>/approve/", views.AdminVendorActionView.as_view(vendor_action="approve"), name="admin-vendor-approve"),
    path("admin/vendors/<int:pk>/reject/", views.AdminVendorActionView.as_view(vendor_action="reject"), name="admin-vendor-reject"),
    path("admin/vendors/<int:pk>/suspend/", views.AdminVendorActionView.as_view(vendor_action="suspend"), name="admin-vendor-suspend"),
    path("admin/vendors/<int:pk>/commission/", views.AdminVendorCommissionView.as_view(), name="admin-vendor-commission"),
    path("admin/settings/", views.AdminSettingsView.as_view(), name="admin-settings"),
]
