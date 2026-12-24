from django.urls import path
from rest_framework_simplejwt.views import TokenVerifyView

from . import views

address_list = views.AddressViewSet.as_view({"get": "list", "post": "create"})
address_detail = views.AddressViewSet.as_view({"patch": "partial_update", "delete": "destroy"})

urlpatterns = [
    path("auth/register/", views.RegisterView.as_view(), name="auth-register"),
    path("auth/verify-email/", views.VerifyEmailView.as_view(), name="auth-verify-email"),
    path("auth/resend-verification/", views.ResendVerificationView.as_view(), name="auth-resend-verification"),
    path("auth/login/", views.LoginView.as_view(), name="auth-login"),
    path("auth/refresh/", views.RefreshView.as_view(), name="auth-refresh"),
    path("auth/verify/", TokenVerifyView.as_view(), name="auth-token-verify"),  # check an access token
    path("auth/logout/", views.LogoutView.as_view(), name="auth-logout"),
    path("auth/google/", views.GoogleLoginView.as_view(), name="auth-google"),
    path("auth/password-reset/", views.PasswordResetView.as_view(), name="auth-password-reset"),
    path("auth/password-reset/confirm/", views.PasswordResetConfirmView.as_view(), name="auth-password-reset-confirm"),
    path("auth/password-change/", views.PasswordChangeView.as_view(), name="auth-password-change"),
    path("auth/me/", views.MeView.as_view(), name="auth-me"),
    path("addresses/", address_list, name="address-list"),
    path("addresses/<int:pk>/", address_detail, name="address-detail"),
]
