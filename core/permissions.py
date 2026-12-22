from rest_framework.permissions import BasePermission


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
