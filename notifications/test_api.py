import pytest
from django.urls import reverse
from rest_framework import status
from rest_framework.test import APIClient

from core.factories import EmployerFactory, StudentFactory

from .models import Notification
from .queries import unread_count

NotificationType = Notification.NotificationType


def authed_client(user):
    client = APIClient()
    client.force_authenticate(user=user)
    return client


def make_notification(user, **overrides):
    defaults = dict(
        recipient=user,
        notification_type=NotificationType.APPLICATION_STATUS_CHANGED,
        title="Title",
        message="Message",
        event_key=f"test:{user.pk}:{Notification.objects.count()}",
        url="/applications/1/",
    )
    defaults.update(overrides)
    return Notification.objects.create(**defaults)


@pytest.mark.django_db
class TestNotificationListAPI:
    def test_lists_only_own_notifications(self):
        student_a = StudentFactory()
        student_b = StudentFactory()
        make_notification(student_a)
        make_notification(student_b)

        client = authed_client(student_a)
        response = client.get(reverse("api-notification-list"))
        assert response.status_code == status.HTTP_200_OK
        assert response.data["count"] == 1

    def test_anonymous_cannot_list(self):
        response = APIClient().get(reverse("api-notification-list"))
        assert response.status_code == status.HTTP_401_UNAUTHORIZED

    def test_unread_filter(self):
        student = StudentFactory()
        make_notification(student, event_key="a")
        read_one = make_notification(student, event_key="b")
        from .queries import mark_read

        mark_read(read_one)

        client = authed_client(student)
        response = client.get(reverse("api-notification-list"), {"unread": "true"})
        assert response.data["count"] == 1

    def test_type_filter(self):
        student = StudentFactory()
        make_notification(
            student, event_key="a", notification_type=NotificationType.NEW_APPLICATION
        )
        make_notification(
            student, event_key="b", notification_type=NotificationType.APPLICATION_STATUS_CHANGED
        )
        client = authed_client(student)
        response = client.get(
            reverse("api-notification-list"), {"type": NotificationType.NEW_APPLICATION}
        )
        assert response.data["count"] == 1

    def test_ordered_newest_first(self):
        student = StudentFactory()
        for i in range(3):
            make_notification(student, event_key=f"order-{i}", title=f"N{i}")
        client = authed_client(student)
        response = client.get(reverse("api-notification-list"))
        titles = [item["title"] for item in response.data["results"]]
        assert titles == ["N2", "N1", "N0"]

    def test_pagination_default_and_max_page_size(self):
        student = StudentFactory()
        for i in range(60):
            make_notification(student, event_key=f"page-{i}")
        client = authed_client(student)

        default_response = client.get(reverse("api-notification-list"))
        assert len(default_response.data["results"]) == 20

        huge_response = client.get(reverse("api-notification-list"), {"page_size": 100000})
        assert len(huge_response.data["results"]) == 50  # capped, never unbounded

    def test_response_shape_excludes_internal_fields(self):
        student = StudentFactory()
        make_notification(student, event_key="shape", actor=EmployerFactory().owner)
        client = authed_client(student)
        response = client.get(reverse("api-notification-list"))
        item = response.data["results"][0]
        assert set(item.keys()) == {
            "id",
            "notification_type",
            "title",
            "message",
            "is_read",
            "created_at",
            "url",
            "actor",
        }
        assert item["actor"] is None


@pytest.mark.django_db
class TestUnreadCountAPI:
    def test_returns_efficient_count(self):
        student = StudentFactory()
        for i in range(5):
            make_notification(student, event_key=f"uc-{i}")
        client = authed_client(student)
        response = client.get(reverse("api-notification-unread-count"))
        assert response.status_code == status.HTTP_200_OK
        assert response.data["unread_count"] == 5

    def test_anonymous_cannot_fetch_unread_count(self):
        response = APIClient().get(reverse("api-notification-unread-count"))
        assert response.status_code == status.HTTP_401_UNAUTHORIZED


@pytest.mark.django_db
class TestMarkReadAPI:
    def test_marks_own_notification_read(self):
        student = StudentFactory()
        notification = make_notification(student)
        client = authed_client(student)
        response = client.post(reverse("api-notification-read", args=[notification.pk]))
        assert response.status_code == status.HTTP_200_OK
        assert response.data["is_read"] is True
        notification.refresh_from_db()
        assert notification.read_at is not None

    def test_cannot_mark_another_students_notification_read(self):
        student_a = StudentFactory()
        student_b = StudentFactory()
        notification = make_notification(student_a)
        client = authed_client(student_b)
        response = client.post(reverse("api-notification-read", args=[notification.pk]))
        assert response.status_code == status.HTTP_404_NOT_FOUND
        notification.refresh_from_db()
        assert notification.read_at is None

    def test_cannot_mark_another_employers_notification_read(self):
        employer_a = EmployerFactory()
        employer_b = EmployerFactory()
        notification = make_notification(employer_a.owner)
        client = authed_client(employer_b.owner)
        response = client.post(reverse("api-notification-read", args=[notification.pk]))
        assert response.status_code == status.HTTP_404_NOT_FOUND

    def test_anonymous_cannot_mark_read(self):
        student = StudentFactory()
        notification = make_notification(student)
        response = APIClient().post(reverse("api-notification-read", args=[notification.pk]))
        assert response.status_code == status.HTTP_401_UNAUTHORIZED

    def test_marking_already_read_is_idempotent(self):
        student = StudentFactory()
        notification = make_notification(student)
        client = authed_client(student)
        client.post(reverse("api-notification-read", args=[notification.pk]))
        notification.refresh_from_db()
        first_read_at = notification.read_at

        client.post(reverse("api-notification-read", args=[notification.pk]))
        notification.refresh_from_db()
        assert notification.read_at == first_read_at


@pytest.mark.django_db
class TestMarkAllReadAPI:
    def test_marks_only_the_callers_own_notifications(self):
        student_a = StudentFactory()
        student_b = StudentFactory()
        for i in range(3):
            make_notification(student_a, event_key=f"a-{i}")
        for i in range(2):
            make_notification(student_b, event_key=f"b-{i}")

        client = authed_client(student_a)
        response = client.post(reverse("api-notification-read-all"))
        assert response.status_code == status.HTTP_200_OK
        assert response.data["marked_read"] == 3
        assert unread_count(student_a) == 0
        assert unread_count(student_b) == 2

    def test_anonymous_cannot_mark_all_read(self):
        response = APIClient().post(reverse("api-notification-read-all"))
        assert response.status_code == status.HTTP_401_UNAUTHORIZED


@pytest.mark.django_db
class TestNoIDEnumerationLeak:
    def test_wrong_owner_gets_404_not_403_never_confirming_existence(self):
        """Same 'never confirm existence' convention as every other
        ownership-scoped endpoint in this codebase."""
        student_a = StudentFactory()
        student_b = StudentFactory()
        notification = make_notification(student_a)
        client = authed_client(student_b)
        response = client.post(reverse("api-notification-read", args=[notification.pk]))
        assert response.status_code == status.HTTP_404_NOT_FOUND

    def test_nonexistent_id_also_404s_identically(self):
        student = StudentFactory()
        client = authed_client(student)
        response = client.post(reverse("api-notification-read", args=[999999]))
        assert response.status_code == status.HTTP_404_NOT_FOUND
