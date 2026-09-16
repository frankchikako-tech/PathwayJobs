from django.db import IntegrityError, transaction
from django.utils import timezone

from applications.models import Application
from core.models import AuditLog
from notifications.services import (
    notify_evaluation_submitted,
    notify_experience_accepted,
    notify_experience_cancelled,
    notify_experience_completed,
    notify_experience_task_reviewed,
    notify_experience_task_submitted,
)
from opportunities.models import Opportunity

from .models import (
    ExperienceEvaluation,
    ExperienceEvaluationSkill,
    ExperienceParticipation,
    TaskSubmission,
)

Status = ExperienceParticipation.Status

# Same explicit allow-list pattern as every other state machine in this
# project (employers/opportunities/applications/assessments services.py).
ALLOWED_PARTICIPATION_TRANSITIONS = {
    Status.ACCEPTED: {Status.IN_PROGRESS, Status.WITHDRAWN, Status.CANCELLED},
    Status.IN_PROGRESS: {Status.COMPLETED, Status.WITHDRAWN, Status.CANCELLED},
}

# Counts toward an opportunity's capacity — a participant who withdrew or
# was cancelled frees up their place for someone else.
ACTIVE_PARTICIPATION_STATUSES = {Status.ACCEPTED, Status.IN_PROGRESS}


class InvalidTransitionError(Exception):
    pass


class CapacityExceededError(Exception):
    pass


class DuplicateParticipationError(Exception):
    pass


class NotEligibleForAcceptanceError(Exception):
    def __init__(self, reasons):
        self.reasons = reasons
        super().__init__("Not eligible to accept this applicant.")


class TasksFrozenError(Exception):
    pass


class InvalidParticipationStateError(Exception):
    pass


class EmptySubmissionError(Exception):
    pass


def acceptance_eligibility_reasons(application):
    reasons = []
    if application.opportunity.opportunity_type != Opportunity.OpportunityType.EXPERIENCE:
        reasons.append("This opportunity is not a real-world experience opportunity.")
    if application.status in (Application.Status.REJECTED, Application.Status.WITHDRAWN):
        reasons.append("This application has been rejected or withdrawn.")
    if ExperienceParticipation.objects.filter(application=application).exists():
        reasons.append("This applicant has already been accepted.")
    return reasons


@transaction.atomic
def accept_applicant_into_experience(application, actor) -> ExperienceParticipation:
    """The capacity check that matters. `select_for_update()` locks the
    opportunity row for the rest of this transaction so two concurrent
    acceptances can't both read the same under-capacity count before
    either commits — real protection on Postgres (this project's
    deployment target). On SQLite (local dev/test), Django's backend does
    not support row-level locking, so `select_for_update()` here is a
    documented no-op; see ARCHITECTURE.md's "Experience Opportunities" for
    the honest caveat, matching how Phase 2.4 already disclosed the same
    kind of limitation for concurrent-application testing. The `application`
    OneToOneField below is a real, always-enforced database constraint
    regardless of backend — it's the capacity *count* race that SQLite
    can't fully protect against in this environment."""
    reasons = acceptance_eligibility_reasons(application)
    if reasons:
        raise NotEligibleForAcceptanceError(reasons)

    opportunity = Opportunity.objects.select_for_update().get(pk=application.opportunity_id)

    active_count = ExperienceParticipation.objects.filter(
        opportunity=opportunity, status__in=ACTIVE_PARTICIPATION_STATUSES
    ).count()
    if active_count >= opportunity.openings:
        raise CapacityExceededError(
            f"All {opportunity.openings} place(s) for this experience have been filled."
        )

    try:
        participation = ExperienceParticipation.objects.create(
            application=application, opportunity=opportunity, student=application.student
        )
    except IntegrityError as exc:
        raise DuplicateParticipationError("This applicant has already been accepted.") from exc

    AuditLog.objects.create(
        actor=actor,
        action="experience_participation.accepted",
        target_type="ExperienceParticipation",
        target_id=str(participation.pk),
        metadata={"application_id": application.pk, "opportunity_id": opportunity.pk},
    )
    notify_experience_accepted(participation)
    return participation


