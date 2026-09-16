from django.db import transaction
from django.utils import timezone

from applications.models import Application
from core.models import AuditLog
from notifications.services import notify_assessment_completed, notify_assessment_result_available

from .models import Assessment, AssessmentAttempt, AssessmentQuestion, AssessmentResponse

Status = Assessment.Status
AttemptStatus = AssessmentAttempt.Status
ReviewStatus = AssessmentResponse.ReviewStatus

# Same explicit allow-list pattern as employers/opportunities/applications
# services.py. Deliberately small: an assessment is either being built
# (draft), live for students (active), or taken down (inactive) — no
# "archived" state, since deactivating never deletes history.
ALLOWED_STATUS_TRANSITIONS = {
    Status.DRAFT: {Status.ACTIVE},
    Status.ACTIVE: {Status.INACTIVE},
    Status.INACTIVE: {Status.ACTIVE},
}


class InvalidTransitionError(Exception):
    pass


class NotActivatableError(Exception):
    def __init__(self, missing_requirements):
        self.missing_requirements = missing_requirements
        super().__init__("Assessment is missing requirements for activation.")


class QuestionsFrozenError(Exception):
    pass


class NotEligibleForAssessmentError(Exception):
    def __init__(self, reasons):
        self.reasons = reasons
        super().__init__("Not eligible to take this assessment.")


class AlreadySubmittedError(Exception):
    pass


class InvalidAssessmentStateError(Exception):
    pass


class MissingRequiredAnswersError(Exception):
    def __init__(self, question_ids):
        self.question_ids = question_ids
        super().__init__("Answer every required question before submitting.")


def transition_assessment_status(assessment: Assessment, new_status: str, actor) -> Assessment:
    current = assessment.status
    allowed = ALLOWED_STATUS_TRANSITIONS.get(current, set())
    if new_status not in allowed:
        raise InvalidTransitionError(f"Cannot move assessment from '{current}' to '{new_status}'.")

    if new_status == Status.ACTIVE:
        missing = assessment.missing_requirements_for_activation()
        if missing:
            raise NotActivatableError(missing)

    assessment.status = new_status
    assessment.save(update_fields=["status", "updated_at"])

    AuditLog.objects.create(
        actor=actor,
        action=f"assessment.{new_status}",
        target_type="Assessment",
        target_id=str(assessment.pk),
        metadata={"from": current, "to": new_status},
    )
    return assessment


def ensure_questions_editable(assessment: Assessment):
    """Guard called before any question create/update/delete/reorder.
    Once a student has started an attempt, question content and scoring
    are frozen — see Assessment.has_attempts's docstring for why this is
    safe rather than overly strict (stored per-attempt results are
    already immune to later edits; this guard exists to stop a *live*,
    in-progress attempt from being graded against rules that changed out
    from under it mid-attempt)."""
    if assessment.has_attempts:
        raise QuestionsFrozenError(
            "This assessment already has attempts — questions can no longer be changed."
        )


def eligibility_reasons(assessment: Assessment, application: Application, student):
    reasons = []
    if assessment.status != Status.ACTIVE:
        reasons.append("This assessment is not currently available.")
    if application.student_id != student.id:
        reasons.append("This application does not belong to you.")
    if application.opportunity_id != assessment.opportunity_id:
        reasons.append("This assessment does not belong to that application's opportunity.")
    if application.status == Application.Status.WITHDRAWN:
        reasons.append("You withdrew this application, so its assessment is no longer available.")
    return reasons


def start_attempt(assessment: Assessment, application: Application, student) -> AssessmentAttempt:
    """Returns the student's one-and-only attempt for this
    (assessment, application) pair — creating it on first call, returning
    the same in-progress attempt on a later call (e.g. the student
    navigated away and came back), and raising if it was already
    submitted (no retries — see AssessmentAttempt's docstring)."""
    reasons = eligibility_reasons(assessment, application, student)
    if reasons:
        raise NotEligibleForAssessmentError(reasons)

    existing = AssessmentAttempt.objects.filter(
        assessment=assessment, application=application
    ).first()
    if existing is not None:
        if existing.status == AttemptStatus.SUBMITTED:
            raise AlreadySubmittedError("You already submitted this assessment.")
        return existing

    attempt = AssessmentAttempt.objects.create(
        assessment=assessment, application=application, student=student
    )
    AuditLog.objects.create(
        actor=student,
        action="assessment_attempt.started",
        target_type="AssessmentAttempt",
        target_id=str(attempt.pk),
        metadata={"assessment_id": assessment.pk, "application_id": application.pk},
    )
    return attempt


def _finalize_if_fully_graded(attempt: AssessmentAttempt):
    """The single source of truth for "grading actually finished" —
    called from both `submit_attempt` (fully auto-graded assessments
    finish here immediately) and `review_response` (the last manually-
    reviewed question finishes it here instead). The result notification
    is fired from exactly this one place rather than duplicated in both
    callers, so it can never fire twice or be forgotten in one of them."""
    if attempt.responses.filter(review_status=ReviewStatus.PENDING).exists():
        return
    score = sum(r.points_awarded or 0 for r in attempt.responses.all())
    max_score = attempt.assessment.total_points()
    passed = None
    if attempt.assessment.passing_score is not None and max_score:
        percentage = round(score / max_score * 100)
        passed = percentage >= attempt.assessment.passing_score
    attempt.score = score
    attempt.max_score = max_score
    attempt.passed = passed
    attempt.graded_at = timezone.now()
    attempt.save(update_fields=["score", "max_score", "passed", "graded_at"])
    notify_assessment_result_available(attempt)


