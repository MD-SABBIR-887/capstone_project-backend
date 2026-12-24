"""Categories, product browsing, reports and the vendor's product tools (backend/api.md "catalog")."""
import csv
import io
from decimal import Decimal, InvalidOperation

from django.db import IntegrityError, transaction
from django.db.models import Prefetch, Q
from django.http import HttpResponse
from django.shortcuts import get_object_or_404
from rest_framework import mixins, status, viewsets
from rest_framework.exceptions import ValidationError
from rest_framework.generics import ListAPIView, RetrieveAPIView
from rest_framework.parsers import FormParser, JSONParser, MultiPartParser
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from core.permissions import IsVendor
from orders.models import OrderItem
from reviews.models import Wishlist

from . import serializers as s
from .models import Category, Product, ProductImage, ProductReport, ProductVariant
from .pricing import buyer_pricing, with_your_price

MAX_IMAGES_PER_PRODUCT = 10
CSV_COLUMNS = [
    "title", "description", "category_slug", "price", "member_price", "stock", "sku", "visibility", "status",
    "condition", "condition_note",  # optional on import: missing = new
]
CSV_MAX_BYTES = 2 * 1024 * 1024
CSV_MAX_ROWS = 1000
ORDERING = {"-created_at": "-created_at", "price": "your_price_db", "-price": "-your_price_db", "-popularity": "-sold_count"}


def card_prefetches():
    return [
        "images",
        Prefetch("variants", queryset=ProductVariant.objects.filter(is_active=True), to_attr="active_variants"),
    ]


def buyer_context(request):
    member, discount = buyer_pricing(request.user)
    wishlist = set()
    if request.user.is_authenticated:
        wishlist = set(Wishlist.objects.filter(user=request.user).values_list("product_id", flat=True))
    return {"request": request, "member": member, "discount": discount, "wishlist_ids": wishlist}


def decimal_param(request, name):
    value = request.query_params.get(name)
    if value in (None, ""):
        return None
    try:
        return Decimal(value)
    except InvalidOperation:
        raise ValidationError({name: "Must be a number."})


# ---------------------------------------------------------------- Public
class CategoryTreeView(APIView):
    """GET categories/ — the active category tree."""

    permission_classes = [AllowAny]

    def get(self, request):
        by_parent = {}
        for cat in Category.objects.filter(is_active=True):
            by_parent.setdefault(cat.parent_id, []).append(cat)
        roots = by_parent.get(None, [])
        return Response(s.CategoryTreeSerializer(roots, many=True, context={"by_parent": by_parent}).data)


class ProductListView(ListAPIView):
    """GET products/?search=&category=&vendor=&min_price=&max_price=&min_rating=&members_only=&ordering="""

    permission_classes = [AllowAny]
    serializer_class = s.ProductCardSerializer

    def get_serializer_context(self):
        return buyer_context(self.request)

    def get_queryset(self):
        params = self.request.query_params
        member, discount = buyer_pricing(self.request.user)
        qs = Product.objects.visible_to(self.request.user).select_related("vendor")
        qs = with_your_price(qs, member, discount)

        search = (params.get("search") or "").strip()
        if search:
            for word in search.split()[:8]:
                qs = qs.filter(Q(title__icontains=word) | Q(description__icontains=word))
        category = params.get("category")
        if category:
            cat = Category.objects.filter(slug=category, is_active=True).first()
            qs = qs.filter(category_id__in=cat.descendant_ids()) if cat else qs.none()
        if params.get("vendor"):
            qs = qs.filter(vendor__slug=params["vendor"])
        min_price, max_price = decimal_param(self.request, "min_price"), decimal_param(self.request, "max_price")
        if min_price is not None:
            qs = qs.filter(your_price_db__gte=min_price)
        if max_price is not None:
            qs = qs.filter(your_price_db__lte=max_price)
        min_rating = decimal_param(self.request, "min_rating")
        if min_rating is not None:
            qs = qs.filter(rating_avg__gte=min_rating)
        if params.get("members_only") in ("true", "1") and member:
            qs = qs.filter(visibility=Product.Visibility.MEMBERS_ONLY)
        condition = params.get("condition")
        if condition:
            # "used" = any second-hand grade; or one exact grade (new, like_new, good, fair)
            if condition == "used":
                qs = qs.filter(condition__in=Product.USED_CONDITIONS)
            elif condition in Product.Condition.values:
                qs = qs.filter(condition=condition)
            else:
                raise ValidationError({"condition": f"Use one of: used, {', '.join(Product.Condition.values)}."})

        ordering = params.get("ordering", "-created_at")
        if ordering not in ORDERING:
            raise ValidationError({"ordering": f"Use one of: {', '.join(ORDERING)}."})
        return qs.order_by(ORDERING[ordering], "-id").prefetch_related(*card_prefetches())


