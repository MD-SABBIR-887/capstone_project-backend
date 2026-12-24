from decimal import Decimal

from django.conf import settings
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models
from django.utils import timezone
from django.utils.text import slugify

from core.models import TimeStampedModel
from locations.models import Upazila


def default_vendor_status():
    """New stores are approved at once unless the admin turned on manual approval (FR-6)."""
    return Vendor.Status.APPROVED if settings.VENDOR_AUTO_APPROVE else Vendor.Status.PENDING


PERCENT = dict(
    max_digits=5,
    decimal_places=2,
    validators=[MinValueValidator(Decimal("0")), MaxValueValidator(Decimal("100"))],
)


class MarketplaceSettings(TimeStampedModel):
    """Platform-wide settings only the admin changes (one row, pk=1). Edited in the Django admin or admin/settings/.

    There is no fixed commission in the code: the admin sets the platform rate here (0% allowed), and can give a
    store its own rate on the Vendor (FR-34).
    """

    default_commission_rate = models.DecimalField(
        **PERCENT,
        default=Decimal("0.00"),
        help_text="Percent of item sales kept by the platform for stores without their own rate. 0 = no commission.",
    )

    class Meta:
        verbose_name = "marketplace settings"
        verbose_name_plural = "marketplace settings"

    def __str__(self):
        return "Marketplace settings"

    def save(self, *args, **kwargs):
        self.pk = 1  # always the same single row
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        pass  # the settings row is never deleted

    @classmethod
    def load(cls):
        obj, _ = cls.objects.get_or_create(pk=1)
        return obj


class Vendor(TimeStampedModel):
    """A user's store. One user can own at most one store."""

    class Status(models.TextChoices):
        PENDING = "pending", "Pending"
        APPROVED = "approved", "Approved"
        REJECTED = "rejected", "Rejected"
        SUSPENDED = "suspended", "Suspended"

    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="vendor")

    # Store profile — only store_name is required to open a store (FR-5).
    store_name = models.CharField(max_length=120)
    slug = models.SlugField(max_length=140, unique=True, blank=True)
    logo = models.ImageField(upload_to="vendors/logos/", blank=True)
    banner = models.ImageField(upload_to="vendors/banners/", blank=True)
    description = models.TextField(blank=True)

    # Approval
    status = models.CharField(max_length=20, choices=Status.choices, default=default_vendor_status, db_index=True)
    status_reason = models.CharField(max_length=255, blank=True, help_text="Why it was rejected or suspended")
    approved_at = models.DateTimeField(null=True, blank=True)

    # Stripe Connect payouts (FR-7)
    stripe_account_id = models.CharField(max_length=255, blank=True)
    payouts_enabled = models.BooleanField(default=False)

    # Commission (FR-34): set by the admin only. Empty = the platform rate in MarketplaceSettings; 0 = no commission.
    commission_rate = models.DecimalField(
        **PERCENT,
        null=True,
        blank=True,
        help_text="Admin only. Percent for this store. Empty = the platform rate; 0 = no commission.",
    )

    # Shipping fee per delivery zone (FR-24, plan.md 3.14). Zones come from locations.Upazila.delivery_zone.
    shipping_fee_inside_dhaka = models.DecimalField(max_digits=10, decimal_places=2, default=Decimal("60.00"))
    shipping_fee_sub_dhaka = models.DecimalField(max_digits=10, decimal_places=2, default=Decimal("100.00"))
    shipping_fee_outside_dhaka = models.DecimalField(max_digits=10, decimal_places=2, default=Decimal("120.00"))

    # Cached from seller reviews (FR-39, FR-55)
    rating_avg = models.DecimalField(max_digits=3, decimal_places=2, default=Decimal("0.00"))
    review_count = models.PositiveIntegerField(default=0)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return self.store_name

    def save(self, *args, **kwargs):
        if not self.slug:
            self.slug = self._unique_slug()
        if self.status == self.Status.APPROVED and self.approved_at is None:
            self.approved_at = timezone.now()
        super().save(*args, **kwargs)

    def _unique_slug(self):
        base = slugify(self.store_name)[:130] or "store"
        slug, n = base, 2
        while Vendor.objects.filter(slug=slug).exclude(pk=self.pk).exists():
            slug = f"{base}-{n}"
            n += 1
        return slug

    # ---------- Helpers ----------
    @property
    def is_approved(self):
        return self.status == self.Status.APPROVED

    @property
    def can_receive_payouts(self):
        return self.is_approved and self.payouts_enabled and bool(self.stripe_account_id)

    @property
    def effective_commission_rate(self):
        """Percent the platform keeps from this vendor's item sales: the store's own rate, else the admin's platform rate."""
        if self.commission_rate is not None:
            return self.commission_rate
        return MarketplaceSettings.load().default_commission_rate

    @property
    def has_own_commission(self):
        return self.commission_rate is not None

    def shipping_fee_for(self, zone):
        """Shipping fee for a locations.Upazila.DeliveryZone value."""
        fees = {
            Upazila.DeliveryZone.INSIDE_DHAKA: self.shipping_fee_inside_dhaka,
            Upazila.DeliveryZone.SUB_DHAKA: self.shipping_fee_sub_dhaka,
            Upazila.DeliveryZone.OUTSIDE_DHAKA: self.shipping_fee_outside_dhaka,
        }
        return fees.get(zone, self.shipping_fee_outside_dhaka)

    # ---------- Admin actions (FR-6, FR-9) ----------
    def approve(self):
        self.status, self.status_reason = self.Status.APPROVED, ""
        self.approved_at = self.approved_at or timezone.now()
        self.save(update_fields=["status", "status_reason", "approved_at", "updated_at"])

    def reject(self, reason=""):
        self.status, self.status_reason = self.Status.REJECTED, reason
        self.save(update_fields=["status", "status_reason", "updated_at"])

    def suspend(self, reason=""):
        """A suspended vendor's products are hidden from everyone."""
        self.status, self.status_reason = self.Status.SUSPENDED, reason
        self.save(update_fields=["status", "status_reason", "updated_at"])
