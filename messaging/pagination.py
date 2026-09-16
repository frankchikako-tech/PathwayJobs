from rest_framework.pagination import PageNumberPagination


class ConversationPagination(PageNumberPagination):
    page_size = 20
    page_size_query_param = "page_size"
    max_page_size = 50


class MessagePagination(PageNumberPagination):
    """Pages backwards from the most recent message (Section 20's
    "prefer newest-first API pagination") — page 1 is the newest 30
    messages, page 2 the next-older 30, and so on. Each page's own
    contents still come back newest-first from the queryset; the web view
    reverses one fetched page into chronological order before rendering
    (see web_views.py) rather than this pagination class doing it, since
    an API client may legitimately want newest-first too."""

    page_size = 30
    page_size_query_param = "page_size"
    max_page_size = 50
