"""Checkout (plan.md section 8), stock reservation (FR-31), cancellation and returns (FR-32)."""
from decimal import Decimal

from django.db import transaction
from django.db.models import F
from rest_framework.exceptions import ValidationError

from cart.services import group_by_vendor, price_cart
from catalog.models import Product, ProductVariant
from core.membership import member_discount_percent
from core.stripe_client import StripeFailed, call, get_stripe, to_minor
from payments import services as payment_services
from payments.models import Payment

from .models import Order, OrderItem, ReturnRequest, ReturnRequestItem, VendorOrder

ZERO = Decimal("0.00")
S = VendorOrder.Status
STOCK_RESERVED = {S.PAID, S.CONFIRMED, S.PROCESSING}  # stock was taken; give it back on cancel


# ---------------------------------------------------------------- Stock
def _stock_rows(item):
    if item.variant_id:
        return ProductVariant.objects.select_for_update().filter(pk=item.variant_id)
    return Product.objects.select_for_update().filter(pk=item.product_id)


@transaction.atomic
def reserve_stock(order):
    """Take the stock when payment succeeds (card) or a COD order is placed. Never below 0."""
    for item in OrderItem.objects.filter(vendor_order__order=order).order_by("product_id", "variant_id"):
        row = _stock_rows(item).first()
        if row is not None:
            row.stock = max(row.stock - item.quantity, 0)
            row.save(update_fields=["stock", "updated_at"])
        if item.product_id:
            Product.objects.filter(pk=item.product_id).update(sold_count=F("sold_count") + item.quantity)


@transaction.atomic
def release_stock(vendor_order):
    for item in vendor_order.items.all().order_by("product_id", "variant_id"):
        row = _stock_rows(item).first()
        if row is not None:
            row.stock = row.stock + item.quantity
            row.save(update_fields=["stock", "updated_at"])
        if item.product_id:
            product = Product.objects.filter(pk=item.product_id).first()
            if product:
                product.sold_count = max(product.sold_count - item.quantity, 0)
                product.save(update_fields=["sold_count", "updated_at"])


# ---------------------------------------------------------------- Checkout
def checkout(cart, user, email, phone, address_snapshot, zone, payment_method):
    """Create Order + VendorOrders + OrderItems from the cart, then start the payment.

    Prices, stock and membership are checked again here (FR-23). If anything changed since the customer last
    saw the cart, nothing is created and a 400 lists the changes.
    Returns (order, client_secret or None).
    """
    lines, warnings = price_cart(cart, user, fix=False)
    if warnings:
        price_cart(cart, user, fix=True)  # apply the changes so the next GET cart/ shows them
        raise ValidationError({"detail": "Your cart changed. Please check it and try again.", "warnings": warnings})
    if not lines:
        raise ValidationError({"detail": "Your cart is empty."})

    discount = member_discount_percent(user)
    with transaction.atomic():
        order = Order.objects.create(
            customer=user, email=email, phone=phone, shipping_address=address_snapshot, delivery_zone=zone,
            is_member_order=discount is not None, member_discount_percent=discount,
            payment_method=payment_method,
        )
        for group in group_by_vendor(lines, zone):
            part = VendorOrder.objects.create(order=order, vendor=group["vendor"], shipping=group["shipping"])
            for line in group["lines"]:
                OrderItem.objects.create(
                    vendor_order=part, product=line.product, variant=line.variant,
                    title_snapshot=line.product.title[:200],
                    variant_name_snapshot=line.variant.name if line.variant else "",
                    sku_snapshot=(line.variant.sku if line.variant and line.variant.sku else line.product.sku)[:64],
                    condition_snapshot=line.product.condition,
                    regular_price=line.regular_price, unit_price=line.unit_price, quantity=line.quantity,
                )
            part.calculate_totals()
            part.save()
        order.recalculate_totals()
        order.save()

        client_secret = None
        if payment_method == Order.PaymentMethod.CARD:
            stripe = get_stripe()
            intent = call(
                stripe.PaymentIntent.create,
                amount=to_minor(order.grand_total),
                currency=order.currency,
                automatic_payment_methods={"enabled": True},
                receipt_email=order.email,
                transfer_group=order.number,  # vendor transfers later use the same group (FR-33)
                metadata={"order_id": order.pk, "order_number": order.number},
            )
            Payment.objects.create(
                order=order, method=Payment.Method.CARD, amount=order.grand_total, currency=order.currency,
                stripe_payment_intent_id=intent["id"],
            )
            client_secret = intent["client_secret"]
        else:
            Payment.objects.create(order=order, method=Payment.Method.COD, amount=order.grand_total, currency=order.currency)
            reserve_stock(order)
            order.mark_placed(paid=False)
        cart.clear()
    return order, client_secret


# ---------------------------------------------------------------- Cancel
def cancel_vendor_order(vendor_order, by=None, reason=""):
    """Cancel one vendor part before shipping: give the stock back and refund a card payment.

    Returns a warning text when the refund could not be made automatically (the admin can retry it), else None.
    """
    reserved = vendor_order.status in STOCK_RESERVED
    with transaction.atomic():
        vendor_order.set_status(S.CANCELLED, by=by, note=reason or "Cancelled")
        if reserved:
            release_stock(vendor_order)
    order = vendor_order.order
    if order.payment_method == Order.PaymentMethod.CARD:
        payment = payment_services.card_payment(order)
        amount = min(payment_services.vendor_order_charge(vendor_order), payment.refundable_amount) if payment else ZERO
        if payment and amount > 0:
            try:
                payment_services.refund(payment, amount, vendor_order=vendor_order, reason=reason or "Order cancelled", by=by)
            except Exception:  # Stripe down or not configured: the order is still cancelled
                return "The order was cancelled, but the refund could not be sent automatically. Our team will refund you."
    return None


# ---------------------------------------------------------------- Returns
def create_return(vendor_order, customer, items, reason):
    """items: [{"order_item_id": 77, "quantity": 1}]"""
    if not vendor_order.can_request_return:
        raise ValidationError({"detail": "Returns are possible only within the return window after delivery."})
    by_id = {i.pk: i for i in vendor_order.items.all()}
    already = {}
    for ri in ReturnRequestItem.objects.filter(
        return_request__vendor_order=vendor_order
    ).exclude(return_request__status=ReturnRequest.Status.REJECTED):
        already[ri.order_item_id] = already.get(ri.order_item_id, 0) + ri.quantity

    seen = set()
    for row in items:
        item = by_id.get(row["order_item_id"])
        if item is None:
            raise ValidationError({"items": [f"Item {row['order_item_id']} is not part of this order."]})
        if item.pk in seen:
            raise ValidationError({"items": [f"Item {item.pk} is listed twice."]})
        seen.add(item.pk)
        left = item.quantity - already.get(item.pk, 0)
        if row["quantity"] > left:
            raise ValidationError({"items": [f"You can return at most {left} of '{item.display_name}'."]})

    with transaction.atomic():
        request = ReturnRequest.objects.create(vendor_order=vendor_order, customer=customer, reason=reason)
        for row in items:
            ReturnRequestItem.objects.create(return_request=request, order_item=by_id[row["order_item_id"]], quantity=row["quantity"])
        request.calculate_refund()
        request.save(update_fields=["refund_amount", "updated_at"])
    return request
