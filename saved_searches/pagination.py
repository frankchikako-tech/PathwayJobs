from rest_framework.pagination import PageNumberPagination


class SavedSearchPagination(PageNumberPagination):
    """Same shape as notifications.pagination.NotificationPagination —
    generous given the hard MAX_SEARCHES_PER_OWNER cap makes a truly
    large page moot anyway, but still never unbounded."""

    page_size = 20
    page_size_query_param = "page_size"
    max_page_size = 50
