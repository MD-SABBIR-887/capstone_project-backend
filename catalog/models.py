from decimal import ROUND_HALF_UP, Decimal

from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.validators import MinValueValidator
from django.db import models
from django.utils import timezone
from django.utils.text import slugify

from core.membership import is_active_member
from core.models import TimeStampedModel

MONEY = dict(max_digits=10, decimal_places=2, validators=[MinValueValidator(Decimal("0.00"))])
CENT = Decimal("0.01")


def unique_slug(model, value, instance_pk=None, max_length=200):
    """slugify(value), adding -2, -3 ... until it is unique for the model."""
    base = slugify(value)[: max_length - 10] or "item"
    slug, n = base, 2
    while model.objects.filter(slug=slug).exclude(pk=instance_pk).exists():
        slug = f"{base}-{n}"
        n += 1
    return slug


def member_unit_price(price, member_price, discount_percent):
    """Price rule (plan.md): member price if set, else price minus the plan's member discount."""
    if member_price is not None:
        return member_price
    if discount_percent:
        return (price * (Decimal("100") - Decimal(str(discount_percent))) / Decimal("100")).quantize(
            CENT, rounding=ROUND_HALF_UP
        )
    return price


# ---------------------------------------------------------------- Category
class Category(TimeStampedModel):
    """Admin-managed category tree (FR-13). Vendors pick one; they cannot create one."""

    name = models.CharField(max_length=100)
    slug = models.SlugField(max_length=120, unique=True, blank=True)
    parent = models.ForeignKey("self", on_delete=models.PROTECT, null=True, blank=True, related_name="children")
    is_active = models.BooleanField(default=True)
    position = models.PositiveSmallIntegerField(default=0, help_text="Sort order among siblings")

    class Meta:
        verbose_name_plural = "categories"
        ordering = ["position", "name"]
        constraints = [
            # nulls_distinct=False so two top-level categories (parent NULL) cannot share a name.
            models.UniqueConstraint(
                fields=["parent", "name"], name="unique_category_name_per_parent", nulls_distinct=False
            ),
        ]

    def __str__(self):
        return f"{self.parent} › {self.name}" if self.parent_id else self.name

    def clean(self):
        # No loops: a category cannot be its own ancestor.
        node = self.parent
        while node is not None:
            if node.pk == self.pk:
                raise ValidationError({"parent": "A category cannot be inside itself."})
            node = node.parent

    def save(self, *args, **kwargs):
        if not self.slug:
            self.slug = unique_slug(Category, self.name, self.pk, 120)
        super().save(*args, **kwargs)

    def descendant_ids(self):
        """IDs of this category and all categories below it (for ?category= filtering)."""
        ids, frontier = [self.pk], [self.pk]
        while frontier:
            frontier = list(Category.objects.filter(parent_id__in=frontier).values_list("pk", flat=True))
            ids.extend(frontier)
        return ids


# ---------------------------------------------------------------- Product
class ProductQuerySet(models.QuerySet):
    def visible_to(self, user):
        """THE one place that decides who sees a product (FR-9, FR-21). Use it for every buyer-facing query."""
        qs = self.filter(status=Product.Status.PUBLISHED, vendor__status="approved", category__is_active=True)
        if not is_active_member(user):
            qs = qs.filter(visibility=Product.Visibility.PUBLIC)
        return qs

    def for_vendor(self, vendor):
        """All of a vendor's own products, any status (vendor dashboard)."""
        return self.filter(vendor=vendor)


