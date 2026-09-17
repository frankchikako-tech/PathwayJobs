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

from messaging.display import context_label as build_message_context_label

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


# --- Engagement (Phase 3.6) ---
#
# Event keys use the same "state reached" idempotency convention as
# notify_application_status_changed above — a retried request for the
# same transition never double-notifies, backstopped by the model's own
# UniqueConstraint (CandidateInterest/OpportunityInvitation) preventing
# the underlying row from being duplicated in the first place. Employer
# messages are never interpolated into the notification text — the
# recipient is always linked to the engagement record itself to read the
# message there, the same "staff reason never leaks into the text"
# posture Phase 3.4 established for moderation notifications.


def notify_candidate_interest_received(interest):
    return create_notification(
        recipient=interest.student,
        notification_type=NotificationType.CANDIDATE_INTEREST_RECEIVED,
        title="Employer interest received",
        message=f"{interest.employer.name} is interested in connecting with you.",
        event_key=f"candidate_interest:{interest.pk}:active",
        url=reverse("engagement-my-interests"),
        actor=interest.employer.owner,
        target_type="CandidateInterest",
        target_id=str(interest.pk),
    )


def notify_candidate_interest_withdrawn(interest):
    return create_notification(
        recipient=interest.student,
        notification_type=NotificationType.CANDIDATE_INTEREST_WITHDRAWN,
        title="Employer interest withdrawn",
        message=f"{interest.employer.name} withdrew their interest.",
        event_key=f"candidate_interest:{interest.pk}:withdrawn",
        url=reverse("engagement-my-interests"),
        actor=interest.employer.owner,
        target_type="CandidateInterest",
        target_id=str(interest.pk),
    )


def notify_candidate_interest_accepted(interest):
    return create_notification(
        recipient=interest.employer.owner,
        notification_type=NotificationType.CANDIDATE_INTEREST_ACCEPTED,
        title="Candidate accepted your interest",
        message=f"{interest.student.username} accepted your interest.",
        event_key=f"candidate_interest:{interest.pk}:accepted",
        url=reverse("engagement-interests"),
        actor=interest.student,
        target_type="CandidateInterest",
        target_id=str(interest.pk),
    )


def notify_candidate_interest_declined(interest):
    return create_notification(
        recipient=interest.employer.owner,
        notification_type=NotificationType.CANDIDATE_INTEREST_DECLINED,
        title="Candidate declined your interest",
        message=f"{interest.student.username} declined your interest.",
        event_key=f"candidate_interest:{interest.pk}:declined",
        url=reverse("engagement-interests"),
        actor=interest.student,
        target_type="CandidateInterest",
        target_id=str(interest.pk),
    )


def notify_opportunity_invitation_received(invitation):
    return create_notification(
        recipient=invitation.student,
        notification_type=NotificationType.OPPORTUNITY_INVITATION_RECEIVED,
        title="Opportunity invitation received",
        message=(
            f"{invitation.opportunity.employer.name} invited you to apply for "
            f"'{invitation.opportunity.title}'."
        ),
        event_key=f"opportunity_invitation:{invitation.pk}:pending",
        url=reverse("engagement-my-invitations"),
        actor=invitation.opportunity.employer.owner,
        target_type="OpportunityInvitation",
        target_id=str(invitation.pk),
    )


def notify_opportunity_invitation_withdrawn(invitation):
    return create_notification(
        recipient=invitation.student,
        notification_type=NotificationType.OPPORTUNITY_INVITATION_WITHDRAWN,
        title="Opportunity invitation withdrawn",
        message=f"An invitation to apply for '{invitation.opportunity.title}' was withdrawn.",
        event_key=f"opportunity_invitation:{invitation.pk}:withdrawn",
        url=reverse("engagement-my-invitations"),
        actor=invitation.opportunity.employer.owner,
        target_type="OpportunityInvitation",
        target_id=str(invitation.pk),
    )


def notify_opportunity_invitation_accepted(invitation):
    return create_notification(
        recipient=invitation.opportunity.employer.owner,
        notification_type=NotificationType.OPPORTUNITY_INVITATION_ACCEPTED,
        title="Candidate accepted your invitation",
        message=(
            f"{invitation.student.username} accepted your invitation to apply for "
            f"'{invitation.opportunity.title}'."
        ),
        event_key=f"opportunity_invitation:{invitation.pk}:accepted",
        url=reverse("engagement-invitations"),
        actor=invitation.student,
        target_type="OpportunityInvitation",
        target_id=str(invitation.pk),
    )


