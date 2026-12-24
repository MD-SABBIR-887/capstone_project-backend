from django.urls import path

from . import views

urlpatterns = [
    path("vendor/stats/", views.VendorStatsView.as_view(), name="vendor-stats"),
    path("admin/reports/", views.AdminReportView.as_view(), name="admin-reports"),
    path("admin/reports/listings/", views.AdminReportedListingsView.as_view(), name="admin-reported-listings"),
    path("admin/reports/listings/<int:pk>/", views.AdminReportedListingUpdateView.as_view(), name="admin-reported-listing"),
]
