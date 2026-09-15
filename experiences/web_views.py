"""Server-rendered views for experience management (employer-facing,
nested under their own opportunity) and experience participation
(student-facing, reached from the student's own dashboard/application).
Ownership follows the same pattern used throughout opportunities/,
applications/, and assessments/: the employer side always derives its
Opportunity from request.user.employer_profile, the student side always
derives its ExperienceParticipation from request.user — never from an ID
supplied by the client.
"""

from django.contrib import messages
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.views import View

from accounts.models import User
from applications.models import Application
from assessments.models import AssessmentAttempt
from core.mixins import RoleRequiredMixin
from employers.web_views import EmployerRoleRequiredMixin
from opportunities.models import Opportunity
from verification.models import EvidenceVerification
from verification.queries import active_verifications_by_source_id
from verification.services import confirm_by_employer

from .forms import ExperienceEvaluationForm, ExperienceTaskForm, TaskSubmissionForm
from .models import ExperienceEvaluation, ExperienceParticipation, ExperienceTask, TaskSubmission
from .services import (
    CapacityExceededError,
    DuplicateParticipationError,
    EmptySubmissionError,
    EvaluationLockedError,
    EvaluationNotEligibleError,
    InvalidParticipationStateError,
    InvalidSkillForEvaluationError,
    InvalidTransitionError,
    NotEligibleForAcceptanceError,
    TasksFrozenError,
    accept_applicant_into_experience,
    ensure_tasks_editable,
    get_or_create_draft_evaluation,
    mark_submission_reviewed,
    save_task_draft,
    submit_evaluation,
    submit_task,
    transition_participation_status,
    update_evaluation_draft,
)


class StudentRoleRequiredMixin(RoleRequiredMixin):
    required_role = User.Role.STUDENT


# --- Employer ---


def _employer_owned_experience_opportunity(request, pk):
    employer = getattr(request.user, "employer_profile", None)
    opportunity = get_object_or_404(Opportunity, pk=pk, employer=employer)
    if opportunity.opportunity_type != Opportunity.OpportunityType.EXPERIENCE:
        raise Http404
    return opportunity


class ExperienceManageView(EmployerRoleRequiredMixin, View):
    def get(self, request, pk):
        opportunity = _employer_owned_experience_opportunity(request, pk)
        tasks = opportunity.experience_tasks.all()
        participants = ExperienceParticipation.objects.filter(
            opportunity=opportunity
        ).select_related("student")
        pending_applications = (
            Application.objects.filter(opportunity=opportunity)
            .exclude(status__in=[Application.Status.REJECTED, Application.Status.WITHDRAWN])
            .exclude(experience_participation__isnull=False)
            .select_related("student")
        )
        return render(
            request,
            "experiences/manage.html",
            {
                "opportunity": opportunity,
                "tasks": tasks,
                "participants": participants,
                "pending_applications": pending_applications,
                "places_taken": sum(
                    1 for p in participants if p.status in ("accepted", "in_progress")
                ),
            },
        )


class TaskCreateView(EmployerRoleRequiredMixin, View):
    def get(self, request, pk):
        opportunity = _employer_owned_experience_opportunity(request, pk)
        form = ExperienceTaskForm()
        return render(
            request,
            "experiences/task_form.html",
            {"form": form, "opportunity": opportunity, "task": None},
        )

    def post(self, request, pk):
        opportunity = _employer_owned_experience_opportunity(request, pk)
        try:
            ensure_tasks_editable(opportunity)
        except TasksFrozenError as exc:
            messages.error(request, str(exc))
            return redirect("experience-manage", pk=opportunity.pk)
        form = ExperienceTaskForm(request.POST)
        if form.is_valid():
            task = form.save(commit=False)
            task.opportunity = opportunity
            task.order = opportunity.experience_tasks.count()
            task.save()
            form.save_skills(task)
            messages.success(request, "Task added.")
            return redirect("experience-manage", pk=opportunity.pk)
        return render(
            request,
            "experiences/task_form.html",
            {"form": form, "opportunity": opportunity, "task": None},
            status=400,
        )


