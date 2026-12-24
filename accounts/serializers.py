from django.contrib.auth import password_validation
from django.core.exceptions import ValidationError as DjangoValidationError
from rest_framework import serializers
from rest_framework_simplejwt.serializers import TokenObtainPairSerializer

from core.membership import get_active_subscription, is_active_member
from core.utils import absolute_url
from locations.models import District, Division, Upazila

from .models import Address, User


def user_summary(user):
    """The small user object returned with the login tokens."""
    return {
        "id": user.id,
        "email": user.email,
        "is_vendor": hasattr(user, "vendor"),
        "is_member": is_active_member(user),
        "is_staff": user.is_staff,
    }


def check_password_rules(password, user=None):
    try:
        password_validation.validate_password(password, user)
    except DjangoValidationError as exc:
        raise serializers.ValidationError(list(exc.messages))
    return password


# ---------------------------------------------------------------- Auth
class RegisterSerializer(serializers.ModelSerializer):
    password = serializers.CharField(write_only=True, style={"input_type": "password"})

    class Meta:
        model = User
        fields = ["id", "email", "password", "first_name", "last_name"]
        extra_kwargs = {"first_name": {"required": False}, "last_name": {"required": False}}

    def validate_email(self, value):
        value = value.lower()
        if User.objects.filter(email=value).exists():
            raise serializers.ValidationError("A user with this email already exists.")
        return value

    def validate(self, attrs):
        candidate = User(email=attrs["email"], first_name=attrs.get("first_name", ""), last_name=attrs.get("last_name", ""))
        try:
            check_password_rules(attrs["password"], candidate)
        except serializers.ValidationError as exc:  # report it on the password field, not as non_field_errors
            raise serializers.ValidationError({"password": exc.detail})
        return attrs

    def create(self, validated_data):
        return User.objects.create_user(**validated_data)


class LoginSerializer(TokenObtainPairSerializer):
    """Email + password -> access, refresh and a small user object."""

    def validate(self, attrs):
        attrs[self.username_field] = attrs[self.username_field].lower()
        data = super().validate(attrs)
        data["user"] = user_summary(self.user)
        return data


class EmailSerializer(serializers.Serializer):
    email = serializers.EmailField()

    def validate_email(self, value):
        return value.lower()


class KeySerializer(serializers.Serializer):
    key = serializers.CharField()


class RefreshTokenSerializer(serializers.Serializer):
    refresh = serializers.CharField()


class GoogleLoginSerializer(serializers.Serializer):
    access_token = serializers.CharField()


class PasswordResetConfirmSerializer(serializers.Serializer):
    uid = serializers.CharField()
    token = serializers.CharField()
    new_password = serializers.CharField(style={"input_type": "password"})


class PasswordChangeSerializer(serializers.Serializer):
    old_password = serializers.CharField(style={"input_type": "password"})
    new_password = serializers.CharField(style={"input_type": "password"})

    def validate_old_password(self, value):
        if not self.context["request"].user.check_password(value):
            raise serializers.ValidationError("Your current password is wrong.")
        return value

    def validate_new_password(self, value):
        return check_password_rules(value, self.context["request"].user)


# ---------------------------------------------------------------- Profile
class MeSerializer(serializers.ModelSerializer):
    avatar = serializers.ImageField(required=False, allow_null=True)
    is_vendor = serializers.SerializerMethodField()
    vendor_slug = serializers.SerializerMethodField()
    is_member = serializers.SerializerMethodField()
    membership_ends = serializers.SerializerMethodField()

    class Meta:
        model = User
        fields = [
            "id", "email", "email_verified", "first_name", "last_name", "phone", "avatar",
            "is_vendor", "vendor_slug", "is_member", "membership_ends", "is_staff",
        ]
        read_only_fields = ["id", "email", "email_verified", "is_staff"]

    def to_representation(self, instance):
        data = super().to_representation(instance)
        data["avatar"] = absolute_url(self.context.get("request"), instance.avatar)
        return data

    def get_is_vendor(self, obj):
        return hasattr(obj, "vendor")

    def get_vendor_slug(self, obj):
        vendor = getattr(obj, "vendor", None)
        return vendor.slug if vendor else None

    def get_is_member(self, obj):
        return is_active_member(obj)

    def get_membership_ends(self, obj):
        sub = get_active_subscription(obj)
        if sub is None:
            return None
        ends = sub.grace_ends_at if sub.status == sub.Status.PAST_DUE else sub.current_period_end
        return serializers.DateTimeField().to_representation(ends) if ends else None


# ---------------------------------------------------------------- Addresses
class AddressSerializer(serializers.ModelSerializer):
    """Write with IDs (division, district, upazila); read with nested names."""

    division = serializers.PrimaryKeyRelatedField(queryset=Division.objects.all())
    district = serializers.PrimaryKeyRelatedField(queryset=District.objects.all())
    upazila = serializers.PrimaryKeyRelatedField(queryset=Upazila.objects.all())

    class Meta:
        model = Address
        fields = ["id", "full_name", "phone", "division", "district", "upazila", "area", "line1", "postcode", "is_default"]

    def validate(self, attrs):
        division = attrs.get("division", getattr(self.instance, "division", None))
        district = attrs.get("district", getattr(self.instance, "district", None))
        upazila = attrs.get("upazila", getattr(self.instance, "upazila", None))
        validate_area_chain(division, district, upazila)
        return attrs

    def to_representation(self, instance):
        return {
            "id": instance.id,
            "full_name": instance.full_name,
            "phone": instance.phone,
            "division": {"id": instance.division_id, "name": instance.division.name},
            "district": {"id": instance.district_id, "name": instance.district.name},
            "upazila": {
                "id": instance.upazila_id,
                "name": instance.upazila.name,
                "delivery_zone": instance.upazila.delivery_zone,
            },
            "area": instance.area,
            "line1": instance.line1,
            "postcode": instance.postcode,
            "is_default": instance.is_default,
        }


def validate_area_chain(division, district, upazila):
    errors = {}
    if division and district and district.division_id != division.id:
        errors["district"] = ["This district is not in the selected division."]
    if district and upazila and upazila.district_id != district.id:
        errors["upazila"] = ["This upazila/thana is not in the selected district."]
    if errors:
        raise serializers.ValidationError(errors)
