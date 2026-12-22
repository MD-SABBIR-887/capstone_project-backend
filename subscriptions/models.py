from datetime import timedelta
from decimal import Decimal

from django.conf import settings
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models
from django.utils import timezone
from django.utils.text import slugify

from core.models import TimeStampedModel


class SubscriptionPlan(TimeStampedModel):
    """A membership plan the admin defines, e.g. Monthly or Yearly (FR-16)."""

    class Interval(models.TextChoices):
        MONTH = "month", "Monthly"
        YEAR = "year", "Yearly"

    name = models.CharField(max_length=80)
    slug = models.SlugField(max_length=100, unique=True, blank=True)
    description = models.TextField(blank=True)
    benefits = models.JSONField(default=list, blank=True, help_text='List of short texts, e.g. ["Member prices"]')

    interval = models.CharField(max_length=10, choices=Interval.choices)
    price = models.DecimalField(max_digits=10, decimal_places=2, validators=[MinValueValidator(Decimal("0.00"))])
    currency = models.CharField(max_length=3, default="bdt", help_text="ISO code, lower case (Stripe style)")
    member_discount_percent = models.DecimalField(
        max_digits=5,
        decimal_places=2,
        default=Decimal("0.00"),
        validators=[MinValueValidator(Decimal("0")), MaxValueValidator(Decimal("100"))],
        help_text="Used when a product has no member price (FR-18)",
    )
    trial_days = models.PositiveSmallIntegerField(default=0, help_text="0 = no free trial")

    stripe_product_id = models.CharField(max_length=255, blank=True)
    stripe_price_id = models.CharField(max_length=255, unique=True, null=True, blank=True)

    is_active = models.BooleanField(default=True, help_text="Inactive plans cannot be bought; members keep them")
    position = models.PositiveSmallIntegerField(default=0, help_text="Sort order on the plans page")

    class Meta:
        ordering = ["position", "price"]

    def __str__(self):
        return f"{self.name} ({self.price} {self.currency.upper()}/{self.interval})"

    def save(self, *args, **kwargs):
        if not self.slug:
            base = slugify(self.name) or "plan"
            slug, n = base, 2
            while SubscriptionPlan.objects.filter(slug=slug).exclude(pk=self.pk).exists():
                slug = f"{base}-{n}"
                n += 1
            self.slug = slug
        super().save(*args, **kwargs)


class CustomerSubscription(TimeStampedModel):
    """A customer's membership, kept in sync with Stripe by webhooks (FR-17 to FR-20).

    One row per user: re-subscribing updates the same row.
    """

    class Status(models.TextChoices):
        # Same values as Stripe's subscription.status
        INCOMPLETE = "incomplete", "Incomplete"
        INCOMPLETE_EXPIRED = "incomplete_expired", "Incomplete (expired)"
        TRIALING = "trialing", "Trialing"
        ACTIVE = "active", "Active"
        PAST_DUE = "past_due", "Past due"
        UNPAID = "unpaid", "Unpaid"
        CANCELED = "canceled", "Canceled"
        PAUSED = "paused", "Paused"

    ACTIVE_STATUSES = (Status.ACTIVE, Status.TRIALING)

    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="subscription")
    plan = models.ForeignKey(SubscriptionPlan, on_delete=models.PROTECT, related_name="subscriptions")

    stripe_subscription_id = models.CharField(max_length=255, unique=True, null=True, blank=True)
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.INCOMPLETE, db_index=True)

    current_period_start = models.DateTimeField(null=True, blank=True)
    current_period_end = models.DateTimeField(null=True, blank=True, db_index=True)
    trial_end = models.DateTimeField(null=True, blank=True)
    cancel_at_period_end = models.BooleanField(default=False, help_text="Cancelled by the user; ends at period end")
    canceled_at = models.DateTimeField(null=True, blank=True)
    past_due_since = models.DateTimeField(null=True, blank=True, help_text="Start of the grace period (FR-19)")

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return f"{self.user} — {self.plan.name} ({self.status})"

    @property
    def grace_ends_at(self):
        if self.status != self.Status.PAST_DUE or self.past_due_since is None:
            return None
        return self.past_due_since + timedelta(days=settings.MEMBERSHIP_GRACE_DAYS)

    @property
    def grants_benefits(self):
        """True while the user gets member prices and members-only products (FR-18, FR-19).

        - active / trialing: until current_period_end
        - past_due (failed renewal): until the grace period ends
        - anything else: no
        """
        now = timezone.now()
        if self.status in self.ACTIVE_STATUSES:
            return self.current_period_end is not None and self.current_period_end > now
        if self.status == self.Status.PAST_DUE:
            ends = self.grace_ends_at
            return ends is not None and ends > now
        return False

    @property
    def member_discount_percent(self):
        return self.plan.member_discount_percent

    def save(self, *args, **kwargs):
        # Start / clear the grace-period clock when the status changes.
        if self.status == self.Status.PAST_DUE and self.past_due_since is None:
            self.past_due_since = timezone.now()
        elif self.status != self.Status.PAST_DUE:
            self.past_due_since = None
        if self.status == self.Status.CANCELED and self.canceled_at is None:
            self.canceled_at = timezone.now()
        super().save(*args, **kwargs)
