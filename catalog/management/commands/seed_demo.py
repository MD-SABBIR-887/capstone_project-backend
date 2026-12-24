"""python manage.py seed_demo — sample categories, plans, stores and products (new and used) for development.

Safe to run again: existing rows (matched by name / slug / email) are left as they are.
Refuses to run when DEBUG is off, unless --force is given.
The demo sellers get unusable passwords, so nobody can log in as them.
"""
from decimal import Decimal

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from accounts.models import User
from catalog.models import Category, Product, ProductVariant
from subscriptions.models import SubscriptionPlan
from vendors.models import Vendor

CATEGORIES = {
    "Clothing": ["T-shirts", "Sarees", "Panjabi"],
    "Home & kitchen": ["Pottery", "Textiles"],
    "Groceries": [],
    "Electronics": [],
    "Books": [],
    "Beauty": [],
}

PLANS = [
    ("Monthly", "month", "199.00", 0),
    ("Yearly", "year", "1990.00", 1),
]
BENEFITS = ["Member prices on every order", "Members-only products", "Cancel any time"]

STORES = {
    "Rahim Fashion": "Everyday cotton wear, cut and sewn in Dhaka.",
    "Tangail Looms": "Hand-woven Jamdani and cotton sarees from a family workshop in Tangail.",
    "Bogura Pottery": "Clay and terracotta made by hand in Bogura.",
    "Shosti Organic": "Cold-pressed oils, rice and spices straight from farmers.",
    "Gadget Point": "Phone accessories and audio with a 6-month warranty.",
    "Jessore Stitch": "Nakshi kantha embroidery by women artisans in Jessore.",
    "Boighor": "Bangla and English books, new and classic.",
}

# title, store, category, price, member price, stock, visibility, sku, variants [(name, stock, price_override)]
PRODUCTS = [
    ("Cotton T-shirt (Blue)", "Rahim Fashion", "T-shirts", "450", "400", 0, "public", "RF-TS-01",
     [("S", 8, None), ("M", 10, None), ("L", 6, None), ("XL", 0, None)]),
    ("Linen Shirt", "Rahim Fashion", "Clothing", "1200", "1080", 0, "public", "RF-LS-01",
     [("M", 3, None), ("L", 2, "1300")]),
    ("Cotton Panjabi", "Rahim Fashion", "Panjabi", "1450", "1305", 14, "public", "RF-PJ-01", []),
    ("Silk Scarf", "Rahim Fashion", "Clothing", "900", "810", 5, "members_only", "RF-SC-01", []),
    ("Tangail Jamdani Saree", "Tangail Looms", "Sarees", "6500", "5850", 4, "public", "TL-JS-01", []),
    ("Muslin Shawl", "Tangail Looms", "Textiles", "4000", "3600", 3, "members_only", "TL-MS-01", []),
    ("Clay Water Jug", "Bogura Pottery", "Pottery", "650", "585", 20, "public", "BP-WJ-01", []),
    ("Terracotta Planter", "Bogura Pottery", "Pottery", "540", None, 12, "public", "BP-TP-01", []),
    ("Mustard Oil, 1 litre", "Shosti Organic", "Groceries", "320", "290", 60, "public", "SO-MO-01", []),
    ("Kalijira Rice, 1 kg", "Shosti Organic", "Groceries", "210", None, 80, "public", "SO-KR-01", []),
    ("Wireless Earbuds", "Gadget Point", "Electronics", "2450", "2200", 25, "public", "GP-WE-01", []),
    ("Phone Cable, 1 m", "Gadget Point", "Electronics", "250", None, 3, "public", "GP-PC-01", []),
    ("Nakshi Kantha Cushion Cover", "Jessore Stitch", "Textiles", "780", "700", 9, "public", "JS-CC-01", []),
    ("Bangla Poetry Collection", "Boighor", "Books", "380", "340", 30, "public", "BG-PC-01", []),
]