class TaskEditView(EmployerRoleRequiredMixin, View):
    def get(self, request, pk, task_pk):
        opportunity = _employer_owned_experience_opportunity(request, pk)
        task = get_object_or_404(ExperienceTask, pk=task_pk, opportunity=opportunity)
        form = ExperienceTaskForm(instance=task)
        return render(
            request,
            "experiences/task_form.html",
            {"form": form, "opportunity": opportunity, "task": task},
        )

    def post(self, request, pk, task_pk):
        opportunity = _employer_owned_experience_opportunity(request, pk)
        task = get_object_or_404(ExperienceTask, pk=task_pk, opportunity=opportunity)
        try:
            ensure_tasks_editable(opportunity)
        except TasksFrozenError as exc:
            messages.error(request, str(exc))
            return redirect("experience-manage", pk=opportunity.pk)
        form = ExperienceTaskForm(request.POST, instance=task)
        if form.is_valid():
            obj = form.save()
            form.save_skills(obj)
            messages.success(request, "Task updated.")
            return redirect("experience-manage", pk=opportunity.pk)
        return render(
            request,
            "experiences/task_form.html",
            {"form": form, "opportunity": opportunity, "task": task},
            status=400,
        )


class TaskDeleteView(EmployerRoleRequiredMixin, View):
    def post(self, request, pk, task_pk):
        opportunity = _employer_owned_experience_opportunity(request, pk)
        task = get_object_or_404(ExperienceTask, pk=task_pk, opportunity=opportunity)
        try:
            ensure_tasks_editable(opportunity)
            task.delete()
            messages.success(request, "Task removed.")
        except TasksFrozenError as exc:
            messages.error(request, str(exc))
        return redirect("experience-manage", pk=opportunity.pk)


class TaskMoveView(EmployerRoleRequiredMixin, View):
    def post(self, request, pk, task_pk, direction):
        opportunity = _employer_owned_experience_opportunity(request, pk)
        try:
            ensure_tasks_editable(opportunity)
        except TasksFrozenError as exc:
            messages.error(request, str(exc))
            return redirect("experience-manage", pk=opportunity.pk)
        task = get_object_or_404(ExperienceTask, pk=task_pk, opportunity=opportunity)
        ordered = list(opportunity.experience_tasks.all())
        index = ordered.index(task)
        neighbor = None
        if direction == "up" and index > 0:
            neighbor = ordered[index - 1]
        elif direction == "down" and index < len(ordered) - 1:
            neighbor = ordered[index + 1]
        if neighbor is not None:
            task.order, neighbor.order = neighbor.order, task.order
            task.save(update_fields=["order", "updated_at"])
            neighbor.save(update_fields=["order", "updated_at"])
        return redirect("experience-manage", pk=opportunity.pk)


class AcceptApplicantView(EmployerRoleRequiredMixin, View):
    """POST /opportunities/<pk>/applicants/<app_pk>/accept-experience/ —
    reached from the existing applicant list/detail pages (applications
    app templates), not a new applicant-browsing page of its own. This is
    the one place an Application becomes an ExperienceParticipation."""

    def post(self, request, pk, app_pk):
        employer = getattr(request.user, "employer_profile", None)
        opportunity = get_object_or_404(Opportunity, pk=pk, employer=employer)
        application = get_object_or_404(Application, pk=app_pk, opportunity=opportunity)
        try:
            accept_applicant_into_experience(application, actor=request.user)
            messages.success(
                request, f"{application.student.username} accepted into the experience."
            )
        except NotEligibleForAcceptanceError as exc:
            for reason in exc.reasons:
                messages.error(request, reason)
        except (CapacityExceededError, DuplicateParticipationError) as exc:
            messages.error(request, str(exc))
        return redirect("application-candidate-detail", pk=pk, app_pk=app_pk)


