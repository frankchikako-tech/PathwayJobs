from rest_framework.pagination import PageNumberPagination


class NotificationPagination(PageNumberPagination):
    """A client may ask for a bigger page via `?page_size=`, but never an
    unbounded one — `max_page_size` is the hard server-side ceiling the
    Phase 3.3 brief requires ("never allow a client to request an
    unlimited notification page"), enforced by DRF itself, not a
    convention callers have to remember to respect."""

    page_size = 20
    page_size_query_param = "page_size"
    max_page_size = 50
