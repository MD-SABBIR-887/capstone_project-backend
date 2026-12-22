"""POST chat/ — the shop chatbot (backend/api.md "ai")."""
from rest_framework import status
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.throttling import ScopedRateThrottle
from rest_framework.views import APIView

from . import services
from .serializers import ChatRequestSerializer, product_cards


class ChatView(APIView):
    """Guests and logged-in users can chat. Limited to CHAT_RATE (default 20/hour) per user, or per IP for guests."""

    permission_classes = [AllowAny]
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "chat"

    def post(self, request):
        data = ChatRequestSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        user = request.user if request.user.is_authenticated else None
        try:
            reply, product_ids = services.chat(user, data.validated_data["message"], data.validated_data["history"])
        except services.ChatUnavailable:
            return Response({"reply": services.UNAVAILABLE, "products": []}, status=status.HTTP_503_SERVICE_UNAVAILABLE)
        return Response({"reply": reply, "products": product_cards(product_ids, user, request)})
