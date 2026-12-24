from rest_framework.permissions import BasePermission


class IsVendor(BasePermission):
    """Logged-in user who owns a store, whatever its status. Sets request.vendor.

    Used for store settings and products, so a pending store can see its status and prepare drafts.
    Publishing still needs an approved store (checked in the product serializer).
    """

    message = "You need to open a store first."

    def has_permission(self, request, view):
        user = request.user
        if not (user and user.is_authenticated):
            return False
        vendor = getattr(user, "vendor", None)  # missing reverse 1:1 -> None
        if vendor is None:
            return False
        request.vendor = vendor
        return True


class IsApprovedVendor(BasePermission):
    """Logged-in user who owns an approved store. Sets request.vendor for the view."""

    message = "You need an approved store to do this."

    def has_permission(self, request, view):
        user = request.user
        if not (user and user.is_authenticated):
            return False
        vendor = getattr(user, "vendor", None)  # missing reverse 1:1 -> None
        if vendor is None or not vendor.is_approved:
            return False
        request.vendor = vendor
        return True
