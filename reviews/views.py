"""Product reviews (FR-38), seller reviews (FR-55), wishlist (FR-40) and review moderation (FR-39)."""
from django.shortcuts import get_object_or_404
from rest_framework import status
from rest_framework.exceptions import NotFound, PermissionDenied, ValidationError
from rest_framework.generics import ListAPIView
from rest_framework.permissions import AllowAny, IsAdminUser, IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from catalog.models import Product
from catalog.serializers import ProductCardSerializer
from catalog.views import buyer_context, card_prefetches
from core.utils import money
from orders.models import Order, OrderItem
from vendors.models import Vendor

from . import serializers as s
from .models import REVIEWABLE_STATUSES, Review, SellerReview, Wishlist

ORDERING = {"-created_at": ("-created_at",), "-rating": ("-rating", "-created_at")}


# ---------------------------------------------------------------- Product reviews
class ProductReviewsView(ListAPIView):
    """GET products/{slug}/reviews/?ordering=-created_at|-rating (public), POST (buyer of a delivered item)."""

    serializer_class = s.PublicReviewSerializer

    def get_permissions(self):
        return [IsAuthenticated()] if self.request.method == "POST" else [AllowAny()]

    def get_product(self):
        return get_object_or_404(Product.objects.visible_to(self.request.user), slug=self.kwargs["slug"])

    def get_queryset(self):
        ordering = self.request.query_params.get("ordering", "-created_at")
        if ordering not in ORDERING:
            raise ValidationError({"ordering": f"Use one of: {', '.join(ORDERING)}."})
        return Review.objects.filter(product=self.get_product(), is_hidden=False).select_related("customer").order_by(*ORDERING[ordering])

    def post(self, request, slug):
        product = self.get_product()
        data = s.ReviewCreateSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        data = data.validated_data
        item = OrderItem.objects.select_related("vendor_order__order").filter(pk=data["order_item_id"]).first()
        if item is None or item.product_id != product.pk or item.vendor_order.order.customer_id != request.user.pk:
            raise PermissionDenied("You can only review products you bought.")
        if item.vendor_order.status not in REVIEWABLE_STATUSES:
            raise PermissionDenied("You can review a product after it is delivered.")
        if Review.objects.filter(order_item=item).exists():
            raise ValidationError({"detail": "You already reviewed this item."})
        review = Review.objects.create(
            product=product, customer=request.user, order_item=item, rating=data["rating"], text=data["text"]
        )
        return Response(s.PublicReviewSerializer(review).data, status=status.HTTP_201_CREATED)


class MyReviewView(APIView):
    """PATCH / DELETE reviews/{id}/ — own reviews only."""

    permission_classes = [IsAuthenticated]

    def get_review(self, request, pk):
        return get_object_or_404(Review, pk=pk, customer=request.user)

    def patch(self, request, pk):
        review = self.get_review(request, pk)
        data = s.ReviewUpdateSerializer(review, data=request.data, partial=True)
        data.is_valid(raise_exception=True)
        data.save()
        return Response(s.MyReviewSerializer(review).data)

    def delete(self, request, pk):
        self.get_review(request, pk).delete()
        return Response(status=status.HTTP_204_NO_CONTENT)


# ---------------------------------------------------------------- Seller reviews
class StoreReviewsView(ListAPIView):
    """GET stores/{slug}/reviews/ -> {rating_avg, count, next, previous, results}"""

    permission_classes = [AllowAny]
    serializer_class = s.PublicSellerReviewSerializer

    def get_queryset(self):
        self.vendor = get_object_or_404(Vendor, slug=self.kwargs["slug"], status=Vendor.Status.APPROVED)
        return SellerReview.objects.filter(vendor=self.vendor, is_hidden=False).select_related("customer")

    def list(self, request, *args, **kwargs):
        response = super().list(request, *args, **kwargs)
        response.data = {"rating_avg": money(self.vendor.rating_avg), **response.data}
        return response


class SellerReviewCreateView(APIView):
    """POST orders/{number}/seller-review/  {vendor_order_id, rating, text} — once per vendor order, after delivery."""

    permission_classes = [IsAuthenticated]

    def post(self, request, number):
        order = get_object_or_404(Order, number=number, customer=request.user)
        data = s.SellerReviewCreateSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        data = data.validated_data
        part = order.vendor_orders.filter(pk=data["vendor_order_id"]).first()
        if part is None:
            raise ValidationError({"vendor_order_id": ["This part is not in the order."]})
        if part.status not in REVIEWABLE_STATUSES:
            raise PermissionDenied("You can review the seller after delivery.")
        if SellerReview.objects.filter(vendor_order=part).exists():
            raise ValidationError({"detail": "You already reviewed this seller for this order."})
        review = SellerReview.objects.create(
            vendor_order=part, vendor=part.vendor, customer=request.user, rating=data["rating"], text=data["text"]
        )
        return Response(s.PublicSellerReviewSerializer(review).data, status=status.HTTP_201_CREATED)


# ---------------------------------------------------------------- Wishlist
class WishlistView(APIView):
    """GET wishlist/ (product cards), POST wishlist/ {product_id}"""

    permission_classes = [IsAuthenticated]

    def get(self, request):
        # Products the user can no longer see (hidden, members-only after the membership ended) are left out.
        ids = Wishlist.objects.filter(user=request.user).values_list("product_id", flat=True)
        products = (
            Product.objects.visible_to(request.user).filter(pk__in=ids)
            .select_related("vendor").prefetch_related(*card_prefetches())
        )
        order = {pid: i for i, pid in enumerate(ids)}
        products = sorted(products, key=lambda p: order.get(p.pk, 0))
        return Response(ProductCardSerializer(products, many=True, context=buyer_context(request)).data)

    def post(self, request):
        data = s.WishlistAddSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        product = Product.objects.visible_to(request.user).filter(pk=data.validated_data["product_id"]).first()
        if product is None:
            raise NotFound("Product not found.")
        _, created = Wishlist.objects.get_or_create(user=request.user, product=product)
        return Response({"product_id": product.pk, "in_wishlist": True}, status=201 if created else 200)


class WishlistItemView(APIView):
    """DELETE wishlist/{product_id}/"""

    permission_classes = [IsAuthenticated]

    def delete(self, request, product_id):
        Wishlist.objects.filter(user=request.user, product_id=product_id).delete()
        return Response(status=status.HTTP_204_NO_CONTENT)


# ---------------------------------------------------------------- Admin moderation
class AdminHideView(APIView):
    """PATCH admin/reviews/{id}/ and admin/seller-reviews/{id}/  {is_hidden, hidden_reason}"""

    permission_classes = [IsAdminUser]
    model = None  # set in urls.py

    def patch(self, request, pk):
        review = get_object_or_404(self.model, pk=pk)
        data = s.AdminHideSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        review.is_hidden = data.validated_data["is_hidden"]
        review.hidden_reason = data.validated_data["hidden_reason"] if review.is_hidden else ""
        review.save(update_fields=["is_hidden", "hidden_reason", "updated_at"])  # signal updates the cached rating
        return Response({"id": review.id, "rating": review.rating, "text": review.text,
                         "is_hidden": review.is_hidden, "hidden_reason": review.hidden_reason})
