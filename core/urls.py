"""Root URLs. Every API lives under /api/v1/ (see backend/api.md); each app has its own urls.py."""
from django.conf import settings
from django.conf.urls.static import static
from django.contrib import admin
from django.urls import include, path

API_APPS = [
    "locations",
    "accounts",
    "vendors",
    "catalog",
    "subscriptions",
    "cart",
    "orders",
    "payments",
    "reviews",
    "dashboard",
    "ai",
]

urlpatterns = [
    path("admin/", admin.site.urls),
    *(path("api/v1/", include(f"{app}.urls")) for app in API_APPS),
]

if settings.DEBUG:
    urlpatterns += static(settings.MEDIA_URL, document_root=settings.MEDIA_ROOT)