@transaction.atomic
def submit_attempt(attempt: AssessmentAttempt, answers: list) -> AssessmentAttempt:
    """`answers` is a list of dicts: {"question": <AssessmentQuestion>,
    "selected_keys": [...], "text_response": "...", "link_url": "..."}.
    Grading for multiple_choice/multiple_select happens here, server-side,
    from the question's own `correct_keys` — nothing about the score is
    ever taken from client input. Exact-set match only: selecting the
    right answers plus one extra scores zero, same as missing one — a
    documented simplification, no partial credit in this phase."""
    if attempt.status != AttemptStatus.IN_PROGRESS:
        raise InvalidAssessmentStateError("This attempt has already been submitted.")
    if attempt.application.status == Application.Status.WITHDRAWN:
        raise InvalidAssessmentStateError(
            "This application was withdrawn, so its assessment can no longer be submitted."
        )

    questions = {q.pk: q for q in attempt.assessment.questions.all()}
    # An answer only counts as "given" if it actually has content — an
    # auto-graded answer with an empty selected_keys list, or a manual
    # answer with blank text and no link, is treated exactly like the
    # question being omitted entirely. Without this, a required question
    # could be "answered" with nothing and silently skip the required-
    # question check below (it would still score zero either way, but the
    # check itself needs to reflect reality, not just presence in the
    # payload).
    answers_by_question = {}
    for a in answers:
        question = a["question"]
        if question.pk not in questions:
            continue
        if question.question_type in AssessmentQuestion.AUTO_GRADED_TYPES:
            answered = bool(a.get("selected_keys"))
        else:
            answered = bool((a.get("text_response") or "").strip()) or bool(
                (a.get("link_url") or "").strip()
            )
        if answered:
            answers_by_question[question.pk] = a

    required_ids = {q.pk for q in questions.values() if q.required}
    missing = sorted(required_ids - set(answers_by_question.keys()))
    if missing:
        raise MissingRequiredAnswersError(missing)

    for question_id, question in questions.items():
        answer = answers_by_question.get(question_id)
        if answer is None:
            continue  # optional question left blank

        if question.question_type in AssessmentQuestion.AUTO_GRADED_TYPES:
            selected = sorted(answer.get("selected_keys") or [])
            correct = sorted(question.correct_keys)
            points_awarded = question.points if selected and selected == correct else 0
            AssessmentResponse.objects.update_or_create(
                attempt=attempt,
                question=question,
                defaults={
                    "selected_keys": selected,
                    "text_response": "",
                    "link_url": "",
                    "points_awarded": points_awarded,
                    "review_status": ReviewStatus.AUTO_GRADED,
                },
            )
        else:
            AssessmentResponse.objects.update_or_create(
                attempt=attempt,
                question=question,
                defaults={
                    "selected_keys": [],
                    "text_response": (answer.get("text_response") or "").strip(),
                    "link_url": (answer.get("link_url") or "").strip(),
                    "points_awarded": None,
                    "review_status": ReviewStatus.PENDING,
                },
            )

    attempt.status = AttemptStatus.SUBMITTED
    attempt.submitted_at = timezone.now()
    attempt.save(update_fields=["status", "submitted_at"])

    AuditLog.objects.create(
        actor=attempt.student,
        action="assessment_attempt.submitted",
        target_type="AssessmentAttempt",
        target_id=str(attempt.pk),
        metadata={},
    )
    notify_assessment_completed(attempt)

    _finalize_if_fully_graded(attempt)
    return attempt


def review_response(response: AssessmentResponse, points_awarded: int, feedback: str, reviewer):
    if response.question.question_type not in AssessmentQuestion.MANUAL_REVIEW_TYPES:
        raise InvalidAssessmentStateError("This response was already auto-graded.")
    if response.attempt.status != AttemptStatus.SUBMITTED:
        raise InvalidAssessmentStateError("This attempt has not been submitted yet.")
    if not (0 <= points_awarded <= response.question.points):
        raise InvalidAssessmentStateError(
            f"Points awarded must be between 0 and {response.question.points}."
        )

    response.points_awarded = points_awarded
    response.reviewer_feedback = feedback
    response.review_status = ReviewStatus.REVIEWED
    response.reviewed_by = reviewer
    response.reviewed_at = timezone.now()
    response.save(
        update_fields=[
            "points_awarded",
            "reviewer_feedback",
            "review_status",
            "reviewed_by",
            "reviewed_at",
            "updated_at",
        ]
    )

    AuditLog.objects.create(
        actor=reviewer,
        action="assessment_response.reviewed",
        target_type="AssessmentResponse",
        target_id=str(response.pk),
        metadata={"points_awarded": points_awarded},
    )

    _finalize_if_fully_graded(response.attempt)
    return response
