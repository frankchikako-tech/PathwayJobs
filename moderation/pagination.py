from rest_framework.pagination import PageNumberPagination


class ModerationQueuePagination(PageNumberPagination):
    """Same shape as operations.pagination.StaffQueuePagination — never
    an unbounded page, regardless of how large the report table grows."""

    page_size = 25
    page_size_query_param = "page_size"
    max_page_size = 100


class MyReportsPagination(PageNumberPagination):
    page_size = 20
    page_size_query_param = "page_size"
    max_page_size = 50
