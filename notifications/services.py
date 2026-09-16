"""The one gateway for creating notifications — business workflows in
other apps call the `notify_*` domain helpers below, never construct a
`Notification` directly (the same "service layer is the only legitimate
write path" convention as every state-machine model in this codebase).
Each helper takes real domain objects (an `Application`, an
`AssessmentAttempt`, ...), never a client-supplied ID, and resolves its
own recipient/title/message/url from them — see ARCHITECTURE.md's
"Notifications" for the full design rationale, including why idempotency
is a database constraint here, not just an application-level check.
"""

from django.db import IntegrityError
from django.urls import reverse

from .models import Notification, NotificationPreference

NotificationType = Notification.NotificationType
Category = Notification.Category


def get_or_create_preference(user):
    preference, _ = NotificationPreference.objects.get_or_create(user=user)
    return preference


def create_notification(
    recipient,
    notification_type,
    title,
    message,
    event_key,
    url="",
    actor=None,
    target_type="",
    target_id="",
):
    """The low-level gateway every `notify_*` helper below eventually
    calls. Category-aware: silently skips creating the row if the
    recipient has disabled that category's notifications — a disabled
    category is a user choice, not a failure, so this returns `None`
    rather than raising. Idempotent on `(recipient, event_key)`: a second
    call with the same key returns the existing row rather than erroring
    or duplicating (the same idempotent-write precedent as
    `verification.services.confirm_by_employer`), with the model's own
    `UniqueConstraint` as the concurrency backstop for a genuine race
    (caught here, not left to bubble up as a 500)."""
    category = Notification.CATEGORY_FOR_TYPE[notification_type]
    preference = get_or_create_preference(recipient)
    if not preference.allows(category):
        return None

    existing = Notification.objects.filter(recipient=recipient, event_key=event_key).first()
    if existing is not None:
        return existing

    try:
        return Notification.objects.create(
            recipient=recipient,
            notification_type=notification_type,
            title=title,
            message=message,
            event_key=event_key,
            url=url,
            actor=actor,
            target_type=target_type,
            target_id=target_id,
        )
    except IntegrityError:
        return Notification.objects.get(recipient=recipient, event_key=event_key)


# --- Applications ---


def notify_application_submitted(application):
    return create_notification(
        recipient=application.student,
        notification_type=NotificationType.APPLICATION_SUBMITTED,
        title="Application submitted",
        message=f"Your application for {application.opportunity.title} was submitted.",
        event_key=f"application:{application.pk}:submitted",
        url=reverse("application-detail", args=[application.pk]),
        actor=application.student,
        target_type="Application",
        target_id=str(application.pk),
    )


def notify_new_application_received(application):
    return create_notification(
        recipient=application.opportunity.employer.owner,
        notification_type=NotificationType.NEW_APPLICATION,
        title="New application received",
        message=f"A new application was received for {application.opportunity.title}.",
        event_key=f"application:{application.pk}:new_application_received",
        url=reverse(
            "application-candidate-detail", args=[application.opportunity_id, application.pk]
        ),
        actor=application.student,
        target_type="Application",
        target_id=str(application.pk),
    )


def notify_application_status_changed(application, new_status):
    """Fires only for employer-initiated transitions — `WITHDRAWN` is
    student-initiated and handled separately by
    `notify_application_withdrawn` below (see the Phase 3.3 brief's
    Section 9: the student already knows they withdrew, notifying the
    employer instead)."""
    status_label = dict(application.Status.choices).get(new_status, new_status)
    return create_notification(
        recipient=application.student,
        notification_type=NotificationType.APPLICATION_STATUS_CHANGED,
        title="Application status changed",
        message=(
            f"Your application for {application.opportunity.title} changed to {status_label}."
        ),
        event_key=f"application:{application.pk}:status:{new_status}",
        url=reverse("application-detail", args=[application.pk]),
        target_type="Application",
        target_id=str(application.pk),
    )


def notify_application_withdrawn(application):
    return create_notification(
        recipient=application.opportunity.employer.owner,
        notification_type=NotificationType.APPLICATION_WITHDRAWN,
        title="Application withdrawn",
        message=f"A student withdrew their application for {application.opportunity.title}.",
        event_key=f"application:{application.pk}:withdrawn",
        url=reverse(
            "application-candidate-detail", args=[application.opportunity_id, application.pk]
        ),
        actor=application.student,
        target_type="Application",
        target_id=str(application.pk),
    )


