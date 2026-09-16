"""Server-rendered views for the application pipeline: students applying
and tracking their own applications, employers reviewing and moving
applicants through the pipeline for their own opportunities. Ownership is
always derived from request.user (student -> their own applications;
employer -> request.user.employer_profile -> their own opportunities'
applications), never from an ID supplied by the client — the same pattern
used throughout employers/ and opportunities/.
"""

from django.contrib import messages
from django.core.paginator import Paginator
from django.db.models import Count
from django.http import FileResponse, Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.views import View

from accounts.models import User
from assessments.models import Assessment, AssessmentAttempt
from core.mixins import RoleRequiredMixin
from core.models import AuditLog
from employers.web_views import EmployerRoleRequiredMixin
from experiences.services import acceptance_eligibility_reasons
from opportunities.models import Opportunity
from students.models import StudentProfile

from .forms import ApplicationForm, ApplicationNoteForm
from .models import Application
from .services import (
    ALLOWED_TRANSITIONS,
    EMPLOYER_ACTION_TARGET_STATUS,
    AlreadyAppliedError,
    InvalidTransitionError,
    NotEligibleToApplyError,
    create_application,
    transition_application_status,
)

_STATUS_TO_EMPLOYER_ACTION = {v: k for k, v in EMPLOYER_ACTION_TARGET_STATUS.items()}


def _available_employer_actions(application):
    """(action_slug, label) pairs the employer may currently take, derived
    from the same ALLOWED_TRANSITIONS the service enforces — so the
    template can never offer a button that transition_application_status
    would reject. Excludes WITHDRAWN, which is student-only."""
    return [
        (_STATUS_TO_EMPLOYER_ACTION[target], Application.Status(target).label)
        for target in ALLOWED_TRANSITIONS.get(application.status, set())
        if target in _STATUS_TO_EMPLOYER_ACTION
    ]


APPLICANT_PAGE_SIZE = 20


class StudentRoleRequiredMixin(RoleRequiredMixin):
    required_role = User.Role.STUDENT


def _require_employer(request):
    return getattr(request.user, "employer_profile", None)


def _application_timeline(application):
    """Turns raw AuditLog rows (action="application.<status>") into
    human-readable (created_at, label) entries for the shared detail
    template — students shouldn't have to decode "application.under_review"
    themselves."""
    entries = AuditLog.objects.filter(
        target_type="Application", target_id=str(application.pk)
    ).order_by("created_at")
    timeline = []
    for entry in entries:
        status_value = entry.action.split(".", 1)[-1]
        try:
            label = Application.Status(status_value).label
        except ValueError:
            label = entry.action
        timeline.append({"created_at": entry.created_at, "label": label})
    return timeline


class ApplyView(StudentRoleRequiredMixin, View):
    """GET/POST /opportunities/<pk>/apply/ — student-only. Eligibility
    (published, not expired, not already applied) is re-checked server-side
    in applications/services.py regardless of what the template showed."""

    def _get_opportunity(self, pk):
        return get_object_or_404(
            Opportunity, pk=pk, status=Opportunity.Status.PUBLISHED, is_disabled_by_staff=False
        )

    def get(self, request, pk):
        opportunity = self._get_opportunity(pk)
        if Application.objects.filter(opportunity=opportunity, student=request.user).exists():
            return redirect("opportunity-detail", pk=pk)
        form = ApplicationForm()
        profile = getattr(request.user, "student_profile", None)
        return render(
            request,
            "applications/apply_form.html",
            {"form": form, "opportunity": opportunity, "profile": profile},
        )

    def post(self, request, pk):
        opportunity = self._get_opportunity(pk)
        form = ApplicationForm(request.POST, request.FILES)
        if not form.is_valid():
            profile = getattr(request.user, "student_profile", None)
            return render(
                request,
                "applications/apply_form.html",
                {"form": form, "opportunity": opportunity, "profile": profile},
                status=400,
            )
        try:
            application = create_application(
                opportunity=opportunity,
                student=request.user,
                cover_letter=form.cleaned_data["cover_letter"],
                resume=form.cleaned_data.get("resume"),
            )
        except NotEligibleToApplyError as exc:
            for reason in exc.reasons:
                messages.error(request, reason)
            return redirect("opportunity-detail", pk=pk)
        except AlreadyAppliedError as exc:
            messages.error(request, str(exc))
            return redirect("opportunity-detail", pk=pk)

        messages.success(request, "Application submitted successfully.")
        return redirect("application-detail", pk=application.pk)


