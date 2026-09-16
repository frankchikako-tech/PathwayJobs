from rest_framework.pagination import PageNumberPagination


class EngagementPagination(PageNumberPagination):
    """Same shape as notifications.pagination.NotificationPagination — a
    client may ask for a bigger page, never an unbounded one."""

    page_size = 20
    page_size_query_param = "page_size"
    max_page_size = 50
