# API Reference — App by App

> **Status: built (2026-12-22), updated 2026-12-24.** All 90 endpoints below are implemented (each app has `urls.py`,
> `views.py` and, where needed, `serializers.py` / `services.py`) and pass an end-to-end test on PostgreSQL with Stripe mocked.
> 2026-12-24: used products (`condition`, `condition_note`, `?condition=` filter, FR-56) and admin-only commission
> (`vendor/terms/`, `admin/settings/`, `admin/vendors/{id}/commission/`; no fixed rate, 0% allowed, FR-34).
> Admin pages: `PATCH admin/reports/listings/{id}/` (dismiss / reopen / hide listing), `is_staff` on the user.
> Based on [../plan.md](../plan.md) (sections 3, 7 and 8) and the models in [README.md](README.md).
>
> Small additions to the shapes below: `auth/me/` also returns `email_verified`; cart responses add `delivery_zone`
> and `item_count` (shipping is estimated from `?zone=` or the default address, else `outside_dhaka`);
> `checkout/` adds `status`; order details add `payment_status`, `can_cancel`, `can_request_return`;
> `vendor/orders/{id}/` adds `allowed_next`. Extra route: `POST auth/verify/` checks an access token.
> If the cart changed since the customer last saw it (stock, price, membership), `checkout/` answers `400` with
> `warnings` and nothing is charged.

## Conventions

- **Base URL:** `/api/v1/`. Every path below is relative to it and ends with `/` (Django REST Framework style).
- **Format:** JSON. Image uploads use `multipart/form-data`.
- **Auth:** `Authorization: Bearer <access_token>` (JWT, SimpleJWT).
- **Money:** sent and returned as strings with 2 decimals, e.g. `"450.00"`, so no precision is lost.
- **Guest cart:** guests send `X-Cart-Token: <token>`. The token comes from the first `GET cart/` response.
- **Lists are paginated:** `?page=2&page_size=20` →
  ```json
  { "count": 134, "next": "…?page=3", "previous": "…?page=1", "results": [ … ] }
  ```
- **Errors:**
  ```json
  { "detail": "Not found." }                          // general error
  { "email": ["A user with this email already exists."] }   // field errors (400)
  ```

**Who can call (Access column):**

| Access | Meaning |
|---|---|
| Public | Anyone, no token |
| User | Logged-in user |
| Guest/User | Works with a JWT or an `X-Cart-Token` |
| Vendor | Logged-in user who owns an `approved` store; only their own data |
| Admin | `is_staff` user |
| Stripe | Stripe servers only; the signature is checked |

## Contents

