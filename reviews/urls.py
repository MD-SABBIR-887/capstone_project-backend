from django.urls import path

from . import views
from .models import Review, SellerReview

urlpatterns = [
    path("products/<slug:slug>/reviews/", views.ProductReviewsView.as_view(), name="product-reviews"),
    path("reviews/<int:pk>/", views.MyReviewView.as_view(), name="review-detail"),
    path("stores/<slug:slug>/reviews/", views.StoreReviewsView.as_view(), name="store-reviews"),
    path("orders/<str:number>/seller-review/", views.SellerReviewCreateView.as_view(), name="seller-review-create"),
    path("wishlist/", views.WishlistView.as_view(), name="wishlist"),
    path("wishlist/<int:product_id>/", views.WishlistItemView.as_view(), name="wishlist-item"),
    path("admin/reviews/<int:pk>/", views.AdminHideView.as_view(model=Review), name="admin-review"),
    path("admin/seller-reviews/<int:pk>/", views.AdminHideView.as_view(model=SellerReview), name="admin-seller-review"),
]
