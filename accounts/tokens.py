"""Signed email-verification keys, e.g. "MTI:1t2x…" (the user ID, signed and time-stamped).

No table is needed: the signature proves the key came from us, and max_age makes it expire.
"""
from django.conf import settings
from django.core import signing

SALT = "accounts.verify-email"


def make_email_key(user):
    return signing.dumps(user.pk, salt=SALT, compress=False)


def read_email_key(key):
    """Return the user ID in the key, or None when the key is wrong or expired."""
    try:
        return signing.loads(key, salt=SALT, max_age=settings.EMAIL_VERIFY_DAYS * 24 * 3600)
    except signing.BadSignature:  # includes SignatureExpired
        return None
