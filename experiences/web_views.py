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
from core.mixins import RoleRequiredMixin
from employers.web_views import EmployerRoleRequiredMixin
from opportunities.models import Opportunity

from .forms import ExperienceTaskForm, TaskSubmissionForm
from .models import ExperienceParticipation, ExperienceTask, TaskSubmission
from .services import (
    CapacityExceededError,
    DuplicateParticipationError,
    EmptySubmissionError,
    InvalidParticipationStateError,
    InvalidTransitionError,
    NotEligibleForAcceptanceError,
    TasksFrozenError,
    accept_applicant_into_experience,
    ensure_tasks_editable,
    mark_submission_reviewed,
    save_task_draft,
    submit_task,
    transition_participation_status,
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


class ParticipationDetailView(EmployerRoleRequiredMixin, View):
    def get(self, request, pk, participation_pk):
        opportunity = _employer_owned_experience_opportunity(request, pk)
        participation = get_object_or_404(
            ExperienceParticipation.objects.select_related("student", "application"),
            pk=participation_pk,
            opportunity=opportunity,
        )
        submitted, total, percent = participation.progress()
        return render(
            request,
            "experiences/participation_detail.html",
            {
                "opportunity": opportunity,
                "participation": participation,
                "task_pairs": _task_submission_pairs(participation),
                "progress_submitted": submitted,
                "progress_total": total,
                "progress_percent": percent,
                "is_employer_view": True,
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
        return render(
            request,
            "experiences/participation_detail.html",
            {
                "opportunity": participation.opportunity,
                "participation": participation,
                "task_pairs": _task_submission_pairs(participation),
                "progress_submitted": submitted,
                "progress_total": total,
                "progress_percent": percent,
                "is_employer_view": False,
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
