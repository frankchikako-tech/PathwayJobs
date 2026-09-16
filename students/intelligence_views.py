from django.http import Http404
from django.shortcuts import get_object_or_404
from rest_framework import status
from rest_framework.response import Response
from rest_framework.views import APIView

from applications.models import Application
from core.permissions import IsEmployerRole, IsStudentRole
from opportunities.models import Opportunity
from opportunities.queries import published_queryset

from .intelligence import build_comparison, build_evidence_matrix
from .intelligence_serializers import ComparisonInputSerializer, EvidenceMatrixSerializer

INELIGIBLE_CANDIDATE_DETAIL = "One or more selected candidates are not available for comparison."


def _opportunity_visible_to_student(pk, student):
    """An opportunity a student can reasonably see their own match
    against: either it's currently public (published, not staff-disabled
    — same rule every other public discovery surface uses), or the
    student already has a real application to it (so a since-paused/
    closed opportunity they applied to doesn't suddenly 404 on them).
    Never any other opportunity — this is deliberately not a general
    "browse all opportunities" escape hatch."""
    opportunity = published_queryset().filter(pk=pk).first()
    if opportunity is not None:
        return opportunity
    if Application.objects.filter(opportunity_id=pk, student=student).exists():
        return get_object_or_404(Opportunity, pk=pk)
    raise Http404


def _employer_owned_opportunity(request, pk):
    """Same pattern as every other employer-owned-opportunity helper in
    this codebase (experiences/views.py, applications/views.py) — each
    app keeps its own small local copy rather than sharing one, by
    established convention."""
    employer = getattr(request.user, "employer_profile", None)
    return get_object_or_404(Opportunity, pk=pk, employer=employer)


def _applicant_student(opportunity, student_pk):
    """The one eligibility rule for Talent Intelligence: the candidate
    must have a real `Application` to *this* opportunity — the same
    condition `EmployerApplicationDetailView` already uses to grant full
    candidate-profile access (Phase 2.4/2.5), not a new, looser rule. A
    student who was only ever discovered/saved but never applied 404s
    here, same "never confirm existence" convention as everywhere else."""
    application = get_object_or_404(
        Application.objects.select_related("student"),
        opportunity=opportunity,
        student_id=student_pk,
    )
    return application.student


class CandidateIntelligenceAPIView(APIView):
    """GET /api/employers/me/opportunities/<pk>/candidates/<student_pk>/intelligence/"""

    permission_classes = [IsEmployerRole]

    def get(self, request, pk, student_pk):
        opportunity = _employer_owned_opportunity(request, pk)
        student = _applicant_student(opportunity, student_pk)
        matrix = build_evidence_matrix(opportunity, student, viewer_user=request.user)
        if matrix is None:
            raise Http404
        return Response(EvidenceMatrixSerializer(matrix).data)


class MyOpportunityMatchAPIView(APIView):
    """GET /api/students/me/opportunities/<pk>/match/ — a student's own
    evidence-based match against one opportunity, using the exact same
    `build_evidence_matrix` the employer view uses (student_user ==
    viewer_user, which `build_evidence_profile` already treats as the
    full-access owner view — no new privacy logic needed). Never accepts
    a candidate ID: the candidate is always `request.user`, so there is
    no ID-guessing surface here at all."""

    permission_classes = [IsStudentRole]

    def get(self, request, pk):
        opportunity = _opportunity_visible_to_student(pk, request.user)
        matrix = build_evidence_matrix(opportunity, request.user, viewer_user=request.user)
        if matrix is None:
            raise Http404
        return Response(EvidenceMatrixSerializer(matrix).data)


class CandidateComparisonAPIView(APIView):
    """POST /api/employers/me/opportunities/<pk>/compare/ — body:
    {"student_ids": [...]}. Candidate count and shape are validated by
    `ComparisonInputSerializer` before any candidate is resolved; each
    candidate's eligibility (a real application to *this* opportunity) is
    then re-checked individually — if any one fails, the whole request is
    rejected with one generic message, never a partial result that would
    reveal which id was the problem (see the Phase 3.2 brief's Section 52
    on comparison privacy)."""

    permission_classes = [IsEmployerRole]

    def post(self, request, pk):
        opportunity = _employer_owned_opportunity(request, pk)
        input_serializer = ComparisonInputSerializer(data=request.data)
        input_serializer.is_valid(raise_exception=True)

        students = []
        for student_id in input_serializer.validated_data["student_ids"]:
            try:
                students.append(_applicant_student(opportunity, student_id))
            except Http404:
                return Response(
                    {"detail": INELIGIBLE_CANDIDATE_DETAIL}, status=status.HTTP_400_BAD_REQUEST
                )

        matrices = build_comparison(opportunity, students, viewer_user=request.user)
        if matrices is None:
            return Response(
                {"detail": INELIGIBLE_CANDIDATE_DETAIL}, status=status.HTTP_400_BAD_REQUEST
            )

        return Response(
            {
                "opportunity_id": opportunity.pk,
                "opportunity_title": opportunity.title,
                "candidates": EvidenceMatrixSerializer(matrices, many=True).data,
            }
        )