class MyApplicationListView(StudentRoleRequiredMixin, View):
    """The student's application-tracking dashboard — the smallest useful
    version of one, per the Phase 2.4 brief: a paginated list of the
    student's own applications and their current status. No separate,
    fancier "student dashboard" exists yet."""

    def get(self, request):
        applications = Application.objects.filter(student=request.user).select_related(
            "opportunity", "opportunity__employer"
        )
        paginator = Paginator(applications, APPLICANT_PAGE_SIZE)
        page_obj = paginator.get_page(request.GET.get("page"))
        return render(request, "applications/my_applications.html", {"page_obj": page_obj})


class MyApplicationDetailView(StudentRoleRequiredMixin, View):
    def get(self, request, pk):
        application = get_object_or_404(
            Application.objects.select_related("opportunity", "opportunity__employer"),
            pk=pk,
            student=request.user,
        )
        timeline = _application_timeline(application)
        can_withdraw = Application.Status.WITHDRAWN in ALLOWED_TRANSITIONS.get(
            application.status, set()
        )
        assessment = getattr(application.opportunity, "assessment", None)
        if assessment is not None and assessment.status != Assessment.Status.ACTIVE:
            assessment = None
        experience_participation = getattr(application, "experience_participation", None)
        return render(
            request,
            "applications/application_detail.html",
            {
                "application": application,
                "timeline": timeline,
                "is_employer_view": False,
                "can_withdraw": can_withdraw,
                "assessment": assessment,
                "experience_participation": experience_participation,
            },
        )


class MyApplicationWithdrawView(StudentRoleRequiredMixin, View):
    def post(self, request, pk):
        application = get_object_or_404(Application, pk=pk, student=request.user)
        try:
            transition_application_status(
                application, Application.Status.WITHDRAWN, actor=request.user
            )
            messages.success(request, "Application withdrawn.")
        except InvalidTransitionError as exc:
            messages.error(request, str(exc))
        return redirect("application-detail", pk=pk)


class ApplicationResumeDownloadView(View):
    """The one download path for a resume — never a direct MEDIA_URL link.
    Accessible to the applying student, or the employer who owns the
    opportunity. Everyone else (including an unrelated employer or a
    different student) gets 404, not 403 — this never confirms whether an
    application with this ID even exists to an unauthorized caller."""

    def get(self, request, pk):
        application = get_object_or_404(
            Application.objects.select_related("opportunity__employer"), pk=pk
        )
        employer = getattr(request.user, "employer_profile", None)
        is_owner_student = (
            request.user.is_authenticated and application.student_id == request.user.id
        )
        is_owning_employer = (
            employer is not None and application.opportunity.employer_id == employer.id
        )
        if not (is_owner_student or is_owning_employer):
            raise Http404
        if not application.resume:
            raise Http404
        return FileResponse(
            application.resume.open("rb"),
            as_attachment=True,
            filename=application.resume.name.split("/")[-1],
        )


class EmployerApplicantListView(EmployerRoleRequiredMixin, View):
    """GET /opportunities/<pk>/applicants/ — employer-only, scoped to the
    employer's own opportunity via the same query that fetches it."""

    def get(self, request, pk):
        employer = _require_employer(request)
        opportunity = get_object_or_404(Opportunity, pk=pk, employer=employer)

        applications = Application.objects.filter(opportunity=opportunity).select_related("student")
        status_filter = request.GET.get("status", "")
        if status_filter in Application.Status.values:
            applications = applications.filter(status=status_filter)

        paginator = Paginator(applications, APPLICANT_PAGE_SIZE)
        page_obj = paginator.get_page(request.GET.get("page"))

        # One grouped-count query, not one .count() per status.
        status_counts = {status: 0 for status, _ in Application.Status.choices}
        rows = (
            Application.objects.filter(opportunity=opportunity)
            .values("status")
            .annotate(count=Count("id"))
        )
        for row in rows:
            status_counts[row["status"]] = row["count"]
        # Django templates can't do dynamic dict-key lookup (`{{ d.value }}`
        # looks up the literal key "value", not the loop variable) — so the
        # per-status counts are pre-joined into the template's iterable
        # here instead of leaving the template to attempt that lookup.
        status_summary = [
            (value, label, status_counts[value]) for value, label in Application.Status.choices
        ]

        return render(
            request,
            "applications/applicant_list.html",
            {
                "opportunity": opportunity,
                "page_obj": page_obj,
                "selected_status": status_filter,
                "status_summary": status_summary,
                "total_count": sum(status_counts.values()),
            },
        )


