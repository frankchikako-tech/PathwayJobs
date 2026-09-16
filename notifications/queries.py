"""Read-side query helpers — kept separate from services.py (the write
side), the same split this codebase already uses elsewhere (e.g.
students/queries.py vs students/web_views.py's mutations). Every function
here is a single, bounded database operation — never a Python loop over
a queryset — so behavior stays flat as notification volume grows into the
thousands per user this project is designed for (see ARCHITECTURE.md's
"Notifications" for the full scale rationale).
"""

from django.utils import timezone

from .models import Notification


def notifications_for(user, unread_only=False, notification_type=None):
    queryset = Notification.objects.filter(recipient=user)
    if unread_only:
        queryset = queryset.filter(read_at__isnull=True)
    if notification_type:
        queryset = queryset.filter(notification_type=notification_type)
    return queryset


def unread_count(user):
    """One `COUNT` query, using the partial unread index
    (`notif_recipient_unread_idx`) — never a full fetch-and-len() over
    the recipient's notifications."""
    return Notification.objects.filter(recipient=user, read_at__isnull=True).count()


def mark_read(notification):
    if notification.read_at is None:
        notification.read_at = timezone.now()
        notification.save(update_fields=["read_at"])
    return notification


def mark_all_read(user):
    """One bulk `UPDATE ... WHERE recipient_id = ? AND read_at IS NULL` —
    never a Python loop calling `.save()` per row, regardless of how many
    thousand unread rows exist. Returns the number of rows actually
    updated."""
    return Notification.objects.filter(recipient=user, read_at__isnull=True).update(
        read_at=timezone.now()
    )
