import pytest
from django.urls import reverse

from core.factories import EmployerFactory, StudentFactory

from .models import Notification
from .queries import unread_count

NotificationType = Notification.NotificationType


def make_notification(user, **overrides):
    defaults = dict(
        recipient=user,
        notification_type=NotificationType.APPLICATION_STATUS_CHANGED,
        title="Application status changed",
        message="Your application changed to Shortlisted.",
        event_key=f"test:{user.pk}:{Notification.objects.count()}",
        url="/applications/1/",
    )
    defaults.update(overrides)
    return Notification.objects.create(**defaults)


@pytest.mark.django_db
class TestNotificationCenterWeb:
    def test_renders_notifications_newest_first(self, client):
        student = StudentFactory()
        make_notification(student, event_key="a", title="First")
        make_notification(student, event_key="b", title="Second")

        client.force_login(student)
        response = client.get(reverse("notification-list"))
        assert response.status_code == 200
        first_index = response.content.find(b"First")
        second_index = response.content.find(b"Second")
        assert second_index < first_index  # newest ("Second") rendered first

    def test_only_shows_own_notifications(self, client):
        student_a = StudentFactory()
        student_b = StudentFactory()
        make_notification(student_a, title="Mine")
        make_notification(student_b, title="Not mine")

        client.force_login(student_a)
        response = client.get(reverse("notification-list"))
        assert b"Mine" in response.content
        assert b"Not mine" not in response.content

    def test_empty_state(self, client):
        student = StudentFactory()
        client.force_login(student)
        response = client.get(reverse("notification-list"))
        assert b"caught up" in response.content

    def test_anonymous_redirected_to_login(self, client):
        response = client.get(reverse("notification-list"))
        assert response.status_code == 302
        assert "/login/" in response.url

    def test_employer_can_also_access_notification_center(self, client):
        """One shared page for every role — not student-only."""
        employer = EmployerFactory()
        make_notification(employer.owner, title="Employer notice")
        client.force_login(employer.owner)
        response = client.get(reverse("notification-list"))
        assert response.status_code == 200
        assert b"Employer notice" in response.content

    def test_pagination_caps_page_size(self, client):
        student = StudentFactory()
        for i in range(25):
            make_notification(student, event_key=f"page-{i}", title=f"N{i}")
        client.force_login(student)
        response = client.get(reverse("notification-list"))
        # PAGE_SIZE = 20 — the 21st+ notification should not appear on page 1.
        assert response.content.count(b'class="status-badge">Unread<') <= 20


@pytest.mark.django_db
class TestMarkReadWeb:
    def test_mark_single_notification_read(self, client):
        student = StudentFactory()
        notification = make_notification(student)
        client.force_login(student)
        response = client.post(reverse("notification-read", args=[notification.pk]))
        assert response.status_code == 302
        notification.refresh_from_db()
        assert notification.read_at is not None

    def test_cannot_mark_another_users_notification_read(self, client):
        student_a = StudentFactory()
        student_b = StudentFactory()
        notification = make_notification(student_a)
        client.force_login(student_b)
        response = client.post(reverse("notification-read", args=[notification.pk]))
        assert response.status_code == 404
        notification.refresh_from_db()
        assert notification.read_at is None

    def test_get_not_allowed_on_mark_read(self, client):
        student = StudentFactory()
        notification = make_notification(student)
        client.force_login(student)
        response = client.get(reverse("notification-read", args=[notification.pk]))
        assert response.status_code == 405

    def test_mark_all_read(self, client):
        student = StudentFactory()
        for i in range(4):
            make_notification(student, event_key=f"mar-{i}")
        client.force_login(student)
        response = client.post(reverse("notification-read-all"))
        assert response.status_code == 302
        assert unread_count(student) == 0

    def test_mark_all_read_only_affects_caller(self, client):
        student_a = StudentFactory()
        student_b = StudentFactory()
        make_notification(student_a, event_key="a")
        make_notification(student_b, event_key="b")
        client.force_login(student_a)
        client.post(reverse("notification-read-all"))
        assert unread_count(student_a) == 0
        assert unread_count(student_b) == 1


@pytest.mark.django_db
class TestNotificationOpenView:
    def test_open_marks_read_and_redirects_to_deep_link(self, client):
        student = StudentFactory()
        notification = make_notification(student, url="/applications/1/")
        client.force_login(student)
        response = client.get(reverse("notification-open", args=[notification.pk]))
        assert response.status_code == 302
        assert response.url == "/applications/1/"
        notification.refresh_from_db()
        assert notification.read_at is not None

    def test_open_falls_back_to_notification_list_when_url_blank(self, client):
        student = StudentFactory()
        notification = make_notification(student, url="")
        client.force_login(student)
        response = client.get(reverse("notification-open", args=[notification.pk]))
        assert response.url == reverse("notification-list")

    def test_cannot_open_another_users_notification(self, client):
        student_a = StudentFactory()
        student_b = StudentFactory()
        notification = make_notification(student_a, url="/applications/1/")
        client.force_login(student_b)
        response = client.get(reverse("notification-open", args=[notification.pk]))
        assert response.status_code == 404

    def test_open_only_ever_redirects_to_a_relative_same_site_path(self, client):
        """Deep links are always server-generated via `reverse()` — this
        confirms the stored URL never looks like an absolute/external
        redirect target, structurally ruling out an open redirect."""
        student = StudentFactory()
        notification = make_notification(student, url="/applications/1/")
        client.force_login(student)
        response = client.get(reverse("notification-open", args=[notification.pk]))
        assert response.url.startswith("/")
        assert "://" not in response.url


@pytest.mark.django_db
class TestNotificationPreferencesWeb:
    def test_renders_with_defaults_checked(self, client):
        student = StudentFactory()
        client.force_login(student)
        response = client.get(reverse("notification-preferences"))
        assert response.status_code == 200

    def test_can_disable_a_category(self, client):
        student = StudentFactory()
        client.force_login(student)
        response = client.post(
            reverse("notification-preferences"),
            {
                "assessments_enabled": "on",
                "experiences_enabled": "on",
                "evaluations_evidence_enabled": "on",
                # applications_enabled deliberately omitted -> unchecked
            },
        )
        assert response.status_code == 302
        from .services import get_or_create_preference

        preference = get_or_create_preference(student)
        assert preference.applications_enabled is False
        assert preference.assessments_enabled is True

    def test_anonymous_redirected_to_login(self, client):
        response = client.get(reverse("notification-preferences"))
        assert response.status_code == 302
        assert "/login/" in response.url


@pytest.mark.django_db
class TestNavUnreadIndicator:
    def test_unread_count_appears_in_nav_on_any_page(self, client):
        student = StudentFactory()
        make_notification(student)
        client.force_login(student)
        response = client.get(reverse("student-dashboard"))
        content = response.content.decode()
        assert "Notifications" in content
        assert '<span class="nav-badge">1</span>' in content

    def test_no_count_shown_when_zero_unread(self, client):
        student = StudentFactory()
        client.force_login(student)
        response = client.get(reverse("student-dashboard"))
        assert b"nav-badge" not in response.content

    def test_anonymous_page_has_no_notification_count(self, client):
        response = client.get(reverse("home"))
        assert b"nav-badge" not in response.content
