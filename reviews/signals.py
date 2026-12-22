"""Keep the cached ratings on Product and Vendor up to date.

Signals (not save()/delete() overrides) so admin bulk deletes are covered too.
Note: QuerySet.update() sends no signals; call Review.update_product_rating() yourself after one.
"""
from django.db.models.signals import post_delete, post_save
from django.dispatch import receiver

from .models import Review, SellerReview


@receiver([post_save, post_delete], sender=Review)
def refresh_product_rating(sender, instance, **kwargs):
    if kwargs.get("raw"):  # loaddata: skip
        return
    Review.update_product_rating(instance.product)


@receiver([post_save, post_delete], sender=SellerReview)
def refresh_vendor_rating(sender, instance, **kwargs):
    if kwargs.get("raw"):
        return
    SellerReview.update_vendor_rating(instance.vendor)
