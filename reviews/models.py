"""Product reviews (FR-38), seller reviews (FR-55) and the wishlist (FR-40)."""
from decimal import ROUND_HALF_UP, Decimal

from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models
from django.db.models import Avg, Count, Q

from core.models import TimeStampedModel

REVIEWABLE_STATUSES = ("delivered", "completed")  # orders.VendorOrder.Status values
RATING_VALIDATORS = [MinValueValidator(1), MaxValueValidator(5)]


def _rating_check(name):
    return models.CheckConstraint(condition=Q(rating__gte=1, rating__lte=5), name=name)


def _average(qs):
    data = qs.aggregate(avg=Avg("rating"), count=Count("id"))
    avg = Decimal(str(data["avg"] or 0)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    return avg, data["count"]


# ---------------------------------------------------------------- Product review
class Review(TimeStampedModel):
    """A product review. Only a buyer whose item was delivered can write one, once per order item (FR-38)."""

    product = models.ForeignKey("catalog.Product", on_delete=models.CASCADE, related_name="reviews")
    customer = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="reviews")
    order_item = models.OneToOneField("orders.OrderItem", on_delete=models.PROTECT, related_name="review")
    rating = models.PositiveSmallIntegerField(validators=RATING_VALIDATORS)
    text = models.TextField(blank=True)
    is_hidden = models.BooleanField(default=False, help_text="Hidden by an admin (FR-39)")
    hidden_reason = models.CharField(max_length=255, blank=True)

    class Meta:
        ordering = ["-created_at"]
        indexes = [models.Index(fields=["product", "is_hidden", "-created_at"])]
        constraints = [_rating_check("review_rating_1_to_5")]

    def __str__(self):
        return f"{self.rating}★ {self.product} by {self.customer}"

    def clean(self):
        item = self.order_item if self.order_item_id else None
        if item is None:
            return
        if self.product_id and item.product_id != self.product_id:
            raise ValidationError({"order_item": "This order item is not for this product."})
        if self.customer_id and item.vendor_order.order.customer_id != self.customer_id:
            raise ValidationError({"order_item": "You can only review your own purchases."})
        if item.vendor_order.status not in REVIEWABLE_STATUSES:
            raise ValidationError({"order_item": "You can review a product after it is delivered."})

    @staticmethod
    def update_product_rating(product):
        """Recalculate the cached rating on the product from visible reviews."""
        avg, count = _average(Review.objects.filter(product_id=product.pk, is_hidden=False))
        # filter().update(): no error if the product is being deleted at the same time (cascade).
        type(product).objects.filter(pk=product.pk).update(rating_avg=avg, review_count=count)
        product.rating_avg, product.review_count = avg, count


# ---------------------------------------------------------------- Seller review
class SellerReview(TimeStampedModel):
    """The buyer rates the seller after delivery, once per vendor order (FR-55). Shown on the store page and
    read by the chatbot's get_seller_reviews tool."""

    vendor_order = models.OneToOneField("orders.VendorOrder", on_delete=models.CASCADE, related_name="seller_review")
    vendor = models.ForeignKey("vendors.Vendor", on_delete=models.CASCADE, related_name="seller_reviews")
    customer = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="seller_reviews")
    rating = models.PositiveSmallIntegerField(validators=RATING_VALIDATORS)
    text = models.TextField(blank=True)
    is_hidden = models.BooleanField(default=False)
    hidden_reason = models.CharField(max_length=255, blank=True)

    class Meta:
        ordering = ["-created_at"]
        indexes = [models.Index(fields=["vendor", "is_hidden", "-created_at"])]
        constraints = [_rating_check("seller_review_rating_1_to_5")]

    def __str__(self):
        return f"{self.rating}★ {self.vendor} by {self.customer}"

    def clean(self):
        vo = self.vendor_order if self.vendor_order_id else None
        if vo is None:
            return
        if self.vendor_id and vo.vendor_id != self.vendor_id:
            raise ValidationError({"vendor": "This vendor order belongs to another store."})
        if self.customer_id and vo.order.customer_id != self.customer_id:
            raise ValidationError({"vendor_order": "You can only review sellers you bought from."})
        if vo.status not in REVIEWABLE_STATUSES:
            raise ValidationError({"vendor_order": "You can review the seller after delivery."})

    def save(self, *args, **kwargs):
        if self.vendor_order_id and not self.vendor_id:
            self.vendor_id = self.vendor_order.vendor_id
        super().save(*args, **kwargs)

    @staticmethod
    def update_vendor_rating(vendor):
        """Recalculate the store's cached rating from visible seller reviews."""
        avg, count = _average(SellerReview.objects.filter(vendor_id=vendor.pk, is_hidden=False))
        type(vendor).objects.filter(pk=vendor.pk).update(rating_avg=avg, review_count=count)
        vendor.rating_avg, vendor.review_count = avg, count


# ---------------------------------------------------------------- Wishlist
class Wishlist(models.Model):
    """A product a user saved for later (FR-40). One row per user + product."""

    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="wishlist")
    product = models.ForeignKey("catalog.Product", on_delete=models.CASCADE, related_name="wishlisted_by")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]
        constraints = [models.UniqueConstraint(fields=["user", "product"], name="unique_wishlist_item")]

    def __str__(self):
        return f"{self.user} ♥ {self.product}"
