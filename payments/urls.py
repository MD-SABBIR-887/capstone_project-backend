from django.urls import path

from . import views

urlpatterns = [
    path("payments/webhook/", views.StripeWebhookView.as_view(), name="stripe-webhook"),
    path("payments/connect-webhook/", views.StripeConnectWebhookView.as_view(), name="stripe-connect-webhook"),
    path("vendor/earnings/", views.VendorEarningsView.as_view(), name="vendor-earnings"),
    path("admin/orders/<str:number>/refund/", views.AdminRefundView.as_view(), name="admin-order-refund"),
]
