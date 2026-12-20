# Backend Models — App by App

> **Status: planned, not built yet.** `backend/` holds only the `core` project package (settings, urls, wsgi/asgi).
> No app or `models.py` exists so far. This file describes the models from [../plan.md](../plan.md) (section 6
> "Data model", plus sections 3 and 5). Update it as each app is built.

Conventions for every model:
- Money is a `DecimalField(max_digits=10, decimal_places=2)`. Never use `FloatField`.
- Every model inherits `core.TimeStampedModel`, so it has `created_at` and `updated_at`.
- Status fields use `models.TextChoices`.
- Add DB indexes on `slug`, `status`, `vendor`, `category` and `price` (plan.md section 4).

## Contents

| App | Models |
|---|---|
| [core](#core) | `TimeStampedModel` (abstract) |
| [locations](#locations) | `Division`, `District`, `Upazila` |
| [accounts](#accounts) | `User`, `Address` |
| [vendors](#vendors) | `Vendor` |
| [catalog](#catalog) | `Category`, `Product`, `ProductVariant`, `ProductImage` |
| [subscriptions](#subscriptions) | `SubscriptionPlan`, `CustomerSubscription` |
| [cart](#cart) | `Cart`, `CartItem` |
| [orders](#orders) | `Order`, `VendorOrder`, `OrderItem` |
| [payments](#payments) | `Payment`, `Payout`, `WebhookEvent` |
| [reviews](#reviews) | `Review`, `SellerReview`, `Wishlist` |
| [notifications](#apps-without-models) | none |
| [dashboard](#apps-without-models) | none |
| [ai](#apps-without-models) | none |

## Relationship overview

```
User ─1:1─ Vendor ─1:N─ Product ─1:N─ ProductVariant
 │                         │   └─1:N─ ProductImage
 │                         └── N:1 ── Category (tree: parent → Category)
 ├─1:N─ Address ── N:1 ── Upazila ── N:1 ── District ── N:1 ── Division
 ├─1:1─ CustomerSubscription ── N:1 ── SubscriptionPlan
 ├─1:1─ Cart ─1:N─ CartItem ── Product / ProductVariant
 ├─1:N─ Order ─1:N─ VendorOrder ─1:N─ OrderItem
 │        │            ├─1:1─ SellerReview
 │        │            └─1:N─ Payout
 │        └─1:N─ Payment
 ├─1:N─ Review ── Product, OrderItem
 └─1:N─ Wishlist ── Product
WebhookEvent (no relations)
```

---

## core

Shared code: base models, permissions and pagination.

### `TimeStampedModel` (abstract)

| Field | Type | Notes |
|---|---|---|
| `created_at` | `DateTimeField(auto_now_add=True)` | |
| `updated_at` | `DateTimeField(auto_now=True)` | |

`Meta: abstract = True`. Every other model inherits it.

---

## locations

Bangladesh's administrative areas, used for address dropdowns and suggestions. No map API is used (plan.md 3.14).
Read-only for users and edited in the Django admin. These three models do **not** need `TimeStampedModel`.

**Seed data** (Django fixtures) is in [seeders/locations/](seeders/locations/):

| File | Rows |
|---|---|
| [divisions.json](seeders/locations/divisions.json) | 8 divisions |
| [districts.json](seeders/locations/districts.json) | 64 districts |
| [upazilas.json](seeders/locations/upazilas.json) | 563 areas: 495 upazilas, 66 metro thanas (51 Dhaka, 15 Chattogram), 2 city corporations (Rajshahi, Khulna) |

Load them in this order after `migrate`:

```bash
python manage.py loaddata seeders/locations/divisions.json seeders/locations/districts.json seeders/locations/upazilas.json
```

The fixtures use fixed primary keys, so loading them again updates the rows instead of duplicating them.

### `Division`

| Field | Type | Notes |
|---|---|---|
| `name` | `CharField(unique=True)` | e.g. "Dhaka" |
| `bn_name` | `CharField` | e.g. "ঢাকা" |
| `slug` | `SlugField(unique=True)` | |

### `District`

| Field | Type | Notes |
|---|---|---|
| `division` | `ForeignKey(Division, PROTECT, related_name="districts")` | |
| `name` | `CharField(unique=True)` | District names are unique in Bangladesh |
| `bn_name` | `CharField` | |
| `slug` | `SlugField(unique=True)` | |

### `Upazila` (upazila, metro thana or city corporation)

| Field | Type | Notes |
|---|---|---|
| `district` | `ForeignKey(District, PROTECT, related_name="upazilas")` | |
| `name` | `CharField` | Not unique across districts (e.g. "Kaliganj" is in 4 districts) |
| `bn_name` | `CharField(blank=True)` | Empty in the seed; fill in later |
| `kind` | choices `upazila` / `metro_thana` / `city_corporation` | City areas are listed first in dropdowns |
| `delivery_zone` | choices `inside_dhaka` / `sub_dhaka` / `outside_dhaka` | Used for zone shipping rates (plan.md 3.14) |

`Meta.unique_together = ("district", "name")`, `ordering = ["district", "name"]`.

Seeded delivery zones: Dhaka city metro thanas are `inside_dhaka`. The rest of Dhaka district, Gazipur and Narayanganj
are `sub_dhaka`. Everything else is `outside_dhaka`. Admins can change any area in the Django admin.

---

## accounts

Custom user, profile and saved addresses. Set `AUTH_USER_MODEL = "accounts.User"` **before the first migration**.

### `User` (extends `AbstractUser`)

| Field | Type | Notes |
|---|---|---|
| `email` | `EmailField(unique=True)` | Login field (`USERNAME_FIELD = "email"`) |
| `password` | (from Django) | |
| `first_name`, `last_name` | `CharField` | |
| `phone` | `CharField(blank=True)` | |
| `avatar` | `ImageField(blank=True)` | FR-3 |
| `is_staff` | (from Django) | Platform admin |
| `stripe_customer_id` | `CharField(blank=True)` | Set when the user first subscribes or pays |

One user can be a customer **and** own a store (through `Vendor`).

### `Address`

| Field | Type | Notes |
|---|---|---|
| `user` | `ForeignKey(User, CASCADE, related_name="addresses")` | |
| `full_name` | `CharField` | Receiver's name |
| `phone` | `CharField` | Receiver's phone, for the courier |
| `division` | `ForeignKey(locations.Division, PROTECT)` | Picked from a dropdown |
| `district` | `ForeignKey(locations.District, PROTECT)` | Filtered by the chosen division |
| `upazila` | `ForeignKey(locations.Upazila, PROTECT)` | Upazila or thana, filtered by the chosen district |
| `area` | `CharField(blank=True)` | Union, village or neighbourhood (free text) |
| `line1` | `CharField` | House, road, landmark (free text). No map pin |
| `postcode` | `CharField(blank=True)` | |
| `is_default` | `BooleanField(default=False)` | Only one default per user |

`clean()` checks that `upazila.district == district` and `district.division == division`. The country is always
Bangladesh, so there is no `country` field. `Order.shipping_address` saves the names (not the IDs) as a snapshot.

---

## vendors

A user's store, its approval status and its Stripe Connect account.

### `Vendor`

| Field | Type | Notes |
|---|---|---|
| `user` | `OneToOneField(User, CASCADE, related_name="vendor")` | |
| `store_name` | `CharField` | Only required field besides the user (FR-5) |
| `slug` | `SlugField(unique=True)` | Used in `stores/{slug}` |
| `logo`, `banner` | `ImageField(blank=True)` | |
| `description` | `TextField(blank=True)` | |
| `status` | choices `pending` / `approved` / `rejected` / `suspended` | Default `approved` (auto-approval, FR-6) |
| `stripe_account_id` | `CharField(blank=True)` | Stripe Express account |
| `payouts_enabled` | `BooleanField(default=False)` | Payouts are held until this is `True` |
| `commission_rate` | `DecimalField` NULL | Overrides the platform default when set (FR-34) |
| `rating_avg` | `DecimalField` | Cached average of its product ratings (FR-39) |

A `suspended` vendor's products are hidden from everyone (FR-9).

---

## catalog

Categories, products, variants and images, plus the visibility rule.

### `Category`

| Field | Type | Notes |
|---|---|---|
| `name` | `CharField` | |
| `slug` | `SlugField(unique=True)` | |
| `parent` | `ForeignKey("self", NULL, related_name="children")` | Tree; admins only (FR-13) |

### `Product`

| Field | Type | Notes |
|---|---|---|
| `vendor` | `ForeignKey(Vendor, CASCADE, related_name="products")` | |
| `category` | `ForeignKey(Category, PROTECT)` | |
| `title` | `CharField` | |
| `slug` | `SlugField(unique=True)` | |
| `description` | `TextField(blank=True)` | |
| `price` | `DecimalField` | |
| `member_price` | `DecimalField` NULL | Optional price for members |
| `visibility` | choices `public` / `members_only` | |
| `status` | choices `draft` / `published` / `archived` | |
| `stock` | `PositiveIntegerField` | |
| `sku` | `CharField(blank=True)` | |
| `rating_avg` | `DecimalField` | Cached from `Review` |
| `created_at` | (from `TimeStampedModel`) | |

**Manager:** every product query goes through `Product.objects.visible_to(user)`:

```python
def visible_to(self, user):
    qs = self.filter(status="published", vendor__status="approved")
    if not is_active_member(user):
        qs = qs.filter(visibility="public")
    return qs
```

Members-only products return **404** to non-members everywhere (FR-21).

### `ProductVariant`

| Field | Type | Notes |
|---|---|---|
| `product` | `ForeignKey(Product, CASCADE, related_name="variants")` | |
| `name` | `CharField` | e.g. "Red / M" |
| `sku` | `CharField(blank=True)` | |
| `price_override` | `DecimalField` NULL | Uses `product.price` when empty |
| `member_price_override` | `DecimalField` NULL | |
| `stock` | `PositiveIntegerField` | |

### `ProductImage`

| Field | Type | Notes |
|---|---|---|
| `product` | `ForeignKey(Product, CASCADE, related_name="images")` | |
| `image` | `ImageField` | |
| `position` | `PositiveSmallIntegerField` | Sort order; `Meta.ordering = ["position"]` |

---

## subscriptions

Membership plans and each customer's Stripe subscription.

### `SubscriptionPlan`

| Field | Type | Notes |
|---|---|---|
| `name` | `CharField` | e.g. "Monthly", "Yearly" |
| `stripe_price_id` | `CharField` | |
| `interval` | choices `month` / `year` | |
| `price` | `DecimalField` | |
| `member_discount_percent` | `DecimalField` | Used when a product has no `member_price` |
| `is_active` | `BooleanField(default=True)` | |

### `CustomerSubscription`

| Field | Type | Notes |
|---|---|---|
| `user` | `OneToOneField(User, CASCADE, related_name="subscription")` | |
| `plan` | `ForeignKey(SubscriptionPlan, PROTECT)` | |
| `stripe_subscription_id` | `CharField(unique=True)` | |
| `status` | choices `trialing` / `active` / `past_due` / `canceled` / `incomplete` | Updated by Stripe webhooks |
| `current_period_end` | `DateTimeField` | |
| `cancel_at_period_end` | `BooleanField(default=False)` | |

`is_active_member(user)` is true when `status` is `active` or `trialing` **and** `current_period_end > now`.

---

## cart

### `Cart`

| Field | Type | Notes |
|---|---|---|
| `user` | `OneToOneField(User, CASCADE)` NULL | Logged-in buyer |
| `session_key` | `CharField` NULL | Guest buyer |

One cart can hold items from several vendors (FR-22).

### `CartItem`

| Field | Type | Notes |
|---|---|---|
| `cart` | `ForeignKey(Cart, CASCADE, related_name="items")` | |
| `product` | `ForeignKey(Product, CASCADE)` | |
| `variant` | `ForeignKey(ProductVariant, CASCADE)` NULL | |
| `quantity` | `PositiveIntegerField` | |

No price is stored here. Prices are recalculated on the server at checkout (FR-23).

---

## orders

One customer `Order`, split into one `VendorOrder` per vendor.

### `Order`

| Field | Type | Notes |
|---|---|---|
| `customer` | `ForeignKey(User, PROTECT)` | |
| `number` | `CharField(unique=True)` | Public order number; also the Stripe `transfer_group` |
| `shipping_address` | `JSONField` | Snapshot of the address at checkout |
| `subtotal`, `discount_total`, `shipping_total`, `grand_total` | `DecimalField` | |
| `status` | choices | Overall order status |
| `is_member_order` | `BooleanField` | Member prices were applied |
| `created_at` | (from `TimeStampedModel`) | |

### `VendorOrder`

| Field | Type | Notes |
|---|---|---|
| `order` | `ForeignKey(Order, CASCADE, related_name="vendor_orders")` | |
| `vendor` | `ForeignKey(Vendor, PROTECT, related_name="orders")` | |
| `status` | choices `pending_payment` → `paid` → `processing` → `shipped` → `delivered` → `completed`, plus `cancelled`, `refunded` | FR-28 |
| `subtotal`, `shipping` | `DecimalField` | |
| `commission` | `DecimalField` | Platform fee |
| `vendor_earning` | `DecimalField` | `subtotal + shipping − commission` |
| `tracking_number` | `CharField(blank=True)` | |
| `completed_at` | `DateTimeField` NULL | Payout is sent after this |

### `OrderItem`

| Field | Type | Notes |
|---|---|---|
| `vendor_order` | `ForeignKey(VendorOrder, CASCADE, related_name="items")` | |
| `product` | `ForeignKey(Product, SET_NULL)` NULL | Kept if the product is deleted |
| `variant` | `ForeignKey(ProductVariant, SET_NULL)` NULL | |
| `title_snapshot` | `CharField` | Title at purchase time (FR-30) |
| `unit_price` | `DecimalField` | Price actually charged |
| `member_discount` | `DecimalField` | |
| `quantity` | `PositiveIntegerField` | |
| `line_total` | `DecimalField` | |

---

## payments

Stripe charges, vendor payouts and webhook de-duplication.

### `Payment`

| Field | Type | Notes |
|---|---|---|
| `order` | `ForeignKey(Order, PROTECT, related_name="payments")` | |
| `stripe_payment_intent_id` | `CharField(unique=True)` | |
| `amount` | `DecimalField` | |
| `status` | choices | Mirrors the PaymentIntent status |
| `refunded_amount` | `DecimalField(default=0)` | Supports partial refunds (FR-36) |

### `Payout`

| Field | Type | Notes |
|---|---|---|
| `vendor_order` | `ForeignKey(VendorOrder, PROTECT, related_name="payouts")` | |
| `vendor` | `ForeignKey(Vendor, PROTECT)` | |
| `amount` | `DecimalField` | |
| `stripe_transfer_id` | `CharField(blank=True)` | |
| `status` | choices `pending` / `paid` / `reversed` | Created by a Celery job |

### `WebhookEvent`

| Field | Type | Notes |
|---|---|---|
| `stripe_event_id` | `CharField(unique=True)` | Makes webhook handling idempotent (FR-37) |
| `type` | `CharField` | e.g. `payment_intent.succeeded` |
| `processed_at` | `DateTimeField` | |

---

## reviews

Product reviews, seller reviews and the wishlist.

### `Review` (product review)

| Field | Type | Notes |
|---|---|---|
| `product` | `ForeignKey(Product, CASCADE, related_name="reviews")` | |
| `customer` | `ForeignKey(User, CASCADE)` | |
| `order_item` | `ForeignKey(OrderItem, PROTECT)` | Proves a delivered purchase (FR-38) |
| `rating` | `PositiveSmallIntegerField` | 1–5 (validators) |
| `text` | `TextField(blank=True)` | |
| `is_hidden` | `BooleanField(default=False)` | Admin moderation |

### `SellerReview`

| Field | Type | Notes |
|---|---|---|
| `vendor_order` | `OneToOneField(VendorOrder, CASCADE)` | One review per vendor order (FR-55) |
| `vendor` | `ForeignKey(Vendor, CASCADE, related_name="seller_reviews")` | |
| `customer` | `ForeignKey(User, CASCADE)` | |
| `rating` | `PositiveSmallIntegerField` | 1–5 |
| `text` | `TextField(blank=True)` | |
| `is_hidden` | `BooleanField(default=False)` | |

Shown on the store page and read by the chatbot's `get_seller_reviews` tool.

### `Wishlist`

| Field | Type | Notes |
|---|---|---|
| `user` | `ForeignKey(User, CASCADE, related_name="wishlist")` | |
| `product` | `ForeignKey(Product, CASCADE)` | |

`Meta.unique_together = ("user", "product")`.

---

## Apps without models

| App | Why it has no models |
|---|---|
| `notifications` | Email templates and Celery tasks only |
| `dashboard` | Report endpoints that read other apps' tables |
| `ai` | Chatbot history is kept in the browser in v1 (FR-54) |

---

## Gaps between plan.md and these models

These features in plan.md need fields that section 6 does not list yet. Decide before writing the migrations:

1. **Guest checkout** (3.13): `Order.customer` must be nullable, and `Order` needs an `email` field.
2. ~~**Address form** (3.14): `Address` needs `full_name` and `phone`.~~ Done: added together with the `locations` fields.
3. **Cash on delivery** (3.13): `Order` or `Payment` needs a `payment_method` field (`card` / `cod`).
4. **Shipping fee per vendor** (FR-24): `Vendor` needs a `shipping_fee` field (later, zone rates).
5. **Default commission and member discount** (FR-18, FR-34): need a site-settings model or settings values.
6. **"Report listing" button** (FR-6): needs a `ProductReport` model (product, reporter, reason, status).
7. **New-seller listing limit** (FR-6): can be computed from completed `VendorOrder`s, so no field is needed.
8. **Cancel / return requests** (FR-32): need a `ReturnRequest` model (vendor_order, items, reason, status).
9. **Order status timeline** (3.13): needs a `VendorOrderStatusLog` model (vendor_order, status, created_at).
10. **Plan benefits list**: `SubscriptionPlan` needs a `benefits` `JSONField`.
11. **Guest cart with JWT**: `Cart` needs a `token` (UUID) for the `X-Cart-Token` header, instead of `session_key`.

The endpoints that use these are listed in [api.md](api.md).