def _task_submission_pairs(participation):
    """[(task, submission_or_None), ...] — pre-joined here because, as
    applications/web_views.py's status_summary already notes, Django
    templates can't do dynamic dict-key lookup (`{{ d.task.pk }}` looks up
    the literal key "task.pk", not the loop variable's value)."""
    submissions_by_task_id = {
        s.task_id: s for s in participation.task_submissions.select_related("task", "reviewed_by")
    }
    return [
        (task, submissions_by_task_id.get(task.pk))
        for task in participation.opportunity.experience_tasks.all()
    ]


def _participation_verification_context(participation, task_pairs):
    """Batched, read-only lookup of active verification badges for a
    participation page — one query for the participation itself, one for
    all of its task submissions, never one query per row (see
    verification/queries.py). Each submission's verification is attached
    directly onto the submission object as `.verification` (same
    pre-joined-in-the-view pattern `_task_submission_pairs` already uses)
    rather than handed to the template as a separate dict — Django
    templates can't do dynamic dict-key lookup keyed by a loop variable."""
    participation_verification = active_verifications_by_source_id(
        EvidenceVerification.SourceType.EXPERIENCE_PARTICIPATION, [participation.pk]
    ).get(participation.pk)
    submission_ids = [submission.pk for _, submission in task_pairs if submission is not None]
    submission_verifications = active_verifications_by_source_id(
        EvidenceVerification.SourceType.TASK_SUBMISSION, submission_ids
    )
    for _, submission in task_pairs:
        if submission is not None:
            submission.verification = submission_verifications.get(submission.pk)
    return participation_verification


class ParticipationDetailView(EmployerRoleRequiredMixin, View):
    def get(self, request, pk, participation_pk):
        opportunity = _employer_owned_experience_opportunity(request, pk)
        participation = get_object_or_404(
            ExperienceParticipation.objects.select_related("student", "application"),
            pk=participation_pk,
            opportunity=opportunity,
        )
        submitted, total, percent = participation.progress()
        evaluation = ExperienceEvaluation.objects.filter(participation=participation).first()
        task_pairs = _task_submission_pairs(participation)
        participation_verification = _participation_verification_context(participation, task_pairs)
        return render(
            request,
            "experiences/participation_detail.html",
            {
                "opportunity": opportunity,
                "participation": participation,
                "task_pairs": task_pairs,
                "progress_submitted": submitted,
                "progress_total": total,
                "progress_percent": percent,
                "is_employer_view": True,
                "evaluation": evaluation,
                "participation_verification": participation_verification,
            },
        )


class ParticipationActionView(EmployerRoleRequiredMixin, View):
    ACTION_TARGET_STATUS = {
        "start": ExperienceParticipation.Status.IN_PROGRESS,
        "complete": ExperienceParticipation.Status.COMPLETED,
        "cancel": ExperienceParticipation.Status.CANCELLED,
    }

    def post(self, request, pk, participation_pk, action):
        opportunity = _employer_owned_experience_opportunity(request, pk)
        participation = get_object_or_404(
            ExperienceParticipation, pk=participation_pk, opportunity=opportunity
        )
        target_status = self.ACTION_TARGET_STATUS.get(action)
        if target_status is None:
            messages.error(request, f"Unknown action '{action}'.")
        else:
            try:
                transition_participation_status(participation, target_status, actor=request.user)
                messages.success(
                    request, f"Participation is now {participation.get_status_display().lower()}."
                )
            except InvalidTransitionError as exc:
                messages.error(request, str(exc))
        return redirect("experience-participation-detail", pk=pk, participation_pk=participation_pk)


