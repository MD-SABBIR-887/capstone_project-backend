"""One place to get the configured Stripe module and convert money to Stripe's smallest unit."""
from decimal import ROUND_HALF_UP, Decimal

import stripe
from django.conf import settings
from rest_framework import status
from rest_framework.exceptions import APIException


class StripeUnavailable(APIException):
    status_code = status.HTTP_503_SERVICE_UNAVAILABLE
    default_detail = "Card payments are not available right now. Please try again later."
    default_code = "stripe_unavailable"


class StripeFailed(APIException):
    status_code = status.HTTP_502_BAD_GATEWAY
    default_detail = "The payment provider returned an error. Please try again."
    default_code = "stripe_failed"


def get_stripe():
    """The stripe module with the secret key set. Raises 503 when Stripe is not configured."""
    if not settings.STRIPE_SECRET_KEY:
        raise StripeUnavailable()
    stripe.api_key = settings.STRIPE_SECRET_KEY
    return stripe


def to_minor(amount):
    """Decimal taka -> integer poisha (Stripe amounts are in the smallest unit)."""
    return int((Decimal(amount) * 100).quantize(Decimal("1"), rounding=ROUND_HALF_UP))


def from_minor(amount):
    return (Decimal(amount or 0) / 100).quantize(Decimal("0.01"))


def call(fn, *args, **kwargs):
    """Run a Stripe call; return the result as a plain dict and turn Stripe errors into a 502 API error.

    (Since stripe-python v13, StripeObject is no longer a dict, so .get() would fail on it.)
    """
    try:
        result = fn(*args, **kwargs)
    except stripe.StripeError as exc:
        raise StripeFailed(detail=getattr(exc, "user_message", None) or StripeFailed.default_detail) from exc
    return result.to_dict() if hasattr(result, "to_dict") else result