# --- Assessments ---


def notify_assessment_available(application):
    return create_notification(
        recipient=application.student,
        notification_type=NotificationType.ASSESSMENT_AVAILABLE,
        title="Assessment available",
        message=(
            f"An assessment is available for your application to {application.opportunity.title}."
        ),
        event_key=f"application:{application.pk}:assessment_available",
        url=reverse("assessment-detail", args=[application.opportunity_id]),
        target_type="Application",
        target_id=str(application.pk),
    )


def notify_assessment_completed(attempt):
    application = attempt.application
    return create_notification(
        recipient=application.opportunity.employer.owner,
        notification_type=NotificationType.ASSESSMENT_COMPLETED,
        title="Assessment completed",
        message=f"An applicant completed the assessment for {application.opportunity.title}.",
        event_key=f"assessment_attempt:{attempt.pk}:completed",
        url=reverse(
            "application-assessment-result", args=[application.opportunity_id, application.pk]
        ),
        actor=attempt.student,
        target_type="AssessmentAttempt",
        target_id=str(attempt.pk),
    )


def notify_assessment_result_available(attempt):
    return create_notification(
        recipient=attempt.student,
        notification_type=NotificationType.ASSESSMENT_RESULT_AVAILABLE,
        title="Assessment result available",
        message=f"Your result for {attempt.assessment.title} is available.",
        event_key=f"assessment_attempt:{attempt.pk}:result_available",
        url=reverse("assessment-detail", args=[attempt.assessment.opportunity_id]),
        target_type="AssessmentAttempt",
        target_id=str(attempt.pk),
    )


# --- Experiences ---


def notify_experience_accepted(participation):
    return create_notification(
        recipient=participation.student,
        notification_type=NotificationType.EXPERIENCE_APPLICATION_ACCEPTED,
        title="Accepted into experience",
        message=f"You were accepted into {participation.opportunity.title}.",
        event_key=f"experience_participation:{participation.pk}:accepted",
        url=reverse("my-experience-detail", args=[participation.pk]),
        target_type="ExperienceParticipation",
        target_id=str(participation.pk),
    )


def notify_experience_task_submitted(submission):
    participation = submission.participation
    return create_notification(
        recipient=participation.opportunity.employer.owner,
        notification_type=NotificationType.EXPERIENCE_TASK_SUBMITTED,
        title="Task submitted",
        message=f"A task submission was received for {participation.opportunity.title}.",
        event_key=f"task_submission:{submission.pk}:submitted",
        url=reverse(
            "experience-participation-detail", args=[participation.opportunity_id, participation.pk]
        ),
        actor=participation.student,
        target_type="TaskSubmission",
        target_id=str(submission.pk),
    )


def notify_experience_task_reviewed(submission):
    participation = submission.participation
    return create_notification(
        recipient=participation.student,
        notification_type=NotificationType.EXPERIENCE_TASK_REVIEWED,
        title="Task reviewed",
        message=f'Your submission for "{submission.task.title}" was reviewed.',
        event_key=f"task_submission:{submission.pk}:reviewed",
        url=reverse("my-experience-detail", args=[participation.pk]),
        target_type="TaskSubmission",
        target_id=str(submission.pk),
    )


def notify_experience_completed(participation):
    return create_notification(
        recipient=participation.student,
        notification_type=NotificationType.EXPERIENCE_COMPLETED,
        title="Experience completed",
        message=f"Your experience {participation.opportunity.title} has been completed.",
        event_key=f"experience_participation:{participation.pk}:completed",
        url=reverse("my-experience-detail", args=[participation.pk]),
        target_type="ExperienceParticipation",
        target_id=str(participation.pk),
    )


def notify_experience_cancelled(participation):
    return create_notification(
        recipient=participation.student,
        notification_type=NotificationType.EXPERIENCE_CANCELLED,
        title="Experience cancelled",
        message=f"Your experience {participation.opportunity.title} was cancelled.",
        event_key=f"experience_participation:{participation.pk}:cancelled",
        url=reverse("my-experience-detail", args=[participation.pk]),
        target_type="ExperienceParticipation",
        target_id=str(participation.pk),
    )