class SubmissionReviewView(EmployerRoleRequiredMixin, View):
    def post(self, request, pk, participation_pk, submission_pk):
        opportunity = _employer_owned_experience_opportunity(request, pk)
        participation = get_object_or_404(
            ExperienceParticipation, pk=participation_pk, opportunity=opportunity
        )
        submission = get_object_or_404(
            TaskSubmission, pk=submission_pk, participation=participation
        )
        mark_submission_reviewed(submission, reviewer=request.user)
        messages.success(request, "Marked as reviewed.")
        return redirect("experience-participation-detail", pk=pk, participation_pk=participation_pk)


class ParticipationVerifyView(EmployerRoleRequiredMixin, View):
    """POST .../participants/<participation_pk>/verify/ — the "Confirm
    evidence" action from the participant detail page. Ownership comes
    entirely from `_employer_owned_experience_opportunity` +
    `get_object_or_404(..., opportunity=opportunity)`, never from a
    client-supplied ID."""

    def post(self, request, pk, participation_pk):
        opportunity = _employer_owned_experience_opportunity(request, pk)
        participation = get_object_or_404(
            ExperienceParticipation, pk=participation_pk, opportunity=opportunity
        )
        confirm_by_employer(
            EvidenceVerification.SourceType.EXPERIENCE_PARTICIPATION,
            participation,
            actor=request.user,
        )
        messages.success(
            request,
            "You've confirmed this experience occurred within your relationship with the "
            "student. This is employer confirmation, not independent verification by "
            "PathwayJobs.",
        )
        return redirect("experience-participation-detail", pk=pk, participation_pk=participation_pk)


class SubmissionVerifyView(EmployerRoleRequiredMixin, View):
    """POST .../submissions/<submission_pk>/verify/ — same "Confirm
    evidence" action, scoped to one submitted work sample."""

    def post(self, request, pk, participation_pk, submission_pk):
        opportunity = _employer_owned_experience_opportunity(request, pk)
        participation = get_object_or_404(
            ExperienceParticipation, pk=participation_pk, opportunity=opportunity
        )
        submission = get_object_or_404(
            TaskSubmission, pk=submission_pk, participation=participation
        )
        confirm_by_employer(
            EvidenceVerification.SourceType.TASK_SUBMISSION, submission, actor=request.user
        )
        messages.success(request, "You've confirmed this work sample.")
        return redirect("experience-participation-detail", pk=pk, participation_pk=participation_pk)