def transition_participation_status(participation, new_status, actor):
    """Notifications fire only for `COMPLETED`/`CANCELLED` — both always
    employer-initiated (see `ParticipationActionView`). `IN_PROGRESS` is
    also employer-initiated but is a workflow step, not new evidence or a
    decision the student needs telling about (mirroring why Phase 3.1
    deliberately didn't treat "started" as its own trust event either).
    `WITHDRAWN` is the student's own action (`MyExperienceWithdrawView`),
    so — same reasoning as application withdrawal — no self-notification;
    the brief doesn't ask for an employer notification on withdrawal
    either, so none is sent."""
    current = participation.status
    allowed = ALLOWED_PARTICIPATION_TRANSITIONS.get(current, set())
    if new_status not in allowed:
        raise InvalidTransitionError(
            f"Cannot move participation from '{current}' to '{new_status}'."
        )

    participation.status = new_status
    update_fields = ["status", "updated_at"]
    if new_status == Status.IN_PROGRESS:
        participation.started_at = timezone.now()
        update_fields.append("started_at")
    if new_status == Status.COMPLETED:
        participation.completed_at = timezone.now()
        update_fields.append("completed_at")
    participation.save(update_fields=update_fields)

    AuditLog.objects.create(
        actor=actor,
        action=f"experience_participation.{new_status}",
        target_type="ExperienceParticipation",
        target_id=str(participation.pk),
        metadata={"from": current, "to": new_status},
    )
    if new_status == Status.COMPLETED:
        notify_experience_completed(participation)
    elif new_status == Status.CANCELLED:
        notify_experience_cancelled(participation)
    return participation


def ensure_tasks_editable(opportunity):
    """Guard called before any task create/update/delete/reorder. Frozen
    once any submission exists anywhere among this opportunity's tasks —
    per the Phase 2.8 brief's explicit "prefer freezing... once submissions
    exist," a looser trigger than assessments' "once any attempt exists"
    (Phase 2.7), since starting an experience doesn't itself commit a
    student to specific task content the way starting a graded attempt
    does; only real submitted work does."""
    if TaskSubmission.objects.filter(task__opportunity=opportunity, is_submitted=True).exists():
        raise TasksFrozenError(
            "Tasks can no longer be changed once a submission exists for this experience."
        )


def save_task_draft(participation, task, text_response, link_url):
    if participation.status != Status.IN_PROGRESS:
        raise InvalidParticipationStateError("The experience must be in progress to work on tasks.")
    submission, _ = TaskSubmission.objects.update_or_create(
        participation=participation,
        task=task,
        defaults={"text_response": text_response or "", "link_url": link_url or ""},
    )
    return submission


def submit_task(participation, task, text_response, link_url, actor):
    if participation.status != Status.IN_PROGRESS:
        raise InvalidParticipationStateError("The experience must be in progress to submit tasks.")
    text_response = (text_response or "").strip()
    link_url = (link_url or "").strip()
    if not text_response and not link_url:
        raise EmptySubmissionError("Provide a written response and/or a link before submitting.")

    submission, _ = TaskSubmission.objects.update_or_create(
        participation=participation,
        task=task,
        defaults={
            "text_response": text_response,
            "link_url": link_url,
            "is_submitted": True,
            "submitted_at": timezone.now(),
        },
    )
    AuditLog.objects.create(
        actor=actor,
        action="task_submission.submitted",
        target_type="TaskSubmission",
        target_id=str(submission.pk),
        metadata={"task_id": task.pk},
    )
    notify_experience_task_submitted(submission)
    return submission


def mark_submission_reviewed(submission, reviewer):
    submission.reviewed = True
    submission.reviewed_at = timezone.now()
    submission.reviewed_by = reviewer
    submission.save(update_fields=["reviewed", "reviewed_at", "reviewed_by", "updated_at"])

    AuditLog.objects.create(
        actor=reviewer,
        action="task_submission.reviewed",
        target_type="TaskSubmission",
        target_id=str(submission.pk),
        metadata={},
    )
    notify_experience_task_reviewed(submission)


# --- Employer evaluation (Phase 2.9) ---


class EvaluationNotEligibleError(Exception):
    def __init__(self, reasons):
        self.reasons = reasons
        super().__init__("This participation cannot be evaluated yet.")


class EvaluationLockedError(Exception):
    pass


class InvalidSkillForEvaluationError(Exception):
    pass


EVALUATION_EDITABLE_FIELDS = {
    "quality_of_work",
    "reliability",
    "communication",
    "problem_solving",
    "ability_to_learn",
    "deadline_management",
    "professionalism",
    "overall_performance",
    "strengths",
    "areas_for_improvement",
    "overall_comments",
    "would_work_again",
    "would_consider_hiring",
}


def evaluation_eligibility_reasons(participation):
    """An employer should not be able to produce a final performance
    evaluation for an experience that is still actively underway — the
    only state a participation must be in is COMPLETED. Not enforced:
    "all tasks submitted/reviewed first" — Phase 2.8 never required that
    to mark a participation COMPLETED either, so requiring it here would
    invent a stricter rule than the one the employer's own "Mark
    Completed" action already relies on. The evidence page still shows
    exactly which tasks are unsubmitted/unreviewed so the employer can
    judge for themselves before evaluating."""
    reasons = []
    if participation.status != Status.COMPLETED:
        reasons.append(
            "This experience participation must be completed before it can be evaluated."
        )
    return reasons


