"""Cart for guests (X-Cart-Token header) and logged-in users (backend/api.md "cart").

Every response is the full cart with server-calculated prices (FR-23).
"""
from django.shortcuts import get_object_or_404
from rest_framework import status
from rest_framework.exceptions import NotFound, ValidationError
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from catalog.models import Product

from .models import MAX_QUANTITY_PER_ITEM, Cart, CartItem
from .serializers import AddItemSerializer, MergeSerializer, QuantitySerializer
from .services import cart_payload, resolve_cart


class CartView(APIView):
    """GET cart/ (optional ?zone=inside_dhaka|sub_dhaka|outside_dhaka for the shipping estimate), DELETE cart/"""

    permission_classes = [AllowAny]

    def get(self, request):
        cart = resolve_cart(request)
        return Response(cart_payload(cart, request))

    def delete(self, request):
        cart = resolve_cart(request, create=False)
        if cart:
            cart.clear()
        return Response(status=status.HTTP_204_NO_CONTENT)


class CartItemsView(APIView):
    """POST cart/items/  {product_id, variant_id, quantity}"""

    permission_classes = [AllowAny]

    def post(self, request):
        data = AddItemSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        data = data.validated_data
        # Members-only products give 404 to non-members, like the product page (FR-21).
        product = Product.objects.visible_to(request.user).filter(pk=data["product_id"]).first()
        if product is None:
            raise NotFound("Product not found.")
        variants = product.variants.filter(is_active=True)
        variant = None
        if data.get("variant_id"):
            variant = variants.filter(pk=data["variant_id"]).first()
            if variant is None:
                raise ValidationError({"variant_id": ["This option is not available for the product."]})
        elif variants.exists():
            raise ValidationError({"variant_id": ["Choose an option (for example a size)."]})

        cart = resolve_cart(request)
        in_cart = cart.items.filter(product=product, variant=variant).first()
        wanted = min((in_cart.quantity if in_cart else 0) + data["quantity"], MAX_QUANTITY_PER_ITEM)
        available = variant.stock if variant else product.stock
        if wanted > available:
            raise ValidationError({"quantity": [f"Only {available} left in stock."]})
        cart.add(product, variant, data["quantity"])
        return Response(cart_payload(cart, request), status=status.HTTP_201_CREATED)


class CartItemDetailView(APIView):
    """PATCH cart/items/{id}/  {quantity} (0 removes), DELETE cart/items/{id}/"""

    permission_classes = [AllowAny]

    def get_item(self, request, pk):
        cart = resolve_cart(request, create=False)
        if cart is None:
            raise NotFound("Item not found.")
        return cart, get_object_or_404(CartItem.objects.select_related("product", "variant"), pk=pk, cart=cart)

    def patch(self, request, pk):
        cart, item = self.get_item(request, pk)
        data = QuantitySerializer(data=request.data)
        data.is_valid(raise_exception=True)
        quantity = data.validated_data["quantity"]
        if quantity == 0:
            item.delete()
        else:
            available = item.available_stock
            if quantity > available:
                raise ValidationError({"quantity": [f"Only {available} left in stock."]})
            item.quantity = quantity
            item.save(update_fields=["quantity", "updated_at"])
        return Response(cart_payload(cart, request))

    def delete(self, request, pk):
        cart, item = self.get_item(request, pk)
        item.delete()
        return Response(cart_payload(cart, request))


class CartMergeView(APIView):
    """POST cart/merge/  {cart_token} — move the guest cart into the user's cart after login."""

    permission_classes = [IsAuthenticated]

    def post(self, request):
        data = MergeSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        cart = resolve_cart(request)
        guest = Cart.objects.filter(token=data.validated_data["cart_token"], user__isnull=True).first()
        if guest:
            cart.merge_from(guest)
        return Response(cart_payload(cart, request))
