# Backend Models — App by App

> **Status:** all models are **built**, with migrations (not applied yet): `core` (`TimeStampedModel`),
> `locations`, `accounts`, `vendors`, `catalog`, `subscriptions`, `cart`, `orders`, `payments` and `reviews`.
> `notifications`, `dashboard` and `ai` are built and have no models (see [Apps without models](#apps-without-models)). The design comes from
> [../plan.md](../plan.md). Keep this file in sync when models change.
>
> Note: `core` is the Django project package (settings, urls), and it also holds the shared `core/models.py`.

**Run the backend** (from this `backend/` folder, with the virtual environment active):

```powershell
myvenv\Scripts\activate
python manage.py migrate          # needs the DB_* settings in .env to match a real PostgreSQL user and database
python manage.py runserver        # http://127.0.0.1:8000/api/v1/
python manage.py seed_demo        # optional, development only: sample categories, 2 plans, 7 stores, 17 products (3 used)
```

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
| [catalog](#catalog) | `Category`, `Product`, `ProductVariant`, `ProductImage`, `ProductReport` |
| [subscriptions](#subscriptions) | `SubscriptionPlan`, `CustomerSubscription` |
| [cart](#cart) | `Cart`, `CartItem` |
| [orders](#orders) | `Order`, `VendorOrder`, `OrderItem`, `VendorOrderStatusLog`, `ReturnRequest`, `ReturnRequestItem` |
| [payments](#payments) | `Payment`, `Refund`, `Payout`, `WebhookEvent` |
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
| `slug` | `SlugField(unique=True)` | Made from `store_name` on save (`-2`, `-3` … if taken). Used in `stores/{slug}` |
| `logo`, `banner` | `ImageField(blank=True)` | |
| `description` | `TextField(blank=True)` | |
| `status` | choices `pending` / `approved` / `rejected` / `suspended` | Default `approved` when `VENDOR_AUTO_APPROVE=True`, else `pending` (FR-6) |
| `status_reason` | `CharField(blank=True)` | Why it was rejected or suspended |
| `approved_at` | `DateTimeField` NULL | Set the first time the store is approved |
| `stripe_account_id` | `CharField(blank=True)` | Stripe Express account |
| `payouts_enabled` | `BooleanField(default=False)` | Payouts are held until this is `True` |
| `commission_rate` | `DecimalField(5,2)` NULL | **Admin only.** Percent, 0–100; `0` = no commission. Empty = the platform rate in `MarketplaceSettings` (FR-34) |
| `shipping_fee_inside_dhaka` | `DecimalField` default `60.00` | Fee per delivery zone (FR-24, plan.md 3.14) |
| `shipping_fee_sub_dhaka` | `DecimalField` default `100.00` | |
| `shipping_fee_outside_dhaka` | `DecimalField` default `120.00` | |
| `rating_avg` | `DecimalField(3,2)` | Cached from seller reviews (FR-39, FR-55) |
| `review_count` | `PositiveIntegerField` | Cached |

Helpers: `is_approved`, `can_receive_payouts`, `effective_commission_rate` (own rate, else the platform rate),
`has_own_commission`, `shipping_fee_for(zone)`, and `approve()`, `reject(reason)`, `suspend(reason)` (also admin
actions, together with "Set 0% commission" and "Use the platform commission rate").
A `suspended` vendor's products are hidden from everyone (FR-9).

### `MarketplaceSettings`

One row (`pk=1`, `MarketplaceSettings.load()`), edited by the admin only: Django admin → *Marketplace settings*,
or `GET/PATCH admin/settings/`. It cannot be deleted.

| Field | Type | Notes |
|---|---|---|
| `default_commission_rate` | `DecimalField(5,2)` 0–100, default `0.00` | The platform rate for stores without their own rate. `0` = no commission |

There is **no commission setting in `.env` or the code** (the old `PLATFORM_DEFAULT_COMMISSION=10` was removed).
`VendorOrder.commission_rate` freezes the rate at checkout, so a change applies to new orders only.

---

## catalog

Categories, products, variants and images, plus the visibility rule.

### `Category`

| Field | Type | Notes |
|---|---|---|
| `name` | `CharField` | Unique among siblings (also among top-level categories) |
| `slug` | `SlugField(unique=True)` | Made from `name` on save |
| `parent` | `ForeignKey("self", PROTECT, NULL, related_name="children")` | Tree; admins only (FR-13). `clean()` blocks loops |
| `is_active` | `BooleanField(default=True)` | Products in an inactive category are hidden |
| `position` | `PositiveSmallIntegerField` | Sort order among siblings |

`descendant_ids()` returns the category and everything below it, for `?category=` filtering.

### `Product`

| Field | Type | Notes |
|---|---|---|
| `vendor` | `ForeignKey(Vendor, CASCADE, related_name="products")` | |
| `category` | `ForeignKey(Category, PROTECT)` | |
| `title` | `CharField` | |
| `slug` | `SlugField(unique=True)` | Made from `title` on save (`-2`, `-3` … if taken) |
| `description` | `TextField(blank=True)` | |
| `price` | `DecimalField` ≥ 0 | |
| `member_price` | `DecimalField` NULL | Optional; DB check: `member_price <= price` |
| `stock` | `PositiveIntegerField` | Used when the product has no variants |
| `sku` | `CharField(blank=True)` | Unique per vendor when set |
| `condition` | choices `new` / `like_new` / `good` / `fair` | Default `new`. The three used grades show as "Used – like new / good / fair" (FR-56). `is_used` helper |
| `condition_note` | `CharField(255, blank=True)` | Used items: wear, marks, missing parts. Emptied on save when `condition = new` |
| `visibility` | choices `public` / `members_only` | |
| `status` | choices `draft` / `published` / `archived` | Default `draft` |
| `published_at` | `DateTimeField` NULL | Set the first time it is published |
| `rating_avg`, `review_count` | cached | Updated from `Review` |
| `sold_count` | `PositiveIntegerField` | For "popularity" sorting |

Indexes: `(status, visibility)`, `(vendor, status)`, `(category, status)`, `price`, `-created_at`, `-sold_count`.
`clean()`: member price not above price, store must be approved to publish, category must be active.
Helpers: `has_variants`, `total_stock`, `in_stock`, `unit_price(is_member, discount_percent)`.

**Manager:** every buyer-facing product query goes through `Product.objects.visible_to(user)`:

```python
def visible_to(self, user):
    qs = self.filter(status="published", vendor__status="approved", category__is_active=True)
    if not is_active_member(user):
        qs = qs.filter(visibility="public")
    return qs
```

Members-only products return **404** to non-members everywhere (FR-21). `is_active_member` lives in
[core/membership.py](core/membership.py) and uses `CustomerSubscription.grants_benefits` (see [subscriptions](#subscriptions)).
`Product.objects.for_vendor(vendor)` returns all of a vendor's own products, in any status.

**Price rule** (`catalog.models.member_unit_price`): a member pays the member price if one is set. Otherwise they
pay `price × (100 − plan discount %) / 100`, rounded to 2 decimals. Non-members pay `price`.

### `ProductVariant`

| Field | Type | Notes |
|---|---|---|
| `product` | `ForeignKey(Product, CASCADE, related_name="variants")` | |
| `name` | `CharField` | e.g. "Red / M"; unique per product |
| `sku` | `CharField(blank=True)` | |
| `price_override` | `DecimalField` NULL | Uses `product.price` when empty |
| `member_price_override` | `DecimalField` NULL | Empty = product member price, but only if `price_override` is also empty |
| `stock` | `PositiveIntegerField` | |
| `is_active` | `BooleanField(default=True)` | |
| `position` | `PositiveSmallIntegerField` | Sort order |

Helpers: `price`, `member_price`, `unit_price(is_member, discount_percent)`.

### `ProductImage`

| Field | Type | Notes |
|---|---|---|
| `product` | `ForeignKey(Product, CASCADE, related_name="images")` | |
| `image` | `ImageField(upload_to="products/%Y/%m/")` | |
| `alt_text` | `CharField(blank=True)` | |
| `position` | `PositiveSmallIntegerField` | `0` = main image; `Meta.ordering = ["position", "id"]` |

### `ProductReport` ("Report listing", FR-6)

| Field | Type | Notes |
|---|---|---|
| `product` | `ForeignKey(Product, CASCADE, related_name="reports")` | |
| `reporter` | `ForeignKey(User, SET_NULL, NULL)` | One report per user per product |
| `reason` | choices `counterfeit` / `wrong_category` / `offensive` / `scam` / `other` | |
| `details` | `TextField(blank=True)` | |
| `status` | choices `open` / `actioned` / `dismissed` | Default `open` |
| `admin_note` | `TextField(blank=True)` | |

The new-seller listing limit (FR-6) is not a field. It will be checked in the product API once orders exist.

---

## subscriptions

Membership plans and each customer's Stripe subscription.

### `SubscriptionPlan`

| Field | Type | Notes |
|---|---|---|
| `name` | `CharField` | e.g. "Monthly", "Yearly" |
| `slug` | `SlugField(unique=True)` | Made from `name` on save |
| `description` | `TextField(blank=True)` | |
| `benefits` | `JSONField(default=list)` | e.g. `["Member prices", "Members-only products"]` |
| `interval` | choices `month` / `year` | |
| `price` | `DecimalField` ≥ 0 | |
| `currency` | `CharField(3)` default `bdt` | Lower case, Stripe style |
| `member_discount_percent` | `DecimalField(5,2)` 0–100 | Used when a product has no `member_price` |
| `trial_days` | `PositiveSmallIntegerField` | `0` = no free trial (open decision 4) |
| `stripe_product_id` | `CharField(blank=True)` | |
| `stripe_price_id` | `CharField(unique=True)` NULL | Filled after the price is created in Stripe |
| `is_active` | `BooleanField(default=True)` | Inactive plans cannot be bought; current members keep them |
| `position` | `PositiveSmallIntegerField` | Sort order on the plans page |

### `CustomerSubscription`

One row per user. Re-subscribing updates the same row. Stripe is the source of truth, and webhooks keep it in sync.

| Field | Type | Notes |
|---|---|---|
| `user` | `OneToOneField(User, CASCADE, related_name="subscription")` | |
| `plan` | `ForeignKey(SubscriptionPlan, PROTECT)` | |
| `stripe_subscription_id` | `CharField(unique=True)` NULL | |
| `status` | choices (Stripe's values) `incomplete` / `incomplete_expired` / `trialing` / `active` / `past_due` / `unpaid` / `canceled` / `paused` | Default `incomplete` |
| `current_period_start`, `current_period_end` | `DateTimeField` NULL | |
| `trial_end` | `DateTimeField` NULL | |
| `cancel_at_period_end` | `BooleanField(default=False)` | User cancelled; access lasts until the period ends (FR-19) |
| `canceled_at` | `DateTimeField` NULL | Set when the status becomes `canceled` |
| `past_due_since` | `DateTimeField` NULL | Set when the status becomes `past_due`; cleared otherwise |

**Who is a member** (`grants_benefits`, FR-18/FR-19):
- `active` or `trialing` → yes, until `current_period_end`;
- `past_due` (failed renewal) → yes, for `MEMBERSHIP_GRACE_DAYS` (default 3) after `past_due_since`;
- any other status → no.

[core/membership.py](core/membership.py) wraps this as `is_active_member(user)`, `get_active_subscription(user)` and
`member_discount_percent(user)`. Catalog, cart and checkout use these.

---

## cart

### `Cart`

| Field | Type | Notes |
|---|---|---|
| `user` | `OneToOneField(User, CASCADE, related_name="cart")` NULL | Logged-in buyer; empty for guests |
| `token` | `UUIDField(unique=True)` | Auto-generated. Guests send it as `X-Cart-Token` (replaces `session_key`, which does not suit a JWT API) |
| `created_at`, `updated_at` | (from `TimeStampedModel`) | `updated_at` can be used to clean up old guest carts |

One cart can hold items from several vendors (FR-22).
Helpers: `is_guest`, `item_count`, `add(product, variant, quantity)` (adds, or increases the quantity),
`merge_from(guest_cart)` (after login, then deletes the guest cart), `clear()`.

### `CartItem`

| Field | Type | Notes |
|---|---|---|
| `cart` | `ForeignKey(Cart, CASCADE, related_name="items")` | |
| `product` | `ForeignKey(Product, CASCADE)` | |
| `variant` | `ForeignKey(ProductVariant, CASCADE)` NULL | `clean()`: must belong to `product` |
| `quantity` | `PositiveIntegerField` 1–99 | DB check `quantity >= 1` |

Constraint: each product + variant only once per cart (`nulls_distinct=False`, so "no variant" counts too).
Helpers: `vendor_id` (for grouping by vendor), `available_stock`.

No price is stored here. Prices are recalculated on the server every time (FR-23), using `unit_price()` from
catalog and `member_discount_percent(user)` from [core/membership.py](core/membership.py).

---

## orders

One customer `Order`, split into one `VendorOrder` per vendor. Totals, titles, prices and the address are
frozen at checkout (FR-30).

### `Order`

| Field | Type | Notes |
|---|---|---|
| `number` | `CharField(unique=True)` | Auto, e.g. `MV-2026-7K3Q9Z` (random, easy to read). Also the Stripe `transfer_group` |
| `customer` | `ForeignKey(User, SET_NULL)` NULL | Empty for guest checkout (plan.md 3.13) |
| `email` | `EmailField` | Order emails go here; used with `number` for guest tracking |
| `phone` | `CharField(11)` | |
| `shipping_address` | `JSONField` | Names, not IDs, from `Address.as_snapshot()` |
| `delivery_zone` | `CharField` | `inside_dhaka` / `sub_dhaka` / `outside_dhaka` |
| `subtotal` | `DecimalField` | Sum of line totals, after member prices |
| `discount_total` | `DecimalField` | Member savings (for display) |
| `shipping_total`, `grand_total` | `DecimalField` | DB check: `grand_total = subtotal + shipping_total` |
| `currency` | `CharField(3)` default `bdt` | |
| `is_member_order`, `member_discount_percent` | | Member pricing used, and the plan % at that time |
| `status` | choices `pending_payment` / `placed` / `completed` / `cancelled` | Overall status |
| `payment_method` | choices `card` / `cod` | Cash on delivery (plan.md 3.13) |
| `payment_status` | choices `unpaid` / `paid` / `failed` / `partially_refunded` / `refunded` | |
| `paid_at` | `DateTimeField` NULL | |
| `customer_note` | `TextField(blank=True)` | |

Helpers: `is_guest`, `recalculate_totals()` (sums the vendor parts), `mark_placed(paid)` (card webhook or COD
confirm; moves every vendor part to `paid` or `confirmed`), `refresh_status()` (from the vendor parts).

### `VendorOrder`

| Field | Type | Notes |
|---|---|---|
| `order` | `ForeignKey(Order, CASCADE, related_name="vendor_orders")` | One per vendor per order |
| `vendor` | `ForeignKey(Vendor, PROTECT, related_name="orders")` | |
| `status` | choices (see below) | FR-28 |
| `subtotal`, `discount_total` | `DecimalField` | This vendor's items |
| `shipping` | `DecimalField` | `vendor.shipping_fee_for(zone)` |
| `commission_rate` | `DecimalField(5,2)` | Frozen `vendor.effective_commission_rate` at checkout (may be 0) |
| `commission` | `DecimalField` | `subtotal × rate / 100`; not charged on shipping |
| `vendor_earning` | `DecimalField` | `subtotal + shipping − commission` (FR-35) |
| `courier_name`, `tracking_number` | `CharField(blank=True)` | |
| `shipped_at`, `delivered_at`, `completed_at`, `cancelled_at` | `DateTimeField` NULL | Set by `set_status()` |
| `cancel_reason` | `CharField(blank=True)` | |

**Status flow** (`TRANSITIONS`). `confirmed` was added for cash on delivery:

```
pending_payment ─► paid (card) ─┐
        │      └─► confirmed (COD) ─┴─► processing ─► shipped ─► delivered ─► completed
        └───────── cancelled ◄── (any step before shipped)          └──► refunded ◄──┘
```

- `set_status(new, by, note)` checks the move, sets the timestamp, writes a `VendorOrderStatusLog` row and
  updates the order's status.
- A vendor may set `processing`, `shipped`, `delivered` and `cancelled`. A scheduled job sets `completed` after
  `RETURN_WINDOW_DAYS` (default 7).
- Other helpers: `calculate_totals()`, `can_cancel` (before shipping), `return_window_ends_at`, `can_request_return`.

### `OrderItem`

| Field | Type | Notes |
|---|---|---|
| `vendor_order` | `ForeignKey(VendorOrder, CASCADE, related_name="items")` | |
| `product`, `variant` | `ForeignKey(SET_NULL)` NULL | Kept if the product is deleted |
| `title_snapshot`, `variant_name_snapshot`, `sku_snapshot` | `CharField` | At purchase time (FR-30) |
| `condition_snapshot` | `CharField` default `new` | The product's condition at purchase (new or a used grade, FR-56) |
| `regular_price` | `DecimalField` | Normal unit price |
| `unit_price` | `DecimalField` | Price actually charged |
| `member_discount` | `DecimalField` | Auto: `regular_price − unit_price` |
| `quantity` | `PositiveIntegerField` ≥ 1 | |
| `line_total` | `DecimalField` | Auto: `unit_price × quantity` |

### `VendorOrderStatusLog` (timeline)

`vendor_order`, `from_status`, `to_status`, `changed_by` (User NULL), `note`, `created_at`. Written by
`set_status()` and shown as the order tracking timeline.

### `ReturnRequest` and `ReturnRequestItem` (FR-32)

| Field | Type | Notes |
|---|---|---|
| `vendor_order` | `ForeignKey(VendorOrder, CASCADE, related_name="return_requests")` | |
| `customer` | `ForeignKey(User, SET_NULL)` NULL | |
| `reason` | `TextField` | |
| `status` | choices `requested` / `approved` / `rejected` / `received` / `refunded` | |
| `refund_amount` | `DecimalField` | `calculate_refund()`: returned qty × unit price (shipping not refunded) |
| `response_note`, `resolved_at` | | Vendor/admin reply |

`ReturnRequestItem`: `return_request`, `order_item` (PROTECT), `quantity`. It is checked against the bought
quantity and the same vendor order. Cancelling before shipping needs no request: it is `set_status("cancelled")`.

---

## payments

Customer charges, refunds, vendor payouts and Stripe webhook de-duplication (FR-33 to FR-37).

### `Payment`

One charge for a whole `Order` (FR-33).

| Field | Type | Notes |
|---|---|---|
| `order` | `ForeignKey(Order, PROTECT, related_name="payments")` | An order can have several attempts |
| `method` | choices `card` / `cod` | Cash on delivery is recorded when the courier collects it |
| `status` | choices `pending` / `processing` / `succeeded` / `failed` / `canceled` | Card: mirrors the PaymentIntent |
| `amount`, `currency` | `DecimalField`, `CharField(3)` default `bdt` | |
| `refunded_amount` | `DecimalField(default=0)` | DB check: `≤ amount` (partial refunds, FR-36) |
| `stripe_payment_intent_id` | `CharField(unique=True)` NULL | |
| `stripe_charge_id`, `failure_message` | `CharField(blank=True)` | |
| `paid_at` | `DateTimeField` NULL | |

Helpers: `refundable_amount`, `is_fully_refunded`, `mark_succeeded(charge_id)`, `mark_failed(message)`.

### `Refund`

| Field | Type | Notes |
|---|---|---|
| `payment` | `ForeignKey(Payment, PROTECT, related_name="refunds")` | |
| `vendor_order` | `ForeignKey(VendorOrder, PROTECT)` NULL | Which vendor's part; must be in the same order |
| `return_request` | `ForeignKey(ReturnRequest, SET_NULL)` NULL | When the refund comes from a return |
| `amount` | `DecimalField` ≥ 0.01 | `clean()`: at most `payment.refundable_amount` |
| `reason` | `CharField(blank=True)` | |
| `status` | choices `pending` / `succeeded` / `failed` | |
| `stripe_refund_id` | `CharField(unique=True)` NULL | |
| `created_by` | `ForeignKey(User, SET_NULL)` NULL | Admin who made it |

### `Payout`

Money sent to a vendor for a completed `VendorOrder` (FR-35).

| Field | Type | Notes |
|---|---|---|
| `vendor_order` | `ForeignKey(VendorOrder, PROTECT, related_name="payouts")` | |
| `vendor` | `ForeignKey(Vendor, PROTECT, related_name="payouts")` | `clean()`: must match the vendor order |
| `amount`, `currency` | | Normally `vendor_order.vendor_earning` |
| `method` | choices `stripe` / `manual` | `manual` = bank or bKash payout where Stripe Connect is not available (open decision 2) |
| `status` | choices `pending` / `paid` / `failed` / `reversed` | Created by a Celery job |
| `stripe_transfer_id` | `CharField(unique=True)` NULL | |
| `reference` | `CharField(blank=True)` | Bank / bKash transaction ID for manual payouts |
| `reversed_amount` | `DecimalField(default=0)` | After a refund (FR-36); DB check `≤ amount` |
| `failure_reason`, `paid_at` | | |

Constraint: only one `pending` or `paid` payout per vendor order, so a vendor can never be paid twice.
Helper: `mark_paid(transfer_id, reference)`.

### `WebhookEvent`

| Field | Type | Notes |
|---|---|---|
| `stripe_event_id` | `CharField(unique=True)` | Makes webhook handling idempotent (FR-37) |
| `type` | `CharField` | e.g. `payment_intent.succeeded` |
| `source` | choices `platform` / `connect` | Which webhook endpoint received it |
| `payload` | `JSONField` | Raw event, for debugging and replays |
| `received_at`, `processed_at` | `DateTimeField` | `processed_at` NULL = not handled yet |
| `attempts`, `error` | | Failed handling, for retries |

Helpers: `is_processed`, `mark_processed()`, `mark_failed(error)`.

---

## reviews

Product reviews, seller reviews and the wishlist.

### `Review` (product review)

| Field | Type | Notes |
|---|---|---|
| `product` | `ForeignKey(Product, CASCADE, related_name="reviews")` | |
| `customer` | `ForeignKey(User, CASCADE, related_name="reviews")` | |
| `order_item` | `OneToOneField(OrderItem, PROTECT, related_name="review")` | Proves the purchase; one review per bought item (FR-38) |
| `rating` | `PositiveSmallIntegerField` | 1–5 (validators + DB check) |
| `text` | `TextField(blank=True)` | |
| `is_hidden`, `hidden_reason` | | Admin moderation (FR-39) |

`clean()`: the item must be for this product, bought by this customer, and its vendor order must be `delivered`
or `completed`. Index: `(product, is_hidden, -created_at)`.

### `SellerReview`

| Field | Type | Notes |
|---|---|---|
| `vendor_order` | `OneToOneField(VendorOrder, CASCADE, related_name="seller_review")` | One review per vendor order (FR-55) |
| `vendor` | `ForeignKey(Vendor, CASCADE, related_name="seller_reviews")` | Filled from `vendor_order` on save if empty |
| `customer` | `ForeignKey(User, CASCADE, related_name="seller_reviews")` | |
| `rating` | `PositiveSmallIntegerField` | 1–5 (validators + DB check) |
| `text` | `TextField(blank=True)` | |
| `is_hidden`, `hidden_reason` | | |

`clean()`: same rules as `Review` (own order, right store, after delivery).
Shown on the store page and read by the chatbot's `get_seller_reviews` tool.

**Cached ratings:** [reviews/signals.py](reviews/signals.py) recalculates `Product.rating_avg/review_count` and
`Vendor.rating_avg/review_count` from **visible** reviews after every save or delete, including admin bulk delete.
Admin "Hide/Show selected" actions save one by one, so the ratings update. `QuerySet.update()` sends no signals:
call `Review.update_product_rating(product)` or `SellerReview.update_vendor_rating(vendor)` after one.

### `Wishlist`

| Field | Type | Notes |
|---|---|---|
| `user` | `ForeignKey(User, CASCADE, related_name="wishlist")` | |
| `product` | `ForeignKey(Product, CASCADE, related_name="wishlisted_by")` | |
| `created_at` | `DateTimeField(auto_now_add=True)` | |

Constraint: one row per user + product.

---

## Apps without models

These three apps are **built** but have no tables of their own.

| App | Why it has no models |
|---|---|
| `notifications` | Email templates and Celery tasks only |
| `dashboard` | Report endpoints that read other apps' tables |
| `ai` | Chatbot history is kept in the browser in v1 (FR-54) |

### notifications — emails (FR-44)

Other apps never call notifications. [notifications/signals.py](notifications/signals.py) listens to their
changes and queues a Celery task in [notifications/tasks.py](notifications/tasks.py) **after the DB commit**.
Tasks retry with back-off.

| Trigger | Email to | Template |
|---|---|---|
| `orders.signals.order_placed` (sent by `Order.mark_placed()`) | customer | `order_confirmation` |
| Status log → `paid` / `confirmed` | vendor | `vendor_new_order` |
| Status log → `processing` / `shipped` / `delivered` / `cancelled` / `refunded` | customer | `order_status` |
| `Vendor` created, or `status` changed | vendor | `vendor_pending` / `vendor_approved` / `vendor_rejected` / `vendor_suspended` |
| `CustomerSubscription` becomes active, renews, becomes `past_due`, or `canceled` | customer | `subscription_started` / `_renewed` / `_payment_failed` / `_canceled` |
| `Payout` becomes `paid` | vendor | `payout_sent` |

Templates: [notifications/templates/notifications/email/](notifications/templates/notifications/email/). Each email
has `<name>_subject.txt` and `<name>.txt`. The HTML version is made from the text. Rendering and sending are in
[notifications/emails.py](notifications/emails.py). Email verification and password reset will come from the
accounts API.

**Celery:** the app is in [core/celery_app.py](core/celery_app.py). (It was named so while `manage.py` sat in
`core/`, where a `core/celery.py` hid the real `celery` package. `manage.py` is now in `backend/`, so the name no
longer matters, but it stays as is.)
- **Development:** `CELERY_TASK_ALWAYS_EAGER=True` runs tasks at once, with no Redis. Emails are printed in the
  terminal (console backend).
- **Production:** run a worker with `celery -A core worker -l info` (on Windows add `-P solo`).

### dashboard — reports (FR-41, FR-42)

[dashboard/services.py](dashboard/services.py) holds the queries, [dashboard/views.py](dashboard/views.py) the endpoints:

| Endpoint | Access | Returns |
|---|---|---|
| `GET vendor/stats/?period=7d\|30d\|90d\|all` | Approved vendor (`core.permissions.IsApprovedVendor`) | Sales, orders, orders to ship, earnings (pending / paid out), low stock (≤ 5, products and variants), top 5 products, sales by day, rating |
| `GET admin/reports/?from=&to=` | Admin | GMV, orders, member orders, commission, refunds, active subscribers, new / pending vendors, pending payouts (default: last 30 days) |
| `GET admin/reports/listings/?status=` | Admin | Paginated `ProductReport` list |

A "sale" is a vendor order in `paid`, `confirmed`, `processing`, `shipped`, `delivered` or `completed`.

### ai — chatbot (plan.md 3.11)

`POST chat/` ([ai/views.py](ai/views.py)) → [ai/services.py](ai/services.py) → Gemini via the
**google-genai SDK**, with automatic function calling over the 3 tools in [ai/tools.py](ai/tools.py):

| Tool | Reads |
|---|---|
| `search_products(keywords, category, max_price)` | `Product.objects.visible_to(user)`; up to 5, with the price this user pays |
| `get_seller_reviews(store_name)` | Store's average rating, count and 30 latest visible review texts (no names) |
| `get_price_range(keywords, category)` | Lowest / median / highest price of similar products |

- **Rate limit:** `CHAT_RATE` (default `20/hour`) per user, or per IP for guests (DRF `ScopedRateThrottle`, scope `chat`).
- **Input limits:** up to 500 characters per message and the last 10 history turns.
- **Timeout and errors:** after `GEMINI_TIMEOUT_SECONDS` the chat answers `503`, with "Sorry, the assistant is
  not available right now." It also does this when the chatbot is turned off, the key or model is missing, or
  Gemini fails.
- **Product cards:** built from `visible_to(user)` again, so members-only rules still apply.

---

## Gaps between plan.md and these models

These features in plan.md need fields that section 6 does not list yet. Decide before writing the migrations:

1. ~~**Guest checkout** (3.13): `Order.customer` must be nullable, and `Order` needs an `email` field.~~ Done.
2. ~~**Address form** (3.14): `Address` needs `full_name` and `phone`.~~ Done: added together with the `locations` fields.
3. ~~**Cash on delivery** (3.13): `Order` or `Payment` needs a `payment_method` field (`card` / `cod`).~~ Done on `Order`.
4. ~~**Shipping fee per vendor** (FR-24): `Vendor` needs a `shipping_fee` field (later, zone rates).~~ Done: three per-zone fee fields on `Vendor`.
5. **Default commission and member discount** (FR-18, FR-34): need a site-settings model or settings values.
6. ~~**"Report listing" button** (FR-6): needs a `ProductReport` model (product, reporter, reason, status).~~ Done in `catalog`.
7. **New-seller listing limit** (FR-6): can be computed from completed `VendorOrder`s, so no field is needed.
8. ~~**Cancel / return requests** (FR-32): need a `ReturnRequest` model (vendor_order, items, reason, status).~~ Done.
9. ~~**Order status timeline** (3.13): needs a `VendorOrderStatusLog` model (vendor_order, status, created_at).~~ Done.
10. ~~**Plan benefits list**: `SubscriptionPlan` needs a `benefits` `JSONField`.~~ Done.
11. ~~**Guest cart with JWT**: `Cart` needs a `token` (UUID) for the `X-Cart-Token` header, instead of `session_key`.~~ Done.

The endpoints that use these are listed in [api.md](api.md).