# Second-hand items (FR-56): title, store, category, price, stock, sku, condition, condition_note
USED = [
    ("Pre-owned Wireless Earbuds", "Gadget Point", "Electronics", "1400", 1, "GP-UE-01", "good",
     "Used for 6 months. Small scratch on the case; battery lasts about 4 hours."),
    ("Humayun Ahmed Novel Set (used)", "Boighor", "Books", "650", 1, "BG-UN-01", "like_new",
     "Read once. No marks or torn pages."),
    ("Second-hand Brass Lamp", "Bogura Pottery", "Home & kitchen", "900", 1, "BP-UL-01", "fair",
     "Works well; the brass has darkened with age."),
]

DESCRIPTIONS = {
    "Cotton T-shirt (Blue)": "Soft 100% cotton, regular fit. Machine wash cold.",
    "Tangail Jamdani Saree": "Hand-woven on a pit loom over three weeks. Comes with a blouse piece.",
    "Mustard Oil, 1 litre": "Cold-pressed from mustard seed grown in Sirajganj. No additives.",
    "Nakshi Kantha Cushion Cover": "16 × 16 inch cover, hand-stitched on layered cotton.",
}


class Command(BaseCommand):
    help = "Add sample categories, membership plans, stores and products (development only)."

    def add_arguments(self, parser):
        parser.add_argument("--force", action="store_true", help="Run even when DEBUG is off.")

    @transaction.atomic
    def handle(self, *args, **options):
        if not settings.DEBUG and not options["force"]:
            raise CommandError("DEBUG is off. This adds demo data; use --force if you really want it here.")

        cats = {}
        for parent_name, children in CATEGORIES.items():
            parent, _ = Category.objects.get_or_create(name=parent_name, parent=None)
            cats[parent_name] = parent
            for child_name in children:
                cats[child_name], _ = Category.objects.get_or_create(name=child_name, parent=parent)

        plans = 0
        for name, interval, price, position in PLANS:
            _, created = SubscriptionPlan.objects.get_or_create(
                name=name,
                defaults=dict(interval=interval, price=Decimal(price), member_discount_percent=Decimal("10.00"),
                              benefits=BENEFITS, position=position),
            )
            plans += created

        vendors = {}
        for store_name, description in STORES.items():
            slug = store_name.lower().replace(" ", "-")
            user, created = User.objects.get_or_create(
                email=f"{slug}@demo.multishop.local", defaults={"first_name": store_name.split()[0], "email_verified": True},
            )
            if created:
                user.set_unusable_password()
                user.save(update_fields=["password"])
            vendor, _ = Vendor.objects.get_or_create(
                user=user, defaults={"store_name": store_name, "description": description, "status": Vendor.Status.APPROVED},
            )
            vendors[store_name] = vendor

        made = 0
        for title, store, cat, price, member, stock, visibility, sku, variants in PRODUCTS:
            vendor = vendors[store]
            product, created = Product.objects.get_or_create(
                vendor=vendor, sku=sku,
                defaults=dict(
                    title=title, category=cats[cat], price=Decimal(price),
                    member_price=Decimal(member) if member else None, stock=stock, visibility=visibility,
                    status=Product.Status.PUBLISHED, description=DESCRIPTIONS.get(title, ""),
                ),
            )
            made += created
            for position, (name, v_stock, override) in enumerate(variants):
                ProductVariant.objects.get_or_create(
                    product=product, name=name,
                    defaults=dict(stock=v_stock, position=position,
                                  price_override=Decimal(override) if override else None),
                )

        for title, store, cat, price, stock, sku, condition, note in USED:
            _, created = Product.objects.get_or_create(
                vendor=vendors[store], sku=sku,
                defaults=dict(title=title, category=cats[cat], price=Decimal(price), stock=stock, condition=condition,
                              condition_note=note, status=Product.Status.PUBLISHED),
            )
            made += created

        self.stdout.write(self.style.SUCCESS(
            f"Demo data ready: {Category.objects.count()} categories, {plans} new plans, "
            f"{len(vendors)} stores, {made} new products ({Product.objects.count()} in total)."
        ))
