"""Query-shape and scale tests — the core promise of Phase 3.3's
architecture (bounded queries regardless of notification volume). See
ARCHITECTURE.md's "Notifications" for why these specific query counts
were chosen.
"""

import uuid

import pytest
from django.utils import timezone

from core.factories import StudentFactory

from .models import Notification
from .queries import mark_all_read, notifications_for, unread_count

NotificationType = Notification.NotificationType


def make_notifications(user, count, unread=True, notification_type=None):
    """Each call uses a fresh random prefix for `event_key` so multiple
    calls for the same user (a common pattern in these tests: some read,
    some unread, some of a different type) never collide on the real
    `(recipient, event_key)` uniqueness constraint the production code
    relies on for idempotency."""
    notification_type = notification_type or NotificationType.APPLICATION_STATUS_CHANGED
    prefix = uuid.uuid4().hex
    Notification.objects.bulk_create(
        [
            Notification(
                recipient=user,
                notification_type=notification_type,
                title=f"Notification {i}",
                message=f"Message {i}",
                event_key=f"scale-test:{prefix}:{i}",
                read_at=None if unread else timezone.now(),
            )
            for i in range(count)
        ]
    )


@pytest.mark.django_db
class TestUnreadCount:
    def test_unread_count_is_correct(self):
        student = StudentFactory()
        make_notifications(student, 5, unread=True)
        make_notifications(student, 3, unread=False)
        assert unread_count(student) == 5

    def test_unread_count_scoped_to_recipient(self):
        student_a = StudentFactory()
        student_b = StudentFactory()
        make_notifications(student_a, 5, unread=True)
        make_notifications(student_b, 2, unread=True)
        assert unread_count(student_a) == 5
        assert unread_count(student_b) == 2

    def test_unread_count_is_a_single_query(self, django_assert_num_queries):
        student = StudentFactory()
        make_notifications(student, 50, unread=True)
        with django_assert_num_queries(1):
            unread_count(student)


@pytest.mark.django_db
class TestMarkAllRead:
    def test_marks_only_unread_rows_for_that_user(self):
        student_a = StudentFactory()
        student_b = StudentFactory()
        make_notifications(student_a, 10, unread=True)
        make_notifications(student_b, 4, unread=True)

        updated = mark_all_read(student_a)

        assert updated == 10
        assert unread_count(student_a) == 0
        assert unread_count(student_b) == 4

    def test_mark_all_read_is_a_single_query(self, django_assert_num_queries):
        student = StudentFactory()
        make_notifications(student, 1000, unread=True)
        with django_assert_num_queries(1):
            mark_all_read(student)
        assert unread_count(student) == 0

    def test_mark_all_read_on_already_all_read_is_a_safe_no_op(self):
        student = StudentFactory()
        make_notifications(student, 5, unread=False)
        assert mark_all_read(student) == 0


@pytest.mark.django_db
class TestNotificationListScale:
    def test_list_query_count_does_not_scale_with_notification_count(
        self, django_assert_max_num_queries
    ):
        student = StudentFactory()
        make_notifications(student, 1000, unread=True)
        with django_assert_max_num_queries(3):
            list(notifications_for(student)[:20])

    def test_ordering_is_newest_first_at_any_volume(self):
        student = StudentFactory()
        make_notifications(student, 100, unread=True)
        results = list(notifications_for(student)[:10])
        ids = [n.pk for n in results]
        assert ids == sorted(ids, reverse=True)

    def test_unread_filter_uses_the_partial_index_shape_correctly(self):
        student = StudentFactory()
        make_notifications(student, 30, unread=True)
        make_notifications(
            student, 20, unread=False, notification_type=NotificationType.NEW_APPLICATION
        )
        unread_qs = notifications_for(student, unread_only=True)
        assert unread_qs.count() == 30
        assert all(n.read_at is None for n in unread_qs)

    def test_type_filter(self):
        student = StudentFactory()
        make_notifications(
            student, 5, notification_type=NotificationType.APPLICATION_STATUS_CHANGED
        )
        make_notifications(student, 3, notification_type=NotificationType.NEW_APPLICATION)
        filtered = notifications_for(student, notification_type=NotificationType.NEW_APPLICATION)
        assert filtered.count() == 3
