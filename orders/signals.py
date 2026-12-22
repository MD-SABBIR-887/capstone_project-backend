"""Custom signals sent by the orders app. Other apps (notifications) listen; orders does not import them."""
from django.dispatch import Signal

# Sent by Order.mark_placed() after a card payment succeeded or a cash-on-delivery order was confirmed.
# kwargs: order
order_placed = Signal()
