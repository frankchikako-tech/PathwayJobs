from rest_framework.pagination import PageNumberPagination


class StaffQueuePagination(PageNumberPagination):
    """Same shape as notifications.pagination.NotificationPagination — a
    client may ask for a bigger page, never an unbounded one."""

    page_size = 25
    page_size_query_param = "page_size"
    max_page_size = 100