class Product(TimeStampedModel):
    class Status(models.TextChoices):
        DRAFT = "draft", "Draft"
        PUBLISHED = "published", "Published"
        ARCHIVED = "archived", "Archived"

    class Visibility(models.TextChoices):
        PUBLIC = "public", "Public"
        MEMBERS_ONLY = "members_only", "Members only"

    class Condition(models.TextChoices):
        """New or second-hand (FR-56). The three used grades are what buyers expect to see."""

        NEW = "new", "New"
        LIKE_NEW = "like_new", "Used – like new"
        GOOD = "good", "Used – good"
        FAIR = "fair", "Used – fair"

    USED_CONDITIONS = (Condition.LIKE_NEW, Condition.GOOD, Condition.FAIR)

    vendor = models.ForeignKey("vendors.Vendor", on_delete=models.CASCADE, related_name="products")
    category = models.ForeignKey(Category, on_delete=models.PROTECT, related_name="products")

    title = models.CharField(max_length=200)
    slug = models.SlugField(max_length=220, unique=True, blank=True)
    description = models.TextField(blank=True)

    price = models.DecimalField(**MONEY)
    member_price = models.DecimalField(**MONEY, null=True, blank=True, help_text="Optional price for members")
    stock = models.PositiveIntegerField(default=0, help_text="Used when the product has no variants")
    sku = models.CharField("SKU", max_length=64, blank=True)

    condition = models.CharField(max_length=20, choices=Condition.choices, default=Condition.NEW, db_index=True)
    condition_note = models.CharField(
        max_length=255, blank=True, help_text="Used items: what the buyer should know (wear, marks, missing parts)"
    )

    visibility = models.CharField(max_length=20, choices=Visibility.choices, default=Visibility.PUBLIC)
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.DRAFT)
    published_at = models.DateTimeField(null=True, blank=True)

    # Cached counters (updated by reviews / orders)
    rating_avg = models.DecimalField(max_digits=3, decimal_places=2, default=Decimal("0.00"))
    review_count = models.PositiveIntegerField(default=0)
    sold_count = models.PositiveIntegerField(default=0, help_text="Used for 'popularity' sorting")

    objects = ProductQuerySet.as_manager()

    class Meta:
        ordering = ["-created_at"]
        indexes = [
            models.Index(fields=["status", "visibility"]),
            models.Index(fields=["vendor", "status"]),
            models.Index(fields=["category", "status"]),
            models.Index(fields=["price"]),
            models.Index(fields=["-created_at"]),
            models.Index(fields=["-sold_count"]),
        ]
        constraints = [
            models.UniqueConstraint(
                fields=["vendor", "sku"], condition=~models.Q(sku=""), name="unique_product_sku_per_vendor"
            ),
            models.CheckConstraint(
                condition=models.Q(member_price__isnull=True) | models.Q(member_price__lte=models.F("price")),
                name="product_member_price_lte_price",
            ),
        ]

    def __str__(self):
        return self.title

    def clean(self):
        if self.member_price is not None and self.price is not None and self.member_price > self.price:
            raise ValidationError({"member_price": "Member price cannot be higher than the normal price."})
        if self.status == self.Status.PUBLISHED and self.vendor_id and not self.vendor.is_approved:
            raise ValidationError({"status": "Your store must be approved before you can publish products."})
        if self.category_id and not self.category.is_active:
            raise ValidationError({"category": "This category is not available."})

    def save(self, *args, **kwargs):
        if not self.slug:
            self.slug = unique_slug(Product, self.title, self.pk, 220)
        if self.condition == self.Condition.NEW:
            self.condition_note = ""  # the note only describes used items
        if self.status == self.Status.PUBLISHED and self.published_at is None:
            self.published_at = timezone.now()
        super().save(*args, **kwargs)

    # ---------- Helpers ----------
    @property
    def is_used(self):
        return self.condition in self.USED_CONDITIONS

    @property
    def has_variants(self):
        return self.variants.filter(is_active=True).exists()

    @property
    def total_stock(self):
        if self.has_variants:
            return sum(self.variants.filter(is_active=True).values_list("stock", flat=True))
        return self.stock

    @property
    def in_stock(self):
        return self.total_stock > 0

    def unit_price(self, is_member=False, discount_percent=None):
        """Price this buyer pays for the product itself (no variant)."""
        if not is_member:
            return self.price
        return member_unit_price(self.price, self.member_price, discount_percent)


# ---------------------------------------------------------------- Variant
class ProductVariant(TimeStampedModel):
    """Optional size/colour etc. with its own stock and optional price (FR-10)."""

    product = models.ForeignKey(Product, on_delete=models.CASCADE, related_name="variants")
    name = models.CharField(max_length=100, help_text='e.g. "M" or "Red / XL"')
    sku = models.CharField("SKU", max_length=64, blank=True)
    price_override = models.DecimalField(**MONEY, null=True, blank=True, help_text="Empty = product price")
    member_price_override = models.DecimalField(**MONEY, null=True, blank=True, help_text="Empty = product member price")
    stock = models.PositiveIntegerField(default=0)
    is_active = models.BooleanField(default=True)
    position = models.PositiveSmallIntegerField(default=0)

    class Meta:
        ordering = ["position", "id"]
        constraints = [
            models.UniqueConstraint(fields=["product", "name"], name="unique_variant_name_per_product"),
        ]

    def __str__(self):
        return f"{self.product.title} — {self.name}"

    @property
    def price(self):
        return self.price_override if self.price_override is not None else self.product.price

    @property
    def member_price(self):
        if self.member_price_override is not None:
            return self.member_price_override
        # Product member price only applies when the variant does not change the price.
        return self.product.member_price if self.price_override is None else None

    def clean(self):
        if self.member_price is not None and self.member_price > self.price:
            raise ValidationError({"member_price_override": "Member price cannot be higher than the normal price."})

    def unit_price(self, is_member=False, discount_percent=None):
        if not is_member:
            return self.price
        return member_unit_price(self.price, self.member_price, discount_percent)


# ---------------------------------------------------------------- Image
class ProductImage(TimeStampedModel):
    product = models.ForeignKey(Product, on_delete=models.CASCADE, related_name="images")
    image = models.ImageField(upload_to="products/%Y/%m/")
    alt_text = models.CharField(max_length=200, blank=True)
    position = models.PositiveSmallIntegerField(default=0, help_text="0 = main image")

    class Meta:
        ordering = ["position", "id"]

    def __str__(self):
        return f"Image {self.position} of {self.product}"


# ---------------------------------------------------------------- Report listing
class ProductReport(TimeStampedModel):
    """A buyer reports a listing (FR-6 "Report listing" button). Reviewed by admins."""

    class Reason(models.TextChoices):
        COUNTERFEIT = "counterfeit", "Counterfeit or fake"
        WRONG_CATEGORY = "wrong_category", "Wrong category"
        OFFENSIVE = "offensive", "Offensive content"
        SCAM = "scam", "Scam or fraud"
        OTHER = "other", "Other"

    class Status(models.TextChoices):
        OPEN = "open", "Open"
        ACTIONED = "actioned", "Action taken"
        DISMISSED = "dismissed", "Dismissed"

    product = models.ForeignKey(Product, on_delete=models.CASCADE, related_name="reports")
    reporter = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, related_name="product_reports"
    )
    reason = models.CharField(max_length=20, choices=Reason.choices)
    details = models.TextField(blank=True)
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.OPEN, db_index=True)
    admin_note = models.TextField(blank=True)

    class Meta:
        ordering = ["-created_at"]
        constraints = [
            models.UniqueConstraint(fields=["product", "reporter"], name="one_report_per_user_per_product"),
        ]

    def __str__(self):
        return f"{self.get_reason_display()} — {self.product}"
