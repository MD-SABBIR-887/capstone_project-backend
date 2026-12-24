"""Auth, profile and addresses (backend/api.md "accounts")."""
import json
import urllib.error
import urllib.parse
import urllib.request

from django.conf import settings
from django.contrib.auth.tokens import default_token_generator
from django.db import transaction
from django.utils.encoding import force_str
from django.utils.http import urlsafe_base64_decode
from rest_framework import mixins, status, viewsets
from rest_framework.exceptions import AuthenticationFailed, ValidationError
from rest_framework.generics import RetrieveUpdateAPIView
from rest_framework.parsers import FormParser, JSONParser, MultiPartParser
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.response import Response
from rest_framework.throttling import ScopedRateThrottle
from rest_framework.views import APIView
from rest_framework_simplejwt.exceptions import TokenError
from rest_framework_simplejwt.tokens import RefreshToken
from rest_framework_simplejwt.views import TokenObtainPairView, TokenRefreshView

from notifications import tasks

from . import serializers as s
from .models import Address, User
from .tokens import read_email_key


def queue(task, *args):
    """Send the email after the database change is saved (same rule as notifications.signals)."""
    transaction.on_commit(lambda: task.delay(*args))


def tokens_for(user):
    refresh = RefreshToken.for_user(user)
    return {"access": str(refresh.access_token), "refresh": str(refresh), "user": s.user_summary(user)}


class PublicView(APIView):
    permission_classes = [AllowAny]
    authentication_classes = []
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "auth"


# ---------------------------------------------------------------- Register / verify
class RegisterView(PublicView):
    """POST auth/register/"""

    def post(self, request):
        serializer = s.RegisterSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        with transaction.atomic():
            user = serializer.save()
            queue(tasks.send_verification_email, user.pk)
        return Response({"id": user.id, "email": user.email, "detail": "Verification email sent."}, status=201)


class VerifyEmailView(PublicView):
    """POST auth/verify-email/  {key}"""

    def post(self, request):
        serializer = s.KeySerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        user_id = read_email_key(serializer.validated_data["key"])
        user = User.objects.filter(pk=user_id).first() if user_id else None
        if user is None:
            raise ValidationError({"key": ["This link is invalid or has expired."]})
        if not user.email_verified:
            user.email_verified = True
            user.save(update_fields=["email_verified"])
        return Response({"detail": "Email verified."})


class ResendVerificationView(PublicView):
    """POST auth/resend-verification/  {email} — always 200, so it does not reveal who has an account."""

    def post(self, request):
        serializer = s.EmailSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        user = User.objects.filter(email=serializer.validated_data["email"], email_verified=False, is_active=True).first()
        if user:
            queue(tasks.send_verification_email, user.pk)
        return Response({"detail": "If the account exists and is not verified, we sent a new email."})


# ---------------------------------------------------------------- Login / tokens
class LoginView(TokenObtainPairView):
    """POST auth/login/  {email, password} -> {access, refresh, user}"""

    serializer_class = s.LoginSerializer
    authentication_classes = []
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "auth"


class RefreshView(TokenRefreshView):
    """POST auth/refresh/  {refresh} -> {access, refresh} (rotation on)"""

    authentication_classes = []


class LogoutView(APIView):
    """POST auth/logout/  {refresh} -> 205. The refresh token is blacklisted."""

    permission_classes = [IsAuthenticated]

    def post(self, request):
        serializer = s.RefreshTokenSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        try:
            token = RefreshToken(serializer.validated_data["refresh"])
            if str(token.get("user_id")) != str(request.user.pk):
                raise ValidationError({"refresh": ["This token belongs to another user."]})
            token.blacklist()
        except TokenError:
            raise ValidationError({"refresh": ["Token is invalid or expired."]})
        return Response(status=status.HTTP_205_RESET_CONTENT)


