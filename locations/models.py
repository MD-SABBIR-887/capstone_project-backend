"""Bangladesh administrative areas, used for address dropdowns (no map API).

Seed data: backend/seeders/locations/*.json (see backend/README.md).
"""
from django.db import models


class Division(models.Model):
    name = models.CharField(max_length=50, unique=True)
    bn_name = models.CharField(max_length=50, blank=True)
    slug = models.SlugField(max_length=60, unique=True)

    class Meta:
        ordering = ["name"]

    def __str__(self):
        return self.name


class District(models.Model):
    division = models.ForeignKey(Division, on_delete=models.PROTECT, related_name="districts")
    name = models.CharField(max_length=50, unique=True)
    bn_name = models.CharField(max_length=50, blank=True)
    slug = models.SlugField(max_length=60, unique=True)

    class Meta:
        ordering = ["name"]

    def __str__(self):
        return self.name


class Upazila(models.Model):
    """An upazila, a city's metropolitan thana, or a city corporation."""

    class Kind(models.TextChoices):
        UPAZILA = "upazila", "Upazila"
        METRO_THANA = "metro_thana", "Metro thana"
        CITY_CORPORATION = "city_corporation", "City corporation"

    class DeliveryZone(models.TextChoices):
        INSIDE_DHAKA = "inside_dhaka", "Inside Dhaka"
        SUB_DHAKA = "sub_dhaka", "Sub Dhaka"
        OUTSIDE_DHAKA = "outside_dhaka", "Outside Dhaka"

    district = models.ForeignKey(District, on_delete=models.PROTECT, related_name="upazilas")
    name = models.CharField(max_length=80)
    bn_name = models.CharField(max_length=80, blank=True)
    kind = models.CharField(max_length=20, choices=Kind.choices, default=Kind.UPAZILA)
    delivery_zone = models.CharField(
        max_length=20, choices=DeliveryZone.choices, default=DeliveryZone.OUTSIDE_DHAKA
    )

    class Meta:
        ordering = ["district", "name"]
        constraints = [
            models.UniqueConstraint(fields=["district", "name"], name="unique_upazila_per_district"),
        ]

    def __str__(self):
        return f"{self.name}, {self.district.name}"
