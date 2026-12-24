from django.contrib.auth.models import AbstractUser
from django.core.exceptions import ValidationError
from django.core.validators import RegexValidator
from django.db import models, transaction

from core.models import TimeStampedModel
from locations.models import District, Division, Upazila

from .managers import UserManager

# Bangladeshi mobile number: 01 + operator digit (3-9) + 8 digits, e.g. 01712345678.
bd_phone_validator = RegexValidator(
    regex=r"^01[3-9]\d{8}$",
    message="Enter a valid Bangladeshi mobile number, e.g. 01712345678.",
)


class User(AbstractUser):
    """Custom user that logs in with email. One user can be a customer and own a store."""

    username = None  # email is the login field
    email = models.EmailField("email address", unique=True)
    email_verified = models.BooleanField(default=False, help_text="Set by the verification link (FR-1)")
    phone = models.CharField(max_length=11, blank=True, validators=[bd_phone_validator])
    avatar = models.ImageField(upload_to="avatars/", blank=True)
    stripe_customer_id = models.CharField(max_length=255, blank=True)

    USERNAME_FIELD = "email"
    REQUIRED_FIELDS = []  # asked by createsuperuser besides email and password

    objects = UserManager()

    class Meta:
        ordering = ["-date_joined"]

    def __str__(self):
        return self.email

    def save(self, *args, **kwargs):
        if self.email:
            self.email = self.email.lower()
        super().save(*args, **kwargs)


class Address(TimeStampedModel):
    """A saved shipping address. Division -> District -> Upazila come from the locations app."""

    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name="addresses")
    full_name = models.CharField(max_length=120)
    phone = models.CharField(max_length=11, validators=[bd_phone_validator])
    division = models.ForeignKey(Division, on_delete=models.PROTECT, related_name="+")
    district = models.ForeignKey(District, on_delete=models.PROTECT, related_name="+")
    upazila = models.ForeignKey(Upazila, on_delete=models.PROTECT, related_name="+")
    area = models.CharField(max_length=120, blank=True, help_text="Union, village or neighbourhood")
    line1 = models.CharField("address line", max_length=255, help_text="House, road, landmark")
    postcode = models.CharField(max_length=10, blank=True)
    is_default = models.BooleanField(default=False)

    class Meta:
        verbose_name_plural = "addresses"
        ordering = ["-is_default", "-created_at"]
        constraints = [
            models.UniqueConstraint(
                fields=["user"],
                condition=models.Q(is_default=True),
                name="one_default_address_per_user",
            ),
        ]

    def __str__(self):
        return f"{self.full_name}, {self.line1}, {self.upazila.name}, {self.district.name}"

    def clean(self):
        errors = {}
        if self.district_id and self.division_id and self.district.division_id != self.division_id:
            errors["district"] = "This district is not in the selected division."
        if self.upazila_id and self.district_id and self.upazila.district_id != self.district_id:
            errors["upazila"] = "This upazila/thana is not in the selected district."
        if errors:
            raise ValidationError(errors)

    def save(self, *args, **kwargs):
        with transaction.atomic():
            # The user's first address becomes the default.
            if not self.is_default and not Address.objects.filter(user=self.user_id).exclude(pk=self.pk).exists():
                self.is_default = True
            # Only one default per user: unset the others first.
            if self.is_default:
                Address.objects.filter(user=self.user_id, is_default=True).exclude(pk=self.pk).update(
                    is_default=False
                )
            super().save(*args, **kwargs)

    def as_snapshot(self):
        """Names (not IDs) saved into Order.shipping_address at checkout."""
        return {
            "full_name": self.full_name,
            "phone": self.phone,
            "line1": self.line1,
            "area": self.area,
            "upazila": self.upazila.name,
            "district": self.district.name,
            "division": self.division.name,
            "postcode": self.postcode,
            "delivery_zone": self.upazila.delivery_zone,
        }