class EmployerApplicationDetailView(EmployerRoleRequiredMixin, View):
    def get(self, request, pk, app_pk):
        employer = _require_employer(request)
        opportunity = get_object_or_404(Opportunity, pk=pk, employer=employer)
        application = get_object_or_404(
            Application.objects.select_related("student"), pk=app_pk, opportunity=opportunity
        )
        timeline = _application_timeline(application)
        note_form = ApplicationNoteForm()

        # Full candidate profile, regardless of the student's general
        # visibility setting — this employer has a recruitment
        # relationship via the application itself, which is a separate
        # authorization path from the public profile page (see
        # students/web_views.py::PublicStudentProfileView). Prefetched in
        # one small batch of queries, not once per related item.
        candidate_profile = (
            StudentProfile.objects.filter(user=application.student)
            .prefetch_related(
                "education",
                "skills__skill",
                "projects__skills_used",
                "experiences__skills_used",
                "certifications",
            )
            .first()
        )

        assessment = getattr(opportunity, "assessment", None)
        assessment_attempt = (
            AssessmentAttempt.objects.filter(application=application)
            .select_related("assessment")
            .first()
        )

        experience_participation = getattr(application, "experience_participation", None)
        can_accept_into_experience = (
            opportunity.opportunity_type == Opportunity.OpportunityType.EXPERIENCE
            and experience_participation is None
            and not acceptance_eligibility_reasons(application)
        )

        return render(
            request,
            "applications/application_detail.html",
            {
                "application": application,
                "opportunity": opportunity,
                "timeline": timeline,
                "is_employer_view": True,
                "note_form": note_form,
                "notes": application.notes.select_related("author"),
                "available_actions": _available_employer_actions(application),
                "candidate_profile": candidate_profile,
                "assessment": assessment,
                "assessment_attempt": assessment_attempt,
                "experience_participation": experience_participation,
                "can_accept_into_experience": can_accept_into_experience,
            },
        )


class EmployerApplicationActionView(EmployerRoleRequiredMixin, View):
    def post(self, request, pk, app_pk, action):
        employer = _require_employer(request)
        opportunity = get_object_or_404(Opportunity, pk=pk, employer=employer)
        application = get_object_or_404(Application, pk=app_pk, opportunity=opportunity)

        target_status = EMPLOYER_ACTION_TARGET_STATUS.get(action)
        if target_status is None:
            messages.error(request, f"Unknown action '{action}'.")
            return redirect("application-candidate-detail", pk=pk, app_pk=app_pk)
        try:
            transition_application_status(application, target_status, actor=request.user)
            messages.success(request, f"Application moved to {application.get_status_display()}.")
        except InvalidTransitionError as exc:
            messages.error(request, str(exc))
        return redirect("application-candidate-detail", pk=pk, app_pk=app_pk)


class EmployerApplicationNoteCreateView(EmployerRoleRequiredMixin, View):
    def post(self, request, pk, app_pk):
        employer = _require_employer(request)
        opportunity = get_object_or_404(Opportunity, pk=pk, employer=employer)
        application = get_object_or_404(Application, pk=app_pk, opportunity=opportunity)

        form = ApplicationNoteForm(request.POST)
        if form.is_valid():
            application.notes.create(author=request.user, text=form.cleaned_data["text"])
            messages.success(request, "Note added.")
        return redirect("application-candidate-detail", pk=pk, app_pk=app_pk)
