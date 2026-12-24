from django.urls import path

from . import views

urlpatterns = [
    path("locations/divisions/", views.DivisionListView.as_view(), name="location-divisions"),
    path("locations/districts/", views.DistrictListView.as_view(), name="location-districts"),
    path("locations/upazilas/", views.UpazilaListView.as_view(), name="location-upazilas"),
    path("locations/search/", views.LocationSearchView.as_view(), name="location-search"),
]