class ProductDetailView(RetrieveAPIView):
    """GET products/{slug}/ — 404 for members-only products when the user is not a member (FR-21)."""

    permission_classes = [AllowAny]
    serializer_class = s.ProductDetailSerializer
    lookup_field = "slug"

    def get_serializer_context(self):
        return buyer_context(self.request)

    def get_queryset(self):
        return (
            Product.objects.visible_to(self.request.user)
            .select_related("vendor", "category")
            .prefetch_related(*card_prefetches())
        )


class ProductReportView(APIView):
    """POST products/{slug}/report/  {reason, details}"""

    permission_classes = [IsAuthenticated]

    def post(self, request, slug):
        product = get_object_or_404(Product.objects.visible_to(request.user), slug=slug)
        if ProductReport.objects.filter(product=product, reporter=request.user).exists():
            raise ValidationError({"detail": "You already reported this listing."})
        serializer = s.ProductReportCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        serializer.save(product=product, reporter=request.user)
        return Response(serializer.data, status=201)


# ---------------------------------------------------------------- Vendor products
class VendorProductMixin:
    permission_classes = [IsVendor]

    def vendor_products(self):
        return Product.objects.for_vendor(self.request.vendor)

    def get_product(self, pk):
        return get_object_or_404(self.vendor_products(), pk=pk)


class VendorProductViewSet(VendorProductMixin, viewsets.ModelViewSet):
    """GET/POST vendor/products/, GET/PATCH/DELETE vendor/products/{id}/ — all statuses, own products only."""

    serializer_class = s.VendorProductSerializer
    http_method_names = ["get", "post", "patch", "delete", "options"]

    def get_queryset(self):
        qs = self.vendor_products().select_related("category").prefetch_related("images", "variants")
        status_ = self.request.query_params.get("status")
        if status_:
            qs = qs.filter(status=status_)
        search = (self.request.query_params.get("search") or "").strip()
        if search:
            qs = qs.filter(Q(title__icontains=search) | Q(sku__icontains=search))
        return qs

    def get_serializer_context(self):
        return {**super().get_serializer_context(), "vendor": self.request.vendor}

    def perform_create(self, serializer):
        serializer.save(vendor=self.request.vendor)

    def destroy(self, request, *args, **kwargs):
        """Delete, or archive when the product was ever ordered (order history keeps a link to it)."""
        product = self.get_object()
        if OrderItem.objects.filter(product=product).exists():
            product.status = Product.Status.ARCHIVED
            product.save(update_fields=["status", "updated_at"])
            return Response({"detail": "This product has orders, so it was archived instead of deleted.", "status": "archived"})
        product.delete()
        return Response(status=status.HTTP_204_NO_CONTENT)


class VendorVariantViewSet(VendorProductMixin, mixins.CreateModelMixin, mixins.UpdateModelMixin,
                           mixins.DestroyModelMixin, viewsets.GenericViewSet):
    """POST vendor/products/{id}/variants/, PATCH/DELETE vendor/products/{id}/variants/{variant_id}/"""

    serializer_class = s.VendorVariantSerializer
    lookup_url_kwarg = "variant_id"

    def get_queryset(self):
        return ProductVariant.objects.filter(product=self.get_product(self.kwargs["product_id"]))

    def get_serializer_context(self):
        return {**super().get_serializer_context(), "product": self.get_product(self.kwargs["product_id"])}

    def perform_create(self, serializer):
        serializer.save(product=self.get_product(self.kwargs["product_id"]))

    def perform_destroy(self, instance):
        if OrderItem.objects.filter(variant=instance).exists():
            instance.is_active = False  # keep it for order history
            instance.save(update_fields=["is_active", "updated_at"])
        else:
            instance.delete()