class EvaluationView(EmployerRoleRequiredMixin, View):
    """GET/POST /opportunities/<pk>/experience/participants/<participation_pk>/evaluation/
    — shows evidence (tasks, submissions, assessment result if any)
    alongside the draft evaluation form, or the locked submitted
    evaluation once SUBMITTED. GET auto-creates the DRAFT row on first
    visit — harmless, an empty draft is not evidence of anything — once
    the participation is eligible (COMPLETED); if not yet eligible,
    redirects back with the reason rather than a bare 404, matching how
    other "not ready yet" states surface elsewhere (e.g.
    assessments/web_views.py::StudentAssessmentStartView)."""

    def get(self, request, pk, participation_pk):
        opportunity = _employer_owned_experience_opportunity(request, pk)
        participation = get_object_or_404(
            ExperienceParticipation.objects.select_related("student", "application"),
            pk=participation_pk,
            opportunity=opportunity,
        )
        try:
            evaluation = get_or_create_draft_evaluation(participation)
        except EvaluationNotEligibleError as exc:
            for reason in exc.reasons:
                messages.error(request, reason)
            return redirect(
                "experience-participation-detail", pk=pk, participation_pk=participation_pk
            )

        form = None
        if evaluation.status == ExperienceEvaluation.Status.DRAFT:
            form = ExperienceEvaluationForm(instance=evaluation)
        return render(
            request,
            "experiences/evaluation_form.html",
            self._context(participation, evaluation, form),
        )

    def post(self, request, pk, participation_pk):
        opportunity = _employer_owned_experience_opportunity(request, pk)
        participation = get_object_or_404(
            ExperienceParticipation, pk=participation_pk, opportunity=opportunity
        )
        evaluation = get_object_or_404(ExperienceEvaluation, participation=participation)

        form = ExperienceEvaluationForm(request.POST, instance=evaluation)
        if not form.is_valid():
            return render(
                request,
                "experiences/evaluation_form.html",
                self._context(participation, evaluation, form),
                status=400,
            )

        try:
            update_evaluation_draft(evaluation, form.cleaned_data)
            self._save_skill_ratings(request, evaluation, participation)
            messages.success(request, "Draft saved.")
        except EvaluationLockedError as exc:
            messages.error(request, str(exc))
        except InvalidSkillForEvaluationError as exc:
            messages.error(request, str(exc))
        return redirect("experience-evaluation", pk=pk, participation_pk=participation_pk)

    def _save_skill_ratings(self, request, evaluation, participation):
        from .services import set_skill_ratings

        demonstrated = participation.demonstrated_skills()
        if not demonstrated:
            return
        ratings = []
        for skill in demonstrated:
            raw = request.POST.get(f"skill_{skill.pk}_rating", "")
            if raw:
                ratings.append(
                    {
                        "skill": skill,
                        "rating": int(raw),
                        "comment": request.POST.get(f"skill_{skill.pk}_comment", ""),
                    }
                )
        set_skill_ratings(evaluation, ratings)

    def _context(self, participation, evaluation, form):
        assessment_attempt = (
            AssessmentAttempt.objects.filter(application=participation.application)
            .select_related("assessment")
            .first()
        )
        existing_by_skill_id = {
            r.skill_id: r for r in evaluation.skill_evaluations.select_related("skill")
        }
        skill_rating_pairs = [
            (skill, existing_by_skill_id.get(skill.pk))
            for skill in participation.demonstrated_skills()
        ]
        return {
            "opportunity": participation.opportunity,
            "participation": participation,
            "evaluation": evaluation,
            "form": form,
            "task_pairs": _task_submission_pairs(participation),
            "assessment_attempt": assessment_attempt,
            "skill_rating_pairs": skill_rating_pairs,
        }


class EvaluationSubmitView(EmployerRoleRequiredMixin, View):
    def post(self, request, pk, participation_pk):
        opportunity = _employer_owned_experience_opportunity(request, pk)
        participation = get_object_or_404(
            ExperienceParticipation, pk=participation_pk, opportunity=opportunity
        )
        evaluation = get_object_or_404(ExperienceEvaluation, participation=participation)
        try:
            submit_evaluation(evaluation, actor=request.user)
            messages.success(request, "Evaluation submitted.")
        except EvaluationLockedError as exc:
            messages.error(request, str(exc))
        except EvaluationNotEligibleError as exc:
            for reason in exc.reasons:
                messages.error(request, reason)
        return redirect("experience-evaluation", pk=pk, participation_pk=participation_pk)


# --- Student ---


class MyExperienceListView(StudentRoleRequiredMixin, View):
    def get(self, request):
        participations = ExperienceParticipation.objects.filter(
            student=request.user
        ).select_related("opportunity", "opportunity__employer")
        return render(
            request, "experiences/my_experiences.html", {"participations": participations}
        )


def _own_participation_or_404(request, participation_pk):
    return get_object_or_404(
        ExperienceParticipation.objects.select_related("opportunity", "opportunity__employer"),
        pk=participation_pk,
        student=request.user,
    )


class MyExperienceDetailView(StudentRoleRequiredMixin, View):
    def get(self, request, participation_pk):
        participation = _own_participation_or_404(request, participation_pk)
        submitted, total, percent = participation.progress()
        # Only ever a SUBMITTED evaluation, same rule as MyEvaluationView —
        # a DRAFT is never revealed to the student, not even its existence.
        evaluation = ExperienceEvaluation.objects.filter(
            participation=participation, status=ExperienceEvaluation.Status.SUBMITTED
        ).first()
        task_pairs = _task_submission_pairs(participation)
        participation_verification = _participation_verification_context(participation, task_pairs)
        return render(
            request,
            "experiences/participation_detail.html",
            {
                "opportunity": participation.opportunity,
                "participation": participation,
                "task_pairs": task_pairs,
                "progress_submitted": submitted,
                "progress_total": total,
                "progress_percent": percent,
                "is_employer_view": False,
                "evaluation": evaluation,
                "participation_verification": participation_verification,
            },
        )


