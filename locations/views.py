"""Address dropdowns and type-ahead (backend/api.md "locations"). Public, read-only, not paginated.

The data almost never changes, so responses are cached for a day (server cache + browser Cache-Control).
"""
from django.db.models import Case, IntegerField, Q, Value, When
from django.utils.decorators import method_decorator
from django.views.decorators.cache import cache_page
from rest_framework.exceptions import ValidationError
from rest_framework.generics import ListAPIView
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.views import APIView

from .models import District, Division, Upazila
from .serializers import DistrictSerializer, DivisionSerializer, UpazilaSerializer, search_result

DAY = 60 * 60 * 24
cached = method_decorator(cache_page(DAY), name="dispatch")


def int_param(request, name):
    value = request.query_params.get(name)
    if value in (None, ""):
        return None
    try:
        return int(value)
    except ValueError:
        raise ValidationError({name: "Must be a number."})


class PublicList(ListAPIView):
    permission_classes = [AllowAny]
    authentication_classes = []  # public data: a stale token must not cause a 401
    pagination_class = None


@cached
class DivisionListView(PublicList):
    """GET locations/divisions/"""

    queryset = Division.objects.all()
    serializer_class = DivisionSerializer


@cached
class DistrictListView(PublicList):
    """GET locations/districts/?division={id}"""

    serializer_class = DistrictSerializer

    def get_queryset(self):
        qs = District.objects.all()
        division = int_param(self.request, "division")
        return qs.filter(division_id=division) if division else qs


@cached
class UpazilaListView(PublicList):
    """GET locations/upazilas/?district={id} — city areas first, then upazilas, each by name."""

    serializer_class = UpazilaSerializer

    def get_queryset(self):
        qs = Upazila.objects.annotate(
            kind_order=Case(When(kind=Upazila.Kind.UPAZILA, then=Value(1)), default=Value(0), output_field=IntegerField())
        ).order_by("kind_order", "name")
        district = int_param(self.request, "district")
        return qs.filter(district_id=district) if district else qs


@cached
class LocationSearchView(APIView):
    """GET locations/search/?q=mirp — at least 2 characters, up to 10 results."""

    permission_classes = [AllowAny]
    authentication_classes = []

    def get(self, request):
        q = (request.query_params.get("q") or "").strip()
        if len(q) < 2:
            raise ValidationError({"q": "Type at least 2 characters."})
        matches = (
            Upazila.objects.filter(Q(name__icontains=q) | Q(bn_name__icontains=q))
            .select_related("district__division")
            .annotate(
                starts=Case(When(name__istartswith=q, then=Value(0)), default=Value(1), output_field=IntegerField())
            )
            .order_by("starts", "name")[:10]
        )
        return Response([search_result(u) for u in matches])
