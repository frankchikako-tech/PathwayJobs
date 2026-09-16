"""Server-rendered Employer Talent Intelligence views (Phase 3.2) —
employer-only, nested under their own opportunity, mirroring
experiences/web_views.py's ownership pattern exactly.
"""

from django.contrib import messages
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views import View

from accounts.models import User
from applications.models import Application
from core.mixins import RoleRequiredMixin
from employers.web_views import EmployerRoleRequiredMixin
from opportunities.models import Opportunity
from opportunities.queries import published_queryset

from .intelligence import MAX_COMPARISON_CANDIDATES, build_comparison, build_evidence_matrix

INELIGIBLE_CANDIDATE_MESSAGE = "One or more selected candidates are not available for comparison."


class StudentRoleRequiredMixin(RoleRequiredMixin):
    required_role = User.Role.STUDENT


def _opportunity_visible_to_student(pk, student):
    """Same rule as the API's identical helper — see
    students/intelligence_views.py for the full rationale."""
    opportunity = published_queryset().filter(pk=pk).first()
    if opportunity is not None:
        return opportunity
    if Application.objects.filter(opportunity_id=pk, student=student).exists():
        return get_object_or_404(Opportunity, pk=pk)
    raise Http404


def _employer_owned_opportunity(request, pk):
    employer = getattr(request.user, "employer_profile", None)
    return get_object_or_404(Opportunity, pk=pk, employer=employer)


def _applicant_student(opportunity, student_pk):
    """Same eligibility rule as the API — see
    students/intelligence_views.py's identical helper for the full
    rationale."""
    application = get_object_or_404(
        Application.objects.select_related("student"),
        opportunity=opportunity,
        student_id=student_pk,
    )
    return application.student


class MyOpportunityMatchView(StudentRoleRequiredMixin, View):
    """GET /opportunities/<pk>/match/ — a student's own evidence-based
    match against one opportunity. See the API view's identical helper
    for the visibility rule; the candidate is always `request.user`."""

    def get(self, request, pk):
        opportunity = _opportunity_visible_to_student(pk, request.user)
        matrix = build_evidence_matrix(opportunity, request.user, viewer_user=request.user)
        if matrix is None:
            raise Http404
        return render(
            request,
            "students/my_opportunity_match.html",
            {"opportunity": opportunity, "matrix": matrix},
        )


class CandidateIntelligenceView(EmployerRoleRequiredMixin, View):
    def get(self, request, pk, student_pk):
        opportunity = _employer_owned_opportunity(request, pk)
        application = get_object_or_404(
            Application.objects.select_related("student"),
            opportunity=opportunity,
            student_id=student_pk,
        )
        matrix = build_evidence_matrix(opportunity, application.student, viewer_user=request.user)
        if matrix is None:
            raise Http404
        return render(
            request,
            "students/candidate_intelligence.html",
            {
                "opportunity": opportunity,
                "student": application.student,
                "application": application,
                "matrix": matrix,
            },
        )


class ComparisonSelectView(EmployerRoleRequiredMixin, View):
    """GET renders a candidate picker reached from the applicant list;
    POST redirects into the actual comparison results page with the
    selected `student_ids` as a query string. This view does no
    eligibility/limit validation itself — `CandidateComparisonView` is
    the one place that happens, so there's exactly one authoritative
    validation path regardless of how a request arrives there (this form,
    a bookmarked URL, or a hand-crafted one)."""

    def get(self, request, pk):
        opportunity = _employer_owned_opportunity(request, pk)
        applicants = Application.objects.filter(opportunity=opportunity).select_related("student")
        return render(
            request,
            "students/comparison_select.html",
            {
                "opportunity": opportunity,
                "applicants": applicants,
                "max_candidates": MAX_COMPARISON_CANDIDATES,
            },
        )

    def post(self, request, pk):
        _employer_owned_opportunity(request, pk)
        student_ids = request.POST.getlist("student_ids")
        query = "&".join(f"student_ids={student_id}" for student_id in student_ids)
        url = reverse("candidate-comparison", args=[pk])
        return redirect(f"{url}?{query}" if query else url)


class CandidateComparisonView(EmployerRoleRequiredMixin, View):
    def get(self, request, pk):
        opportunity = _employer_owned_opportunity(request, pk)
        raw_ids = request.GET.getlist("student_ids")
        try:
            student_ids = list(dict.fromkeys(int(raw_id) for raw_id in raw_ids))
        except ValueError:
            messages.error(request, "Invalid candidate selection.")
            return redirect("comparison-select", pk=pk)

        if not student_ids:
            messages.error(request, "Select at least one candidate to compare.")
            return redirect("comparison-select", pk=pk)
        if len(student_ids) > MAX_COMPARISON_CANDIDATES:
            messages.error(
                request,
                f"You can compare at most {MAX_COMPARISON_CANDIDATES} candidates at a time.",
            )
            return redirect("comparison-select", pk=pk)

        students = []
        for student_id in student_ids:
            try:
                students.append(_applicant_student(opportunity, student_id))
            except Http404:
                messages.error(request, INELIGIBLE_CANDIDATE_MESSAGE)
                return redirect("comparison-select", pk=pk)

        matrices = build_comparison(opportunity, students, viewer_user=request.user)
        if matrices is None:
            messages.error(request, INELIGIBLE_CANDIDATE_MESSAGE)
            return redirect("comparison-select", pk=pk)

        return render(
            request,
            "students/comparison.html",
            {"opportunity": opportunity, "matrices": matrices},
        )