| App | Endpoints |
|---|---|
| [locations](#locations) | divisions, districts, upazilas, area search (address dropdowns) |
| [accounts](#accounts) | auth, profile, addresses |
| [vendors](#vendors) | open a store, store settings, Stripe Connect, public store page, admin approval |
| [catalog](#catalog) | categories, product list/detail, vendor product CRUD, variants, images, CSV, report listing |
| [subscriptions](#subscriptions) | plans, subscribe, my subscription, billing portal |
| [cart](#cart) | cart and items |
| [orders](#orders) | checkout, my orders, cancel/return, guest tracking, vendor orders |
| [payments](#payments) | Stripe webhooks, vendor earnings, admin refunds |
| [reviews](#reviews) | product reviews, seller reviews, wishlist |
| [dashboard](#dashboard) | vendor stats, admin reports |
| [ai](#ai) | chatbot |
| `core`, `notifications` | no endpoints (shared code and Celery email tasks) |

---

## locations

Address dropdowns and suggestions come from our own database. No map API is used. The data comes from
[seeders/locations/](seeders/locations/). All endpoints are public, read-only and not paginated (the lists are small).
Cache them in Redis and in the browser, because the data almost never changes.

| Method | Path | Access | Purpose |
|---|---|---|---|
| GET | `locations/divisions/` | Public | All 8 divisions |
| GET | `locations/districts/?division={id}` | Public | Districts of a division (all 64 without the filter) |
| GET | `locations/upazilas/?district={id}` | Public | Upazilas and thanas of a district |
| GET | `locations/search/?q={text}` | Public | Type-ahead: find an area by name, with its district and division |

**`GET locations/divisions/`**
```json
[ { "id": 1, "name": "Dhaka", "bn_name": "ঢাকা" }, { "id": 2, "name": "Chattogram", "bn_name": "চট্টগ্রাম" } ]
```

**`GET locations/districts/?division=1`**
```json
[ { "id": 1, "name": "Dhaka", "bn_name": "ঢাকা", "division": 1 }, { "id": 2, "name": "Faridpur", "bn_name": "ফরিদপুর", "division": 1 } ]
```

**`GET locations/upazilas/?district=1`** — city areas first, then upazilas, each sorted by name
```json
[ { "id": 27, "name": "Mirpur", "kind": "metro_thana", "delivery_zone": "inside_dhaka", "district": 1 },
  { "id": 56, "name": "Savar", "kind": "upazila", "delivery_zone": "sub_dhaka", "district": 1 } ]
```

**`GET locations/search/?q=mirp`** — at least 2 characters; matches `name` and `bn_name`, up to 10 results
```json
[ { "upazila": { "id": 27, "name": "Mirpur", "kind": "metro_thana" },
    "district": { "id": 1, "name": "Dhaka" }, "division": { "id": 1, "name": "Dhaka" },
    "label": "Mirpur, Dhaka, Dhaka Division", "delivery_zone": "inside_dhaka" },
  { "upazila": { "id": 370, "name": "Mirpur", "kind": "upazila" },
    "district": { "id": 38, "name": "Kushtia" }, "division": { "id": 4, "name": "Khulna" },
    "label": "Mirpur, Kushtia, Khulna Division", "delivery_zone": "outside_dhaka" } ]
```
Picking a result fills all three address dropdowns at once.

**How the checkout address form uses them**
1. Load `locations/divisions/` → the customer picks a division.
2. Load `locations/districts/?division=…` → picks a district.
3. Load `locations/upazilas/?district=…` → picks an upazila or thana.
4. Or type in the search box (`locations/search/`) and pick a suggestion.
5. Type the house, road and area as free text, then submit the IDs with the address.

---

## accounts

| Method | Path | Access | Purpose |
|---|---|---|---|
| POST | `auth/register/` | Public | Create an account and send the verification email |
| POST | `auth/verify-email/` | Public | Confirm the email with the key from the email link |
| POST | `auth/resend-verification/` | Public | Send the verification email again |
| POST | `auth/login/` | Public | Get access + refresh tokens |
| POST | `auth/refresh/` | Public | Get a new access token |
| POST | `auth/logout/` | User | Blacklist the refresh token |
| POST | `auth/google/` | Public | Log in with Google (optional, FR-4) |
| POST | `auth/password-reset/` | Public | Email a reset link |
| POST | `auth/password-reset/confirm/` | Public | Set a new password from the link |
| POST | `auth/password-change/` | User | Change the password while logged in |
| GET | `auth/me/` | User | Current user's profile |
| PATCH | `auth/me/` | User | Update the profile |
| GET | `addresses/` | User | List my addresses |
| POST | `addresses/` | User | Add an address |
| PATCH | `addresses/{id}/` | User | Edit an address |
| DELETE | `addresses/{id}/` | User | Delete an address |

**`POST auth/register/`**
```json
// request
{ "email": "rahim@example.com", "password": "S3cret!pass", "first_name": "Rahim", "last_name": "Uddin" }
// 201
{ "id": 7, "email": "rahim@example.com", "detail": "Verification email sent." }
```

**`POST auth/verify-email/`** → request `{ "key": "MTI:1t2x…" }` → `200 { "detail": "Email verified." }`

**`POST auth/resend-verification/`** → request `{ "email": "rahim@example.com" }` → `200`

**`POST auth/login/`**
```json
// request
{ "email": "rahim@example.com", "password": "S3cret!pass" }
// 200
{ "access": "eyJ…", "refresh": "eyJ…", "user": { "id": 7, "email": "rahim@example.com", "is_vendor": false, "is_member": false } }
```

**`POST auth/refresh/`** → request `{ "refresh": "eyJ…" }` → `200 { "access": "eyJ…", "refresh": "eyJ…" }` (refresh rotation)

**`POST auth/logout/`** → request `{ "refresh": "eyJ…" }` → `205`

**`POST auth/google/`** → request `{ "access_token": "<Google token>" }` → same response as login

**`POST auth/password-reset/`** → request `{ "email": "rahim@example.com" }` → `200` (always, even for unknown emails)

**`POST auth/password-reset/confirm/`**
```json
{ "uid": "Nw", "token": "c3k-…", "new_password": "N3w!pass" }
```

**`POST auth/password-change/`** → request `{ "old_password": "…", "new_password": "…" }` → `200`

**`GET auth/me/`**
```json
{
  "id": 7, "email": "rahim@example.com", "first_name": "Rahim", "last_name": "Uddin",
  "phone": "01700000000", "avatar": "https://…/avatars/7.jpg",
  "is_vendor": true, "vendor_slug": "rahim-fashion", "is_staff": false,
  "is_member": true, "membership_ends": "2027-01-20T00:00:00Z"
}
```

**`PATCH auth/me/`** (JSON, or `multipart/form-data` when `avatar` is sent)
```json
{ "first_name": "Rahim", "last_name": "Uddin", "phone": "01700000000" }
```

**`POST addresses/`** / **`PATCH addresses/{id}/`**
```json
// request
{ "full_name": "Rahim Uddin", "phone": "01700000000",
  "division": 1, "district": 1, "upazila": 13,
  "area": "Dhanmondi", "line1": "House 12, Road 5", "postcode": "1205", "is_default": true }

// 201 / 200
{ "id": 5, "full_name": "Rahim Uddin", "phone": "01700000000",
  "division": { "id": 1, "name": "Dhaka" }, "district": { "id": 1, "name": "Dhaka" },
  "upazila": { "id": 13, "name": "Dhanmondi", "delivery_zone": "inside_dhaka" },
  "area": "Dhanmondi", "line1": "House 12, Road 5", "postcode": "1205", "is_default": true }
```
Returns `400` when the upazila does not belong to the district, or the district does not belong to the division.
The phone must be a Bangladeshi mobile number (`01` + 9 digits).

---

## vendors

| Method | Path | Access | Purpose |
|---|---|---|---|
| GET | `vendor/terms/` | User | What a new store gets now: commission rate, listing limit, return window |
| POST | `vendor/apply/` | User | Open a store (approved at once unless manual approval is on) |
| GET | `vendor/store/` | Vendor | My store settings and status |
| PATCH | `vendor/store/` | Vendor | Edit the store |
| POST | `vendor/stripe/onboard/` | Vendor | Get a Stripe Connect onboarding link |
| GET | `vendor/stripe/status/` | Vendor | Check if payouts are enabled |
| GET | `stores/{slug}/` | Public | Public store page |
| GET | `admin/vendors/` | Admin | List vendors, `?status=pending` |
| POST | `admin/vendors/{id}/approve/` | Admin | Approve a store |
| POST | `admin/vendors/{id}/reject/` | Admin | Reject a store |
| POST | `admin/vendors/{id}/suspend/` | Admin | Suspend a store (hides its products) |
| PATCH | `admin/vendors/{id}/commission/` | Admin | Give a store its own commission rate (0 allowed), or `null` = platform rate |
| GET | `admin/settings/` | Admin | Marketplace settings (platform commission rate) |
| PATCH | `admin/settings/` | Admin | Change the platform commission rate (0–100, 0 allowed) |

**Commission (FR-34): only the admin sets it; there is no fixed rate in the code.** The platform rate starts at `0.00`
until the admin changes it. A store with its own rate uses that rate, even `0.00`. Each vendor order freezes the rate
at checkout (`commission_rate` on the vendor order), so later changes only affect new orders.

**`POST vendor/apply/`** (`multipart/form-data` if a logo is sent)
```json
// request — only store_name is required (FR-5)
{ "store_name": "Rahim Fashion", "logo": "<file, optional>" }
// 201
{ "id": 3, "store_name": "Rahim Fashion", "slug": "rahim-fashion", "status": "approved", "payouts_enabled": false }
```

**`GET vendor/store/`**
```json
{
  "id": 3, "store_name": "Rahim Fashion", "slug": "rahim-fashion", "logo": "https://…", "banner": "https://…",
  "description": "Cotton wear for everyday.", "status": "approved", "status_reason": "",
  "shipping_fee_inside_dhaka": "60.00", "shipping_fee_sub_dhaka": "100.00", "shipping_fee_outside_dhaka": "120.00",
  "payouts_enabled": false, "commission_rate": "8.00", "commission_source": "platform", "rating_avg": "4.60",
  "listing_limit": 20, "active_listings": 8
}
```
`commission_rate` is the rate that applies now (read-only for the seller). `commission_source` is `"store"` when the
admin gave this store its own rate, else `"platform"`.

**`PATCH vendor/store/`** (`multipart/form-data` for images) — `commission_rate` cannot be changed here (it is ignored).
```json
{ "store_name": "Rahim Fashion", "description": "…", "logo": "<file>", "banner": "<file>",
  "shipping_fee_inside_dhaka": "60.00", "shipping_fee_sub_dhaka": "100.00", "shipping_fee_outside_dhaka": "120.00" }
```

**`GET vendor/terms/`**
```json
{ "commission_rate": "8.00", "listing_limit": 20, "orders_to_unlock": 3, "return_window_days": 7, "auto_approve": true }
```

**`POST vendor/stripe/onboard/`** → no body → `200 { "url": "https://connect.stripe.com/setup/…" }`

**`GET vendor/stripe/status/`** → `200 { "stripe_account_id": "acct_…", "payouts_enabled": true }`

**`GET stores/{slug}/`**
```json
{ "store_name": "Rahim Fashion", "slug": "rahim-fashion", "logo": "…", "banner": "…", "description": "…",
  "rating_avg": "4.60", "review_count": 52, "product_count": 31, "joined": "2026-12-01" }
```
The store's products come from `GET products/?vendor=rahim-fashion` and its reviews from `GET stores/{slug}/reviews/`.

**`GET admin/vendors/?status=pending`** → paginated list of stores with `id`, `store_name`, `owner_email`, `status`,
`commission_rate` (the store's own rate or `null`), `effective_commission_rate`, `created_at`.

**`PATCH admin/vendors/{id}/commission/`**
```json
{ "commission_rate": "0" }      // 0% for this store
{ "commission_rate": "5.50" }   // its own 5.5%
{ "commission_rate": null }     // back to the platform rate
```
→ `200` with the store as in the admin list. Values must be 0–100 (`400` otherwise).

**`GET / PATCH admin/settings/`**
```json
{ "default_commission_rate": "8.00", "updated_at": "2026-12-24T10:00:00Z" }
```
PATCH `{ "default_commission_rate": "0" }` turns commission off for every store without its own rate.
Also editable in the Django admin (Marketplace settings, and the Commission column of Vendors).

**`POST admin/vendors/{id}/reject/`** and **`.../suspend/`** → request `{ "reason": "Fake products reported." }` (optional) → `200` with the new `status`. `approve/` needs no body.

---

## catalog

| Method | Path | Access | Purpose |
|---|---|---|---|
| GET | `categories/` | Public | Category tree |
| GET | `products/` | Public | Search, filter and sort products |
| GET | `products/{slug}/` | Public | Product detail (404 for members-only if not a member) |
| POST | `products/{slug}/report/` | User | Report a listing (FR-6) |
| GET | `vendor/products/` | Vendor | My products (all statuses) |
| POST | `vendor/products/` | Vendor | Create a product |
| GET | `vendor/products/{id}/` | Vendor | One of my products |
| PATCH | `vendor/products/{id}/` | Vendor | Edit a product |
| DELETE | `vendor/products/{id}/` | Vendor | Delete (or archive if it has orders) |
| POST | `vendor/products/{id}/variants/` | Vendor | Add a variant |
| PATCH | `vendor/products/{id}/variants/{variant_id}/` | Vendor | Edit a variant |
| DELETE | `vendor/products/{id}/variants/{variant_id}/` | Vendor | Delete a variant |
| POST | `vendor/products/{id}/images/` | Vendor | Upload an image |
| PATCH | `vendor/products/{id}/images/{image_id}/` | Vendor | Change the image position |
| DELETE | `vendor/products/{id}/images/{image_id}/` | Vendor | Delete an image |
| POST | `vendor/products/import/` | Vendor | Bulk import from CSV (FR-15) |
| GET | `vendor/products/export/` | Vendor | Download my products as CSV |

Categories are managed in the Django admin (FR-13), so there are no category write endpoints.

**`GET categories/`**
```json
[ { "id": 1, "name": "Clothing", "slug": "clothing",
    "children": [ { "id": 4, "name": "T-shirts", "slug": "t-shirts", "children": [] } ] } ]
```

**`GET products/`** — query parameters, all optional:

| Param | Example | Notes |
|---|---|---|
| `search` | `cotton shirt` | Title and description |
| `category` | `t-shirts` | Category slug; includes child categories |
| `vendor` | `rahim-fashion` | Store slug |
| `min_price`, `max_price` | `200`, `800` | Uses the price this user would pay |
| `min_rating` | `4` | |
| `members_only` | `true` | Members only; ignored for non-members |
| `condition` | `used` | `new`, `used` (any second-hand grade) or one grade: `like_new`, `good`, `fair` (FR-56) |
| `ordering` | `-created_at`, `price`, `-price`, `-popularity` | |
| `page`, `page_size` | `1`, `20` | |

```json
// 200 — each item in "results"
{ "id": 42, "slug": "cotton-tshirt-blue", "title": "Cotton T-shirt (Blue)",
  "image": "https://…/42-1.jpg", "price": "450.00", "member_price": "400.00", "your_price": "400.00",
  "visibility": "public", "condition": "new", "rating_avg": "4.50", "review_count": 12, "in_stock": true,
  "store": { "name": "Rahim Fashion", "slug": "rahim-fashion" } }
```
`your_price` is what the current user pays (plan.md "Price rule"). Non-members never see `members_only` products.

**`GET products/{slug}/`**
```json
{ "id": 42, "slug": "cotton-tshirt-blue", "title": "Cotton T-shirt (Blue)", "description": "…",
  "category": { "name": "T-shirts", "slug": "t-shirts" },
  "price": "450.00", "member_price": "400.00", "your_price": "400.00", "visibility": "public",
  "condition": "new", "condition_note": "",
  "stock": 25, "sku": "RF-TS-01", "rating_avg": "4.50", "review_count": 12,
  "images": [ { "id": 1, "image": "https://…", "position": 0 } ],
  "variants": [ { "id": 9, "name": "M", "price": "450.00", "member_price": "400.00", "your_price": "400.00", "stock": 10 } ],
  "store": { "name": "Rahim Fashion", "slug": "rahim-fashion", "rating_avg": "4.60" },
  "in_wishlist": false }
```

**`POST products/{slug}/report/`**
```json
{ "reason": "counterfeit", "details": "Logo is fake." }   // reason: counterfeit | wrong_category | offensive | scam | other
```

**`POST vendor/products/`** / **`PATCH vendor/products/{id}/`**
```json
// request — required: title, price, stock, category (plan.md 3.12)
{ "title": "Cotton T-shirt (Blue)", "description": "100% cotton.", "category": 4,
  "price": "450.00", "member_price": "400.00", "stock": 25, "sku": "RF-TS-01",
  "condition": "new", "condition_note": "",
  "visibility": "public", "status": "published" }
// 201 / 200: the product as in GET vendor/products/{id}/
```
Returns `400` when the store is not `approved` and `status` is `published`, or when the new-seller listing limit is reached.

**Used products (FR-56):** `condition` is `new` (default), `like_new`, `good` or `fair`. `condition_note` (up to 255
characters) describes wear for used items; it is emptied for `new`. Example: `{ "condition": "good", "condition_note": "Small fade on one sleeve." }`.

**`POST vendor/products/{id}/variants/`**
```json
{ "name": "M", "sku": "RF-TS-01-M", "price_override": null, "member_price_override": null, "stock": 10 }
```

**`POST vendor/products/{id}/images/`** (`multipart/form-data`) → fields `image` (file), `position` (int) → `201 { "id": 1, "image": "https://…", "position": 0 }`

**`PATCH vendor/products/{id}/images/{image_id}/`** → `{ "position": 2 }`

**`POST vendor/products/import/`** (`multipart/form-data`) → field `file` (CSV with columns `title, description, category_slug, price, member_price, stock, sku, visibility, status, condition, condition_note`; the last two are optional, empty = new)
```json
// 200
{ "created": 18, "updated": 2, "errors": [ { "row": 7, "error": "Unknown category 'shoes'." } ] }
```

**`GET vendor/products/export/`** → `200 text/csv` file download.

---

## subscriptions

| Method | Path | Access | Purpose |
|---|---|---|---|
| GET | `plans/` | Public | Active membership plans |
| POST | `subscriptions/checkout/` | User | Start a Stripe Checkout session (subscription mode) |
| GET | `subscriptions/me/` | User | My subscription |
| POST | `subscriptions/portal/` | User | Open the Stripe Customer Portal (change card, cancel, invoices) |

Subscription changes from Stripe arrive through `payments/webhook/` (see [payments](#payments)).

**`GET plans/`**
```json
[ { "id": 1, "name": "Monthly", "interval": "month", "price": "199.00", "member_discount_percent": "10.00",
    "benefits": ["Member prices", "Members-only products"] },
  { "id": 2, "name": "Yearly", "interval": "year", "price": "1990.00", "member_discount_percent": "10.00", "benefits": [ … ] } ]
```

**`POST subscriptions/checkout/`**
```json
// request
{ "plan_id": 1 }
// 200 — the frontend redirects to url
{ "url": "https://checkout.stripe.com/c/pay/cs_test_…" }
```
Returns `400` if the user already has an `active` or `trialing` subscription.

**`GET subscriptions/me/`**
```json
{ "plan": { "id": 1, "name": "Monthly" }, "status": "active",
  "current_period_end": "2027-01-20T00:00:00Z", "cancel_at_period_end": false, "is_member": true }
```
Returns `404` (or `{ "status": null, "is_member": false }`) when the user has never subscribed.

**`POST subscriptions/portal/`** → no body → `200 { "url": "https://billing.stripe.com/p/session/…" }`

---

## cart

| Method | Path | Access | Purpose |
|---|---|---|---|
| GET | `cart/` | Guest/User | Cart with server-calculated prices, grouped by vendor |
| POST | `cart/items/` | Guest/User | Add an item |
| PATCH | `cart/items/{id}/` | Guest/User | Change the quantity |
| DELETE | `cart/items/{id}/` | Guest/User | Remove an item |
| DELETE | `cart/` | Guest/User | Empty the cart |
| POST | `cart/merge/` | User | Move a guest cart into the user's cart after login |

**`GET cart/`**
```json
{
  "cart_token": "b1f3…",            // guests: save it and send it as X-Cart-Token
  "groups": [
    { "store": { "name": "Rahim Fashion", "slug": "rahim-fashion" },
      "items": [ { "id": 15, "product": { "id": 42, "slug": "cotton-tshirt-blue", "title": "Cotton T-shirt (Blue)", "image": "…" },
                   "variant": { "id": 9, "name": "M" }, "quantity": 2,
                   "unit_price": "400.00", "regular_price": "450.00", "line_total": "800.00", "in_stock": true } ],
      "subtotal": "800.00", "shipping": "60.00" }
  ],
  "subtotal": "800.00", "discount_total": "100.00", "shipping_total": "60.00", "grand_total": "860.00",
  "is_member_pricing": true,
  "warnings": [ "Only 1 left of 'Linen Shirt' — quantity reduced." ]
}
```

**`POST cart/items/`**
```json
// request
{ "product_id": 42, "variant_id": 9, "quantity": 2 }
// 201: the full cart, as in GET cart/
```
Returns `404` for a members-only product when the buyer is not a member, and `400` when stock is too low.

**`PATCH cart/items/{id}/`** → `{ "quantity": 3 }` → `200` full cart. A quantity of `0` removes the item.

**`POST cart/merge/`** → `{ "cart_token": "b1f3…" }` → `200` full cart.

---

## orders

| Method | Path | Access | Purpose |
|---|---|---|---|
| POST | `checkout/` | Guest/User | Create the order from the cart and start payment |
| GET | `orders/` | User | My orders |
| GET | `orders/{number}/` | User | Order detail with a status timeline per vendor |
| POST | `orders/{number}/cancel/` | User | Cancel before shipping (FR-32) |
| POST | `orders/{number}/return/` | User | Ask for a return/refund after delivery |
| GET | `orders/track/` | Public | Guest order tracking by number + email |
| GET | `vendor/orders/` | Vendor | My vendor orders, `?status=paid` |
| GET | `vendor/orders/{id}/` | Vendor | One vendor order with items and the shipping address |
| PATCH | `vendor/orders/{id}/` | Vendor | Update the status and the tracking number |

**`POST checkout/`**
```json
// request — logged-in user with a saved address
{ "address_id": 5, "payment_method": "card" }

// request — guest (plan.md 3.13): email and a new address instead of address_id
{ "email": "guest@example.com",
  "address": { "full_name": "Karim", "phone": "01800000000", "division": 2, "district": 17, "upazila": 177,
               "area": "Nasirabad", "line1": "House 4, Road 2", "postcode": "4000" },
  "payment_method": "cod" }      // card | cod

// 201
{ "order_number": "MV-2026-7K3Q9Z", "grand_total": "860.00", "payment_method": "card",
  "client_secret": "pi_…_secret_…" }   // null for cod
```
The server rebuilds all prices, and re-checks stock and membership (FR-23). With `card`, the frontend confirms the payment with Stripe Elements using `client_secret`. The order becomes `paid` only through the webhook.

**`GET orders/`** → paginated: `number`, `created_at`, `grand_total`, `status`, `item_count`, `payment_method`.

**`GET orders/{number}/`**
```json
{ "number": "MV-2026-7K3Q9Z", "created_at": "2026-12-20T10:00:00Z", "status": "paid",
  "shipping_address": { "full_name": "Rahim Uddin", "line1": "…", "city": "Dhaka" },
  "subtotal": "900.00", "discount_total": "100.00", "shipping_total": "60.00", "grand_total": "860.00",
  "is_member_order": true, "payment_method": "card",
  "vendor_orders": [
    { "id": 31, "store": { "name": "Rahim Fashion", "slug": "rahim-fashion" }, "status": "shipped",
      "tracking_number": "SA123456", "can_review_seller": false,
      "items": [ { "id": 77, "title_snapshot": "Cotton T-shirt (Blue) — M", "condition": "new", "unit_price": "400.00",
                   "member_discount": "50.00", "quantity": 2, "line_total": "800.00", "product_slug": "cotton-tshirt-blue",
                   "can_review": false } ],
      "timeline": [ { "status": "paid", "at": "2026-12-20T10:01:00Z" }, { "status": "shipped", "at": "2026-12-21T09:00:00Z" } ] } ] }
```

**`POST orders/{number}/cancel/`**
```json
{ "vendor_order_id": 31, "reason": "Ordered by mistake." }   // omit vendor_order_id to cancel every part not yet shipped
```

**`POST orders/{number}/return/`**
```json
{ "vendor_order_id": 31, "items": [ { "order_item_id": 77, "quantity": 1 } ], "reason": "Wrong size." }
```
Returns `400` after the return window has passed.

**`GET orders/track/?number=MV-2026-7K3Q9Z&email=guest@example.com`** → same shape as `GET orders/{number}/` without the address details.

**`GET vendor/orders/{id}/`** → the vendor order with `items`, `shipping_address`, `subtotal`, `shipping`, `commission`, `vendor_earning`, `status` and `tracking_number`.

**`PATCH vendor/orders/{id}/`**
```json
{ "status": "shipped", "tracking_number": "SA123456" }
```
Only allowed moves: `paid/confirmed → processing → shipped → delivered`, or `paid/confirmed/processing → cancelled`
(`confirmed` = cash-on-delivery order). Others return `400`. Each change is saved in the status timeline.
`completed` is set by the system after the return window.

---

## payments

| Method | Path | Access | Purpose |
|---|---|---|---|
| POST | `payments/webhook/` | Stripe | Payment and subscription events |
| POST | `payments/connect-webhook/` | Stripe | Connect events (`account.updated`) |
| GET | `vendor/earnings/` | Vendor | Pending and paid earnings, payout list |
| POST | `admin/orders/{number}/refund/` | Admin | Full or partial refund |

**`POST payments/webhook/`** — raw Stripe event body with the `Stripe-Signature` header. Checked with `STRIPE_WEBHOOK_SECRET`. Every `event.id` is saved in `WebhookEvent`, so repeats are ignored. Handled events:

| Event | Action |
|---|---|
| `payment_intent.succeeded` | Order → `paid`, reduce stock, send emails |
| `payment_intent.payment_failed` | Mark the payment failed |
| `charge.refunded` | Update `Payment.refunded_amount` |
| `checkout.session.completed` | Create or link the `CustomerSubscription` |
| `customer.subscription.created/updated/deleted` | Sync the status and `current_period_end` |
| `invoice.paid` / `invoice.payment_failed` | Renewal OK / move to `past_due` |

**`POST payments/connect-webhook/`** — same rules, with `STRIPE_CONNECT_WEBHOOK_SECRET`. `account.updated` sets `Vendor.payouts_enabled`.

Both return `200 {}` quickly, or `400` when the signature is wrong.

**`GET vendor/earnings/`**
```json
{ "pending": "5400.00", "paid_out": "23100.00", "on_hold_reason": null,
  "payouts": [ { "id": 12, "vendor_order_id": 31, "order_number": "MV-2026-7K3Q9Z", "amount": "740.00",
                 "status": "paid", "stripe_transfer_id": "tr_…", "created_at": "2027-01-05T00:00:00Z" } ] }
```
`on_hold_reason` is, for example, `"Connect your payout account."` when `payouts_enabled` is false.

**`POST admin/orders/{number}/refund/`**
```json
{ "vendor_order_id": 31, "amount": "400.00", "reason": "Item returned." }   // omit amount for a full refund
```

---

## reviews

| Method | Path | Access | Purpose |
|---|---|---|---|
| GET | `products/{slug}/reviews/` | Public | Product reviews |
| POST | `products/{slug}/reviews/` | User | Review a product you received (FR-38) |
| PATCH | `reviews/{id}/` | User | Edit my review |
| DELETE | `reviews/{id}/` | User | Delete my review |
| GET | `stores/{slug}/reviews/` | Public | Seller reviews of a store |
| POST | `orders/{number}/seller-review/` | User | Review the seller of a delivered vendor order (FR-55) |
| GET | `wishlist/` | User | My wishlist |
| POST | `wishlist/` | User | Add a product |
| DELETE | `wishlist/{product_id}/` | User | Remove a product |
| PATCH | `admin/reviews/{id}/` | Admin | Hide or show a product review |
| PATCH | `admin/seller-reviews/{id}/` | Admin | Hide or show a seller review |

**`GET products/{slug}/reviews/`** → paginated; `?ordering=-created_at|-rating`
```json
{ "id": 5, "rating": 5, "text": "Great fabric.", "customer_name": "Rahim U.", "created_at": "2026-12-28T08:00:00Z" }
```
Only the first name and last initial are shown. Hidden reviews are left out.

**`POST products/{slug}/reviews/`**
```json
// request
{ "order_item_id": 77, "rating": 5, "text": "Great fabric." }
// 201: the review
```
Returns `403` if the item is not yours or not delivered, and `400` if you already reviewed it.

**`GET stores/{slug}/reviews/`**
```json
{ "rating_avg": "4.60", "count": 52,
  "results": [ { "id": 3, "rating": 4, "text": "Fast delivery.", "customer_name": "Karim H.", "created_at": "…" } ] }
```

**`POST orders/{number}/seller-review/`**
```json
{ "vendor_order_id": 31, "rating": 5, "text": "Packed well, shipped fast." }
```
Allowed once per vendor order, after `delivered`.

**`GET wishlist/`** → list of product cards (same shape as an item in `GET products/`).

**`POST wishlist/`** → `{ "product_id": 42 }` → `201`. **`DELETE wishlist/42/`** → `204`.

**`PATCH admin/reviews/{id}/`** / **`admin/seller-reviews/{id}/`** → `{ "is_hidden": true }`

---

## dashboard

| Method | Path | Access | Purpose |
|---|---|---|---|
| GET | `vendor/stats/` | Vendor | Vendor dashboard numbers (FR-41) |
| GET | `admin/reports/` | Admin | Platform report (FR-42) |
| GET | `admin/reports/listings/` | Admin | Reported listings to review |
| PATCH | `admin/reports/listings/{id}/` | Admin | Close, reopen or act on a report |

**`GET vendor/stats/?period=30d`** (`7d` | `30d` | `90d` | `all`)
```json
{ "period": "30d", "sales_total": "48200.00", "order_count": 64, "orders_to_ship": 5,
  "earnings": { "pending": "5400.00", "paid_out": "23100.00" }, "payouts_enabled": true,
  "low_stock": [ { "product_id": 42, "title": "Cotton T-shirt (Blue)", "variant": "M", "stock": 2 } ],
  "top_products": [ { "product_id": 42, "title": "Cotton T-shirt (Blue)", "sold": 31, "revenue": "12400.00" } ],
  "sales_by_day": [ { "date": "2026-12-19", "total": "1800.00", "orders": 3 } ],
  "rating_avg": "4.60", "review_count": 52 }
```
Access: an approved vendor (`403` otherwise). A bad `period` returns `400`. Low stock = 5 or fewer.

**`GET admin/reports/?from=2026-12-01&to=2026-12-31`** (default: the last 30 days)
```json
{ "from": "2026-12-01", "to": "2026-12-31",
  "gmv": "1250000.00", "orders": 2140, "member_orders": 610, "commission_earned": "125000.00",
  "refunds_total": "18000.00", "active_subscribers": 312, "new_vendors": 41, "vendors_pending": 3,
  "payouts_pending": "54000.00" }
```

**`GET admin/reports/listings/?status=open`** → paginated:
```json
{ "id": 8, "product": { "id": 42, "slug": "cotton-tshirt-blue", "title": "…", "status": "published", "condition": "new",
                        "store": "Rahim Fashion", "store_slug": "rahim-fashion", "vendor_id": 3, "vendor_status": "approved" },
  "reason": "counterfeit", "details": "…", "reporter_email": "karim@example.com", "status": "open", "admin_note": "", "created_at": "…" }
```

**`PATCH admin/reports/listings/{id}/`** — all fields optional:
```json
{ "status": "dismissed", "admin_note": "Seller showed proof" }   // status: open | actioned | dismissed
{ "hide_product": true }   // archives the listing and marks every open report on it "actioned"
// 200 → the report, same shape as above; bad status → 400; non-admin → 403
```
To suspend the store behind a report, call `POST admin/vendors/{vendor_id}/suspend/` and then set the report to `actioned`.

---

## ai

| Method | Path | Access | Purpose |
|---|---|---|---|
| POST | `chat/` | Public (guests) or User | Chatbot: product ideas, seller reviews, price advice |

**`POST chat/`**
```json
// request — history is kept in the browser (FR-54); send only the last few messages
{ "message": "Gift for my sister under 2000 taka",
  "history": [ { "role": "user", "text": "Hi" }, { "role": "model", "text": "Hello! How can I help?" } ] }

// 200
{ "reply": "Here are 3 ideas under ৳2000: …",
  "products": [ { "id": 42, "slug": "cotton-tshirt-blue", "title": "Cotton T-shirt (Blue)", "image": "…",
                  "your_price": "400.00", "rating_avg": "4.50", "store": { "name": "Rahim Fashion", "slug": "rahim-fashion" } } ] }
```

| Status | When |
|---|---|
| `429` | More than 20 messages in an hour (FR-53) → `{ "detail": "Too many messages. Try again later." }` |
| `503` | Gemini failed or `CHATBOT_ENABLED=False` → `{ "reply": "Sorry, the assistant is not available right now.", "products": [] }` |

No personal data goes to Gemini (FR-52). Products come only from `visible_to(user)`, so members-only rules still apply.

---

## Endpoints that need models not yet in plan.md section 6

None left. Every model these endpoints need is now built: `Order.email`, `payment_method`, `ProductReport`,
`ReturnRequest`, `VendorOrderStatusLog`, `SubscriptionPlan.benefits` and `Cart.token`. See [README.md](README.md).