@transaction.atomic
def get_or_create_draft_evaluation(participation):
    """Returns the participation's one evaluation, creating a DRAFT if
    none exists yet. `OneToOneField(participation)` is the real guard
    against two — a race between two concurrent employer requests is
    handled by catching the resulting IntegrityError and re-fetching,
    same pattern as accept_applicant_into_experience's
    DuplicateParticipationError handling."""
    reasons = evaluation_eligibility_reasons(participation)
    if reasons:
        raise EvaluationNotEligibleError(reasons)

    existing = ExperienceEvaluation.objects.filter(participation=participation).first()
    if existing is not None:
        return existing
    try:
        return ExperienceEvaluation.objects.create(participation=participation)
    except IntegrityError:
        return ExperienceEvaluation.objects.get(participation=participation)


def update_evaluation_draft(evaluation, data):
    """`data` is a plain dict of already-validated fields (ratings 1-5,
    recommendation choices, comment text) — ownership/participation/
    status are never accepted from `data`, only ever derived server-side.
    Only known, non-identity fields in EVALUATION_EDITABLE_FIELDS are ever
    written, regardless of what `data` contains."""
    if evaluation.status == ExperienceEvaluation.Status.SUBMITTED:
        raise EvaluationLockedError("This evaluation has already been submitted and is locked.")

    update_fields = [field_name for field_name in EVALUATION_EDITABLE_FIELDS if field_name in data]
    for field_name in update_fields:
        setattr(evaluation, field_name, data[field_name])
    if update_fields:
        # Safe even on a partially-filled draft: the still-empty rating
        # fields are null=True/blank=True, so clean_fields() doesn't treat
        # them as missing — it only enforces the 1-5 range on whichever
        # fields actually have a value.
        evaluation.full_clean(exclude=["participation"])
        update_fields.append("updated_at")
        evaluation.save(update_fields=update_fields)
    return evaluation


def submit_evaluation(evaluation, actor):
    if evaluation.status == ExperienceEvaluation.Status.SUBMITTED:
        raise EvaluationLockedError("This evaluation has already been submitted.")

    missing = evaluation.missing_fields_for_submission()
    if missing:
        raise EvaluationNotEligibleError(missing)

    evaluation.status = ExperienceEvaluation.Status.SUBMITTED
    evaluation.submitted_at = timezone.now()
    evaluation.save(update_fields=["status", "submitted_at", "updated_at"])

    AuditLog.objects.create(
        actor=actor,
        action="experience_evaluation.submitted",
        target_type="ExperienceEvaluation",
        target_id=str(evaluation.pk),
        metadata={"participation_id": evaluation.participation_id},
    )
    notify_evaluation_submitted(evaluation)
    return evaluation


@transaction.atomic
def set_skill_ratings(evaluation, ratings):
    """`ratings` is a list of {"skill": <Skill instance>, "rating": int,
    "comment": str}. Replace-all semantics — the same pattern used
    throughout this codebase for M2M-shaped input (e.g.
    Opportunity.required_skills.set(...)) — simpler and safer than partial
    nested CRUD for a small, employer-authored list. Only skills already
    tagged on one of the opportunity's own tasks may be rated; duplicates
    within one call are rejected rather than silently collapsed."""
    if evaluation.status == ExperienceEvaluation.Status.SUBMITTED:
        raise EvaluationLockedError("This evaluation has already been submitted and is locked.")

    valid_skill_ids = {s.pk for s in evaluation.participation.demonstrated_skills()}
    seen_skill_ids = set()
    for item in ratings:
        skill_id = item["skill"].pk
        if skill_id not in valid_skill_ids:
            raise InvalidSkillForEvaluationError(
                f"'{item['skill'].name}' is not a skill associated with this opportunity."
            )
        if skill_id in seen_skill_ids:
            raise InvalidSkillForEvaluationError(
                f"'{item['skill'].name}' was rated more than once in the same request."
            )
        seen_skill_ids.add(skill_id)

    evaluation.skill_evaluations.all().delete()
    ExperienceEvaluationSkill.objects.bulk_create(
        [
            ExperienceEvaluationSkill(
                evaluation=evaluation,
                skill=item["skill"],
                rating=item["rating"],
                comment=item.get("comment", ""),
            )
            for item in ratings
        ]
    )
    return evaluation.skill_evaluations.all()