def notify_opportunity_invitation_declined(invitation):
    return create_notification(
        recipient=invitation.opportunity.employer.owner,
        notification_type=NotificationType.OPPORTUNITY_INVITATION_DECLINED,
        title="Candidate declined your invitation",
        message=(
            f"{invitation.student.username} declined your invitation to apply for "
            f"'{invitation.opportunity.title}'."
        ),
        event_key=f"opportunity_invitation:{invitation.pk}:declined",
        url=reverse("engagement-invitations"),
        actor=invitation.student,
        target_type="OpportunityInvitation",
        target_id=str(invitation.pk),
    )


# --- Hiring workflow / offers (Phase 3.7) ---
#
# Event keys are per-offer-record (`job_offer:{offer.pk}:{status}`), not
# per-application — a later, brand new offer on the same application
# (after an old one is withdrawn/declined/expired) is a genuinely new
# event and must produce a new notification, which a per-application key
# would have incorrectly deduped. Never interpolates the employer's own
# offer message into the notification text, same "keep free-text content
# out of notification copy" posture every other phase in this app has
# used since Phase 3.4.


def notify_offer_received(offer):
    application = offer.application
    return create_notification(
        recipient=application.student,
        notification_type=NotificationType.OFFER_RECEIVED,
        title="Offer received",
        message=(
            f"You received an offer from {application.opportunity.employer.name} for "
            f"'{application.opportunity.title}'."
        ),
        event_key=f"job_offer:{offer.pk}:received",
        url=reverse("application-detail", args=[application.pk]),
        actor=application.opportunity.employer.owner,
        target_type="JobOffer",
        target_id=str(offer.pk),
    )


def notify_offer_withdrawn(offer):
    application = offer.application
    return create_notification(
        recipient=application.student,
        notification_type=NotificationType.OFFER_WITHDRAWN,
        title="Offer withdrawn",
        message=(
            f"The offer from {application.opportunity.employer.name} for "
            f"'{application.opportunity.title}' was withdrawn."
        ),
        event_key=f"job_offer:{offer.pk}:withdrawn",
        url=reverse("application-detail", args=[application.pk]),
        actor=application.opportunity.employer.owner,
        target_type="JobOffer",
        target_id=str(offer.pk),
    )


def notify_offer_expired(offer):
    application = offer.application
    return create_notification(
        recipient=application.student,
        notification_type=NotificationType.OFFER_EXPIRED,
        title="Offer expired",
        message=f"Your offer for '{application.opportunity.title}' has expired.",
        event_key=f"job_offer:{offer.pk}:expired",
        url=reverse("application-detail", args=[application.pk]),
        target_type="JobOffer",
        target_id=str(offer.pk),
    )


def notify_offer_accepted(offer):
    application = offer.application
    return create_notification(
        recipient=application.opportunity.employer.owner,
        notification_type=NotificationType.OFFER_ACCEPTED,
        title="Offer accepted",
        message=(
            f"{application.student.username} accepted your offer for "
            f"'{application.opportunity.title}'."
        ),
        event_key=f"job_offer:{offer.pk}:accepted",
        url=reverse(
            "application-candidate-detail", args=[application.opportunity_id, application.pk]
        ),
        actor=application.student,
        target_type="JobOffer",
        target_id=str(offer.pk),
    )


def notify_offer_declined(offer):
    application = offer.application
    return create_notification(
        recipient=application.opportunity.employer.owner,
        notification_type=NotificationType.OFFER_DECLINED,
        title="Offer declined",
        message=(
            f"{application.student.username} declined your offer for "
            f"'{application.opportunity.title}'."
        ),
        event_key=f"job_offer:{offer.pk}:declined",
        url=reverse(
            "application-candidate-detail", args=[application.opportunity_id, application.pk]
        ),
        actor=application.student,
        target_type="JobOffer",
        target_id=str(offer.pk),
    )