class MyExperienceWithdrawView(StudentRoleRequiredMixin, View):
    def post(self, request, participation_pk):
        participation = _own_participation_or_404(request, participation_pk)
        try:
            transition_participation_status(
                participation, ExperienceParticipation.Status.WITHDRAWN, actor=request.user
            )
            messages.success(request, "You have withdrawn from this experience.")
        except InvalidTransitionError as exc:
            messages.error(request, str(exc))
        return redirect("my-experience-detail", participation_pk=participation_pk)


class TaskSubmitView(StudentRoleRequiredMixin, View):
    def _get_task(self, request, participation_pk, task_pk):
        participation = _own_participation_or_404(request, participation_pk)
        task = get_object_or_404(ExperienceTask, pk=task_pk, opportunity=participation.opportunity)
        return participation, task

    def get(self, request, participation_pk, task_pk):
        participation, task = self._get_task(request, participation_pk, task_pk)
        existing = TaskSubmission.objects.filter(participation=participation, task=task).first()
        initial = {}
        if existing:
            initial = {"text_response": existing.text_response, "link_url": existing.link_url}
        form = TaskSubmissionForm(initial=initial)
        return render(
            request,
            "experiences/task_submit.html",
            {
                "form": form,
                "participation": participation,
                "task": task,
                "existing": existing,
            },
        )

    def post(self, request, participation_pk, task_pk):
        participation, task = self._get_task(request, participation_pk, task_pk)
        form = TaskSubmissionForm(request.POST)
        if not form.is_valid():
            return render(
                request,
                "experiences/task_submit.html",
                {"form": form, "participation": participation, "task": task, "existing": None},
                status=400,
            )

        is_draft = request.POST.get("action") == "draft"
        try:
            if is_draft:
                save_task_draft(
                    participation,
                    task,
                    form.cleaned_data["text_response"],
                    form.cleaned_data["link_url"],
                )
                messages.success(request, "Draft saved.")
            else:
                submit_task(
                    participation,
                    task,
                    form.cleaned_data["text_response"],
                    form.cleaned_data["link_url"],
                    actor=request.user,
                )
                messages.success(request, "Task submitted.")
        except InvalidParticipationStateError as exc:
            messages.error(request, str(exc))
        except EmptySubmissionError as exc:
            messages.error(request, str(exc))
            return render(
                request,
                "experiences/task_submit.html",
                {"form": form, "participation": participation, "task": task, "existing": None},
                status=400,
            )
        return redirect("my-experience-detail", participation_pk=participation_pk)


class MyEvaluationView(StudentRoleRequiredMixin, View):
    """GET /experiences/<participation_pk>/evaluation/ — always 200s for
    the student's own participation (ownership is
    _own_participation_or_404's queryset), showing either the submitted
    evaluation or a "not available yet" empty state. A DRAFT evaluation is
    never fetched here — the queryset filters on status=SUBMITTED, so its
    existence is never revealed to the student either."""

    def get(self, request, participation_pk):
        participation = _own_participation_or_404(request, participation_pk)
        evaluation = (
            ExperienceEvaluation.objects.filter(
                participation=participation, status=ExperienceEvaluation.Status.SUBMITTED
            )
            .prefetch_related("skill_evaluations__skill")
            .first()
        )
        return render(
            request,
            "experiences/my_evaluation.html",
            {
                "opportunity": participation.opportunity,
                "participation": participation,
                "evaluation": evaluation,
            },
        )
