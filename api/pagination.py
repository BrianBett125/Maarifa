from rest_framework.pagination import CursorPagination


class ApiCursorPagination(CursorPagination):
    page_size = 50
    page_size_query_param = "page_size"
    max_page_size = 100
    ordering = "-pk"


class SearchCursorPagination(ApiCursorPagination):
    ordering = ("-score", "-updated_at", "pk")


class DueReviewCursorPagination(ApiCursorPagination):
    ordering = ("due_at", "pk")