# --- Talent Alerts & Saved Searches (Phase 3.8) ---
#
# Event keys include `criteria_version` — editing a saved search's
# criteria is deliberately treated as defining a new search for alerting
# purposes (see saved_searches/models.py), so a candidate/opportunity
# that already triggered an alert under an old criteria version can
# trigger a fresh one once the search changes, with no second
# "have we alerted before" tracking table needed. Within one criteria
# version, a given candidate/opportunity alerts *at most once* — a
# deliberate, documented choice (not every profile edit or re-entry
# re-alerts), matching this app's existing "state reached" idempotency
# convention rather than a "state ever reached, then left, then reached
# again" one. Message text never includes anything beyond what ordinary
# talent/opportunity discovery would already show that recipient.


def notify_talent_search_match(search, profile):
    return create_notification(
        recipient=search.employer.owner,
        notification_type=NotificationType.TALENT_SEARCH_MATCH,
        title="New candidate matches your saved search",
        message=f'A new candidate matches your saved search "{search.name}".',
        event_key=f"talent_search:{search.pk}:v{search.criteria_version}:candidate:{profile.user_id}",
        url=reverse("student-public-profile", args=[profile.user.username]),
        target_type="EmployerTalentSearch",
        target_id=str(search.pk),
    )


def notify_opportunity_search_match(search, opportunity):
    return create_notification(
        recipient=search.student,
        notification_type=NotificationType.OPPORTUNITY_SEARCH_MATCH,
        title="New opportunity matches your saved search",
        message=(
            f'A new opportunity matches your saved search "{search.name}": '
            f"'{opportunity.title}' at {opportunity.employer.name}."
        ),
        event_key=(
            f"opportunity_search:{search.pk}:v{search.criteria_version}:"
            f"opportunity:{opportunity.pk}"
        ),
        url=reverse("opportunity-detail", args=[opportunity.pk]),
        target_type="StudentOpportunitySearch",
        target_id=str(search.pk),
    )


def notify_message_received(message):
    """The recipient is always the *other* participant, never the sender
    — resolved from the conversation's own `student`/`employer` fields,
    never from client input. Deliberately never includes the message
    body: title/message are built only from the sender's display name and
    the conversation's context label ("Application: <title>" /
    "Experience: <title>"), so a notification preview can never leak
    private message content — see ARCHITECTURE.md's "Secure Recruitment
    Communication". `event_key` is per-message (naturally unique, since
    `message.pk` is), the same "one notification per real event" shape
    every other notify_* helper here uses, even though a duplicate-alert
    risk barely exists for a single message the way it does for a
    saved-search match."""
    conversation = message.conversation
    if message.sender_id == conversation.student_id:
        recipient = conversation.employer.owner
        sender_label = message.sender.username
    else:
        recipient = conversation.student
        sender_label = conversation.employer.name

    return create_notification(
        recipient=recipient,
        notification_type=NotificationType.MESSAGE_RECEIVED,
        title=f"New message from {sender_label}",
        message=build_message_context_label(conversation),
        event_key=f"message:{message.pk}:received",
        url=reverse("conversation-detail", args=[conversation.pk]),
        actor=message.sender,
        target_type="Conversation",
        target_id=str(conversation.pk),
    )


def notify_moderation_report_resolved(report):
    """Deliberately minimal — status only, never the staff-only
    `resolution_reason`/`internal_notes`, and never the identity of the
    staff member who handled it (see ARCHITECTURE.md's "Moderation
    Reports & Trust/Safety" for why enforcement details stay internal)."""
    return create_notification(
        recipient=report.reporter,
        notification_type=NotificationType.MODERATION_REPORT_RESOLVED,
        title="Your report was resolved",
        message="A report you submitted has been reviewed and resolved.",
        event_key=f"moderation_report:{report.pk}:resolved",
        url=reverse("my-moderation-report-detail", args=[report.pk]),
        target_type="ModerationReport",
        target_id=str(report.pk),
    )


def notify_moderation_report_dismissed(report):
    return create_notification(
        recipient=report.reporter,
        notification_type=NotificationType.MODERATION_REPORT_DISMISSED,
        title="Your report was reviewed",
        message="A report you submitted has been reviewed. No further action was taken.",
        event_key=f"moderation_report:{report.pk}:dismissed",
        url=reverse("my-moderation-report-detail", args=[report.pk]),
        target_type="ModerationReport",
        target_id=str(report.pk),
    )
