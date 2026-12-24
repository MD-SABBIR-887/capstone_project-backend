from django.urls import path

from . import views

urlpatterns = [
    path("checkout/", views.CheckoutView.as_view(), name="checkout"),
    path("orders/", views.MyOrderListView.as_view(), name="order-list"),
    path("orders/track/", views.OrderTrackView.as_view(), name="order-track"),  # before orders/<number>/
    path("orders/<str:number>/", views.MyOrderDetailView.as_view(), name="order-detail"),
    path("orders/<str:number>/cancel/", views.OrderCancelView.as_view(), name="order-cancel"),
    path("orders/<str:number>/return/", views.OrderReturnView.as_view(), name="order-return"),
    path("vendor/orders/", views.VendorOrderListView.as_view(), name="vendor-order-list"),
    path("vendor/orders/<int:pk>/", views.VendorOrderDetailView.as_view(), name="vendor-order-detail"),
]
