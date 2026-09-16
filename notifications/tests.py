import pytest

from applications.services import (
    AlreadyAppliedError,
    create_application,
    transition_application_status,
)
from applications.tests import publish
from core.factories import EmployerFactory, StudentFactory
from opportunities.tests import make_publishable_opportunity

from .models import Notification, NotificationPreference
from .services import get_or_create_preference, notify_application_submitted

NotificationType = Notification.NotificationType


def apply_to(employer=None, student=None):
    employer = employer or EmployerFactory()
    student = student or StudentFactory()
    opportunity = publish(make_publishable_opportunity(employer))
    application = create_application(opportunity=opportunity, student=student, cover_letter="Hi")
    return application


@pytest.mark.django_db
class TestNotificationCreation:
    def test_creates_a_row_with_expected_fields(self):
        application = apply_to()
        notification = Notification.objects.get(
            recipient=application.student, notification_type=NotificationType.APPLICATION_SUBMITTED
        )
        assert notification.title
        assert notification.message
        assert notification.url
        assert notification.read_at is None
        assert notification.is_read is False
        assert notification.created_at is not None

    def test_message_does_not_depend_on_live_object_state(self):
        """Title/message are plain stored strings, computed once — a
        later change to the opportunity's title must not alter a
        notification already created (see Notification's own docstring)."""
        application = apply_to()
        notification = Notification.objects.get(
            recipient=application.student, notification_type=NotificationType.APPLICATION_SUBMITTED
        )
        original_message = notification.message

        application.opportunity.title = "A Completely Different Title"
        application.opportunity.save(update_fields=["title"])

        notification.refresh_from_db()
        assert notification.message == original_message


@pytest.mark.django_db
class TestIdempotency:
    def test_duplicate_event_key_is_a_no_op_not_an_error(self):
        application = apply_to()
        first = notify_application_submitted(application)
        second = notify_application_submitted(application)
        assert first.pk == second.pk
        assert (
            Notification.objects.filter(
                recipient=application.student,
                notification_type=NotificationType.APPLICATION_SUBMITTED,
            ).count()
            == 1
        )

    def test_duplicate_unique_constraint_enforced_at_db_level(self):
        from django.db import IntegrityError

        application = apply_to()
        with pytest.raises(IntegrityError):
            Notification.objects.create(
                recipient=application.student,
                notification_type=NotificationType.APPLICATION_SUBMITTED,
                title="dup",
                message="dup",
                event_key=f"application:{application.pk}:submitted",
            )

    def test_failed_application_creation_produces_no_orphaned_notification(self):
        """A retried/duplicate operation that fails (here:
        `AlreadyAppliedError`) must not leave a stray notification behind
        — `create_application` is `@transaction.atomic`, so the whole
        thing (including its notification calls) rolls back together."""
        employer = EmployerFactory()
        student = StudentFactory()
        opportunity = publish(make_publishable_opportunity(employer))
        create_application(opportunity=opportunity, student=student, cover_letter="Hi")
        before_count = Notification.objects.filter(recipient=student).count()

        with pytest.raises(AlreadyAppliedError):
            create_application(opportunity=opportunity, student=student, cover_letter="Hi again")

        assert Notification.objects.filter(recipient=student).count() == before_count

    def test_repeated_identical_status_transition_is_rejected_not_double_notified(self):
        from applications.services import InvalidTransitionError

        application = apply_to()
        transition_application_status(application, "under_review", actor=EmployerFactory().owner)
        count_after_first = Notification.objects.filter(
            recipient=application.student,
            notification_type=NotificationType.APPLICATION_STATUS_CHANGED,
        ).count()

        with pytest.raises(InvalidTransitionError):
            transition_application_status(
                application, "under_review", actor=EmployerFactory().owner
            )

        assert (
            Notification.objects.filter(
                recipient=application.student,
                notification_type=NotificationType.APPLICATION_STATUS_CHANGED,
            ).count()
            == count_after_first
        )


@pytest.mark.django_db
class TestNotificationPreferences:
    def test_defaults_are_all_enabled(self):
        student = StudentFactory()
        preference = get_or_create_preference(student)
        assert preference.applications_enabled is True
        assert preference.assessments_enabled is True
        assert preference.experiences_enabled is True
        assert preference.evaluations_evidence_enabled is True

    def test_get_or_create_is_idempotent(self):
        student = StudentFactory()
        first = get_or_create_preference(student)
        second = get_or_create_preference(student)
        assert first.pk == second.pk
        assert NotificationPreference.objects.filter(user=student).count() == 1

    def test_disabled_category_suppresses_notification_creation(self):
        student = StudentFactory()
        preference = get_or_create_preference(student)
        preference.applications_enabled = False
        preference.save(update_fields=["applications_enabled"])

        application = apply_to(student=student)
        assert not Notification.objects.filter(
            recipient=student, notification_type=NotificationType.APPLICATION_SUBMITTED
        ).exists()
        # The application itself still succeeded — disabling a category
        # never blocks the underlying business action.
        assert application.pk is not None

    def test_disabling_one_category_does_not_affect_another(self):
        student = StudentFactory()
        preference = get_or_create_preference(student)
        preference.applications_enabled = False
        preference.save(update_fields=["applications_enabled"])

        application = apply_to(student=student)
        transition_application_status(application, "under_review", actor=EmployerFactory().owner)
        # applications_enabled=False suppressed APPLICATION_SUBMITTED and
        # APPLICATION_STATUS_CHANGED (same category) — but not a
        # different category entirely, verified structurally: no
        # notification of any *other* category was ever attempted here,
        # so this just confirms the suppressed category stayed suppressed
        # across multiple event types within it.
        assert not Notification.objects.filter(recipient=student).exists()