# --- Evaluation / Evidence ---


def notify_evaluation_submitted(evaluation):
    participation = evaluation.participation
    return create_notification(
        recipient=participation.student,
        notification_type=NotificationType.EMPLOYER_EVALUATION_SUBMITTED,
        title="Evaluation submitted",
        message=(
            f"Your employer evaluation for {participation.opportunity.title} has been submitted."
        ),
        event_key=f"experience_evaluation:{evaluation.pk}:submitted",
        url=reverse("my-experience-evaluation", args=[participation.pk]),
        target_type="ExperienceEvaluation",
        target_id=str(evaluation.pk),
    )


def notify_evidence_verified(student, verification):
    return create_notification(
        recipient=student,
        notification_type=NotificationType.EVIDENCE_INDEPENDENTLY_VERIFIED,
        title="Evidence independently verified",
        message="A piece of your evidence has been independently verified by PathwayJobs.",
        event_key=f"evidence_verification:{verification.pk}:verified",
        url=reverse("student-evidence-profile", args=[student.username]),
        target_type="EvidenceVerification",
        target_id=str(verification.pk),
    )


def notify_evidence_verification_revoked(student, verification):
    """Deliberately never includes the revocation reason — that's
    staff-only content (see verification/serializers.py's own
    staff-only/public split) and never belongs in a notification body,
    per the Phase 3.3 brief's Section 22."""
    return create_notification(
        recipient=student,
        notification_type=NotificationType.EVIDENCE_VERIFICATION_REVOKED,
        title="Verification revoked",
        message="A verification on your evidence profile was revoked.",
        event_key=f"evidence_verification:{verification.pk}:revoked",
        url=reverse("student-evidence-profile", args=[student.username]),
        target_type="EvidenceVerification",
        target_id=str(verification.pk),
    )


# --- Operations / moderation (Phase 3.4) ---
#
# Sent only to the directly affected employer — never to students, never
# to other employers. Titles/messages are deliberately generic: the
# internal staff moderation reason (stored in core.AuditLog.metadata)
# never appears here. Event keys dedupe on reaching the same state, same
# convention as notify_application_status_changed above — a second,
# later suspend-then-restore cycle gets its own notification because the
# key changes with the state, not the occurrence count.


def notify_employer_suspended(employer):
    return create_notification(
        recipient=employer.owner,
        notification_type=NotificationType.EMPLOYER_ACCOUNT_SUSPENDED,
        title="Company account suspended",
        message="Your company's PathwayJobs account has been suspended by staff.",
        event_key=f"employer:{employer.pk}:suspended",
        url=reverse("company-profile-edit"),
        target_type="Employer",
        target_id=str(employer.pk),
    )


def notify_employer_reactivated(employer):
    return create_notification(
        recipient=employer.owner,
        notification_type=NotificationType.EMPLOYER_ACCOUNT_REACTIVATED,
        title="Company account reactivated",
        message="Your company's PathwayJobs account has been reactivated.",
        event_key=f"employer:{employer.pk}:reactivated",
        url=reverse("company-profile-edit"),
        target_type="Employer",
        target_id=str(employer.pk),
    )


def notify_opportunity_disabled(opportunity):
    return create_notification(
        recipient=opportunity.employer.owner,
        notification_type=NotificationType.OPPORTUNITY_DISABLED,
        title="Opportunity disabled by staff",
        message=(
            f"'{opportunity.title}' has been disabled by PathwayJobs staff and is no longer "
            "publicly visible."
        ),
        event_key=f"opportunity:{opportunity.pk}:disabled",
        url=reverse("opportunity-list"),
        target_type="Opportunity",
        target_id=str(opportunity.pk),
    )


def notify_opportunity_restored(opportunity):
    return create_notification(
        recipient=opportunity.employer.owner,
        notification_type=NotificationType.OPPORTUNITY_RESTORED,
        title="Opportunity restored",
        message=f"'{opportunity.title}' has been restored and is publicly visible again.",
        event_key=f"opportunity:{opportunity.pk}:restored",
        url=reverse("opportunity-list"),
        target_type="Opportunity",
        target_id=str(opportunity.pk),
    )
