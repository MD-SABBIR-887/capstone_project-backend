from rest_framework.pagination import PageNumberPagination


class StandardPagination(PageNumberPagination):
    """?page=2&page_size=20 -> {count, next, previous, results} (backend/api.md conventions)."""

    page_size = 20
    page_size_query_param = "page_size"
    max_page_size = 100
