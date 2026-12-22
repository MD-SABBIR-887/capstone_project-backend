"""Shopping cart. Prices are NOT stored here: they are recalculated on the server every time (FR-23)."""
import uuid

from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models, transaction

from core.models import TimeStampedModel

MAX_QUANTITY_PER_ITEM = 99


class Cart(TimeStampedModel):
    """One cart per logged-in user, or one per guest identified by `token` (X-Cart-Token header).

    A cart can hold items from several vendors (FR-22).
    """

    user = models.OneToOneField(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, null=True, blank=True, related_name="cart"
    )
    token = models.UUIDField(default=uuid.uuid4, unique=True, editable=False, help_text="Guest cart ID")

    class Meta:
        ordering = ["-updated_at"]

    def __str__(self):
        return f"Cart of {self.user}" if self.user_id else f"Guest cart {self.token}"

    @property
    def is_guest(self):
        return self.user_id is None

    @property
    def item_count(self):
        return self.items.aggregate(total=models.Sum("quantity"))["total"] or 0

    def add(self, product, variant=None, quantity=1):
        """Add an item, or increase its quantity if it is already in the cart."""
        item, created = CartItem.objects.get_or_create(
            cart=self, product=product, variant=variant, defaults={"quantity": quantity}
        )
        if not created:
            item.quantity = min(item.quantity + quantity, MAX_QUANTITY_PER_ITEM)
            item.save(update_fields=["quantity", "updated_at"])
        return item

    @transaction.atomic
    def merge_from(self, guest_cart):
        """Move a guest cart's items into this cart after login (POST cart/merge/), then delete the guest cart."""
        if guest_cart.pk == self.pk:
            return
        for item in guest_cart.items.all():
            self.add(item.product, item.variant, item.quantity)
        guest_cart.delete()

    def clear(self):
        self.items.all().delete()


class CartItem(TimeStampedModel):
    cart = models.ForeignKey(Cart, on_delete=models.CASCADE, related_name="items")
    product = models.ForeignKey("catalog.Product", on_delete=models.CASCADE, related_name="+")
    variant = models.ForeignKey(
        "catalog.ProductVariant", on_delete=models.CASCADE, null=True, blank=True, related_name="+"
    )
    quantity = models.PositiveIntegerField(
        default=1, validators=[MinValueValidator(1), MaxValueValidator(MAX_QUANTITY_PER_ITEM)]
    )

    class Meta:
        ordering = ["created_at"]
        constraints = [
            # Same product + variant only once per cart; nulls_distinct=False also covers "no variant".
            models.UniqueConstraint(
                fields=["cart", "product", "variant"], name="unique_cart_line", nulls_distinct=False
            ),
            models.CheckConstraint(condition=models.Q(quantity__gte=1), name="cart_item_quantity_gte_1"),
        ]

    def __str__(self):
        name = f"{self.product.title} — {self.variant.name}" if self.variant_id else self.product.title
        return f"{self.quantity} × {name}"

    def clean(self):
        if self.variant_id and self.variant.product_id != self.product_id:
            raise ValidationError({"variant": "This variant does not belong to the product."})

    @property
    def vendor_id(self):
        """Used to group the cart by vendor (one VendorOrder per vendor at checkout)."""
        return self.product.vendor_id

    @property
    def available_stock(self):
        return self.variant.stock if self.variant_id else self.product.stock