class VendorImageViewSet(VendorProductMixin, mixins.CreateModelMixin, mixins.UpdateModelMixin,
                         mixins.DestroyModelMixin, viewsets.GenericViewSet):
    """POST vendor/products/{id}/images/ (multipart), PATCH/DELETE .../images/{image_id}/"""

    serializer_class = s.ImageSerializer
    lookup_url_kwarg = "image_id"
    parser_classes = [MultiPartParser, FormParser, JSONParser]

    def get_queryset(self):
        return ProductImage.objects.filter(product=self.get_product(self.kwargs["product_id"]))

    def perform_create(self, serializer):
        product = self.get_product(self.kwargs["product_id"])
        if product.images.count() >= MAX_IMAGES_PER_PRODUCT:
            raise ValidationError({"image": [f"A product can have at most {MAX_IMAGES_PER_PRODUCT} images."]})
        serializer.save(product=product)

    def get_serializer(self, *args, **kwargs):
        if self.action in ("update", "partial_update"):
            kwargs["partial"] = True
            data = kwargs.get("data")
            if data is not None:  # only the position / alt text can change; the file stays
                kwargs["data"] = {k: data[k] for k in ("position", "alt_text") if k in data}
        return super().get_serializer(*args, **kwargs)


class VendorProductImportView(APIView):
    """POST vendor/products/import/ (multipart, field `file`) -> {created, updated, errors}

    Rows with a SKU that already exists in the store update that product; other rows create new products.
    Each row is saved on its own, so one bad row does not stop the rest.
    """

    permission_classes = [IsVendor]
    parser_classes = [MultiPartParser, FormParser]

    def post(self, request):
        upload = request.FILES.get("file")
        if upload is None:
            raise ValidationError({"file": ["Upload a CSV file."]})
        if upload.size > CSV_MAX_BYTES:
            raise ValidationError({"file": ["The file is larger than 2 MB."]})
        try:
            text = upload.read().decode("utf-8-sig")
        except UnicodeDecodeError:
            raise ValidationError({"file": ["The file must be UTF-8 CSV."]})
        reader = csv.DictReader(io.StringIO(text))
        missing = {"title", "category_slug", "price", "stock"} - set(reader.fieldnames or [])
        if missing:
            raise ValidationError({"file": [f"Missing columns: {', '.join(sorted(missing))}."]})

        vendor = request.vendor
        categories = {c.slug: c.pk for c in Category.objects.filter(is_active=True)}
        created = updated = 0
        errors = []
        for index, row in enumerate(reader):
            line = index + 2  # line 1 is the header
            if index >= CSV_MAX_ROWS:
                errors.append({"row": line, "error": f"Only the first {CSV_MAX_ROWS} rows are imported."})
                break
            row = {k: (v or "").strip() for k, v in row.items() if k}
            slug = row.get("category_slug", "")
            if slug not in categories:
                errors.append({"row": line, "error": f"Unknown category '{slug}'."})
                continue
            data = {
                "title": row.get("title", ""),
                "description": row.get("description", ""),
                "category": categories[slug],
                "price": row.get("price", ""),
                "member_price": row.get("member_price") or None,
                "stock": row.get("stock", ""),
                "sku": row.get("sku", ""),
                "visibility": row.get("visibility") or Product.Visibility.PUBLIC,
                "status": row.get("status") or Product.Status.DRAFT,
                "condition": row.get("condition") or Product.Condition.NEW,
                "condition_note": row.get("condition_note", ""),
            }
            existing = Product.objects.filter(vendor=vendor, sku=data["sku"]).first() if data["sku"] else None
            serializer = s.VendorProductSerializer(existing, data=data, context={"vendor": vendor, "request": request})
            if not serializer.is_valid():
                errors.append({"row": line, "error": flatten_errors(serializer.errors)})
                continue
            try:
                with transaction.atomic():
                    serializer.save(vendor=vendor)
            except IntegrityError:
                errors.append({"row": line, "error": "Could not save this row (duplicate SKU or invalid price)."})
                continue
            if existing:
                updated += 1
            else:
                created += 1
        return Response({"created": created, "updated": updated, "errors": errors})


def flatten_errors(errors):
    parts = []
    for field, messages in errors.items():
        messages = messages if isinstance(messages, list) else [messages]
        parts.append(f"{field}: {' '.join(str(m) for m in messages)}")
    return "; ".join(parts)


class VendorProductExportView(APIView):
    """GET vendor/products/export/ -> text/csv download (same columns as the import)."""

    permission_classes = [IsVendor]

    def get(self, request):
        response = HttpResponse(content_type="text/csv; charset=utf-8")
        response["Content-Disposition"] = f'attachment; filename="{request.vendor.slug}-products.csv"'
        response.write("﻿")  # BOM so Excel opens Bangla text correctly
        writer = csv.writer(response)
        writer.writerow(CSV_COLUMNS)
        for p in Product.objects.for_vendor(request.vendor).select_related("category").order_by("id"):
            writer.writerow([
                p.title, p.description, p.category.slug, p.price, p.member_price if p.member_price is not None else "",
                p.stock, p.sku, p.visibility, p.status, p.condition, p.condition_note,
            ])
        return response