class GoogleLoginView(PublicView):
    """POST auth/google/  {access_token} -> same response as login (FR-4).

    The token is checked with Google. A new user is created on the first login; the email counts as verified.
    """

    TOKENINFO_URL = "https://oauth2.googleapis.com/tokeninfo"
    USERINFO_URL = "https://openidconnect.googleapis.com/v1/userinfo"

    def _get_json(self, url, token=None):
        req = urllib.request.Request(url)
        if token:
            req.add_header("Authorization", f"Bearer {token}")
        try:
            with urllib.request.urlopen(req, timeout=10) as resp:
                return json.loads(resp.read().decode())
        except (urllib.error.URLError, ValueError, TimeoutError):
            raise AuthenticationFailed("Google login failed. Please try again.")

    def post(self, request):
        serializer = s.GoogleLoginSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        token = serializer.validated_data["access_token"]

        if settings.GOOGLE_CLIENT_ID:
            info = self._get_json(f"{self.TOKENINFO_URL}?{urllib.parse.urlencode({'access_token': token})}")
            if settings.GOOGLE_CLIENT_ID not in (info.get("aud"), info.get("azp")):
                raise AuthenticationFailed("This Google token was not issued for this site.")

        profile = self._get_json(self.USERINFO_URL, token)
        email = (profile.get("email") or "").lower()
        if not email or not profile.get("email_verified"):
            raise AuthenticationFailed("Your Google account has no verified email.")

        user, created = User.objects.get_or_create(
            email=email,
            defaults={
                "first_name": profile.get("given_name", "")[:150],
                "last_name": profile.get("family_name", "")[:150],
                "email_verified": True,
            },
        )
        if created:
            user.set_unusable_password()
            user.save(update_fields=["password"])
        elif not user.email_verified:
            user.email_verified = True
            user.save(update_fields=["email_verified"])
        if not user.is_active:
            raise AuthenticationFailed("This account is disabled.")
        return Response(tokens_for(user))


# ---------------------------------------------------------------- Passwords
class PasswordResetView(PublicView):
    """POST auth/password-reset/  {email} — always 200."""

    def post(self, request):
        serializer = s.EmailSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        user = User.objects.filter(email=serializer.validated_data["email"], is_active=True).first()
        if user and user.has_usable_password():
            queue(tasks.send_password_reset, user.pk)
        return Response({"detail": "If the account exists, we sent a reset link."})


class PasswordResetConfirmView(PublicView):
    """POST auth/password-reset/confirm/  {uid, token, new_password}"""

    def post(self, request):
        serializer = s.PasswordResetConfirmSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        try:
            user = User.objects.get(pk=force_str(urlsafe_base64_decode(data["uid"])))
        except (User.DoesNotExist, ValueError, TypeError, OverflowError):
            user = None
        if user is None or not default_token_generator.check_token(user, data["token"]):
            raise ValidationError({"token": ["This reset link is invalid or has expired."]})
        try:
            s.check_password_rules(data["new_password"], user)
        except ValidationError as exc:
            raise ValidationError({"new_password": exc.detail})
        user.set_password(data["new_password"])
        # Opening the reset link from the email also proves the address.
        user.email_verified = True
        user.save(update_fields=["password", "email_verified"])
        return Response({"detail": "Password changed. You can log in now."})


class PasswordChangeView(APIView):
    """POST auth/password-change/  {old_password, new_password}"""

    permission_classes = [IsAuthenticated]

    def post(self, request):
        serializer = s.PasswordChangeSerializer(data=request.data, context={"request": request})
        serializer.is_valid(raise_exception=True)
        request.user.set_password(serializer.validated_data["new_password"])
        request.user.save(update_fields=["password"])
        return Response({"detail": "Password changed."})


# ---------------------------------------------------------------- Profile
class MeView(RetrieveUpdateAPIView):
    """GET / PATCH auth/me/ (multipart when an avatar is sent)"""

    serializer_class = s.MeSerializer
    permission_classes = [IsAuthenticated]
    parser_classes = [JSONParser, MultiPartParser, FormParser]
    http_method_names = ["get", "patch", "options"]

    def get_object(self):
        return self.request.user


# ---------------------------------------------------------------- Addresses
class AddressViewSet(
    mixins.ListModelMixin, mixins.CreateModelMixin, mixins.UpdateModelMixin, mixins.DestroyModelMixin,
    viewsets.GenericViewSet,
):
    """GET/POST addresses/, PATCH/DELETE addresses/{id}/ — only the user's own addresses."""

    serializer_class = s.AddressSerializer
    permission_classes = [IsAuthenticated]
    pagination_class = None
    http_method_names = ["get", "post", "patch", "delete", "options"]

    def get_queryset(self):
        return Address.objects.filter(user=self.request.user).select_related("division", "district", "upazila")

    def perform_create(self, serializer):
        serializer.save(user=self.request.user)

    def perform_destroy(self, instance):
        was_default = instance.is_default
        user = instance.user
        instance.delete()
        if was_default:  # keep one default address when others remain
            nxt = Address.objects.filter(user=user).order_by("-created_at").first()
            if nxt:
                nxt.is_default = True
                nxt.save()
