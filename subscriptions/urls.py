from django.urls import path

from . import views

urlpatterns = [
    path("plans/", views.PlanListView.as_view(), name="plan-list"),
    path("subscriptions/checkout/", views.SubscriptionCheckoutView.as_view(), name="subscription-checkout"),
    path("subscriptions/me/", views.MySubscriptionView.as_view(), name="subscription-me"),
    path("subscriptions/portal/", views.BillingPortalView.as_view(), name="subscription-portal"),
]
