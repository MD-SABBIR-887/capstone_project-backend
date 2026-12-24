"""Small helpers shared by the API views and serializers."""
from decimal import Decimal

CENT = Decimal("0.01")
ZERO = Decimal("0.00")


def money(value):
    """Decimal -> "450.00" (api.md: money is a string with 2 decimals)."""
    if value is None:
        return None
    return str(Decimal(value).quantize(CENT))


def absolute_url(request, file_field):
    """Full URL of an uploaded file, or None when there is no file."""
    if not file_field:
        return None
    url = file_field.url
    return request.build_absolute_uri(url) if request is not None else url


def public_name(user):
    """"Rahim U." — first name and last initial only, for reviews shown to everyone."""
    if user is None:
        return "Customer"
    first = (user.first_name or "").strip()
    last = (user.last_name or "").strip()
    if not first:
        return "Customer"
    return f"{first} {last[0]}." if last else first
