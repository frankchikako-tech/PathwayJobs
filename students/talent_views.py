from django.shortcuts import get_object_or_404
from rest_framework import status
from rest_framework.exceptions import ValidationError
from rest_framework.pagination import PageNumberPagination
from rest_framework.response import Response
from rest_framework.views import APIView

from accounts.models import User
from core.permissions import IsEmployerRole

from .models import SavedCandidate, StudentProfile
from .queries import filter_and_sort_talent
from .talent_serializers import TalentCardSerializer


def _require_employer(request):
    return getattr(request.user, "employer_profile", None)


SUSPENDED_DETAIL = "Your company's account is suspended. Contact PathwayJobs staff for details."


class TalentDiscoveryAPIView(APIView):
    """GET /api/talent/ — employer-role only. Query params: q, skills
    (comma-separated names), skill_match (any|default / all), work_mode,
    availability, employment_interest, education_field, country, city,
    min_completeness, sort (recent|completeness), page.

    Deliberately a plain APIView, not a ListAPIView — filter_and_sort_talent
    returns an already-filtered, already-sorted plain list (see
    students/queries.py for why), so this view's only job is to paginate
    and serialize it, using DRF's own paginator (which works on lists, not
    only querysets)."""

    permission_classes = [IsEmployerRole]

    def get(self, request):
        employer = _require_employer(request)
        if employer is not None and employer.is_suspended:
            return Response({"detail": SUSPENDED_DETAIL}, status=status.HTTP_403_FORBIDDEN)
        profiles, skill_match, sort = filter_and_sort_talent(request.query_params)

        paginator = PageNumberPagination()
        paginator.page_size = 20
        page = paginator.paginate_queryset(profiles, request, view=self)
        serializer = TalentCardSerializer(page, many=True)
        response = paginator.get_paginated_response(serializer.data)
        response.data["skill_match"] = skill_match
        response.data["sort"] = sort
        return response


class SaveCandidateAPIView(APIView):
    permission_classes = [IsEmployerRole]

    def post(self, request, username):
        employer = _require_employer(request)
        if employer is None:
            raise ValidationError("Create a company profile before saving candidates.")
        if employer.is_suspended:
            return Response({"detail": SUSPENDED_DETAIL}, status=status.HTTP_403_FORBIDDEN)
        student = get_object_or_404(User, username=username, role=User.Role.STUDENT)
        _, created = SavedCandidate.objects.get_or_create(employer=employer, student=student)
        return Response(
            {"saved": True}, status=status.HTTP_201_CREATED if created else status.HTTP_200_OK
        )


class UnsaveCandidateAPIView(APIView):
    permission_classes = [IsEmployerRole]

    def post(self, request, username):
        employer = _require_employer(request)
        if employer is None:
            raise ValidationError("Create a company profile before managing saved candidates.")
        student = get_object_or_404(User, username=username, role=User.Role.STUDENT)
        SavedCandidate.objects.filter(employer=employer, student=student).delete()
        return Response({"saved": False}, status=status.HTTP_200_OK)


class SavedCandidateListAPIView(APIView):
    """GET /api/talent/saved/ — the employer's own saved candidates only;
    ownership is the queryset (`employer=<caller's own Employer>`), same
    pattern as every other employer-scoped list in this project.

    A SavedCandidate can only ever exist for a student who already has a
    profile (saving happens from a discovery result or a public profile
    page, both of which require one) — so this fetches profiles directly
    rather than one get_or_create() per saved row, avoiding N+1."""

    permission_classes = [IsEmployerRole]

    def get(self, request):
        employer = _require_employer(request)
        if employer is None:
            raise ValidationError("Create a company profile before viewing saved candidates.")
        saved = list(SavedCandidate.objects.filter(employer=employer))
        student_ids = [s.student_id for s in saved]

        profiles_by_user_id = {
            p.user_id: p
            for p in StudentProfile.objects.filter(user_id__in=student_ids)
            .select_related("user")
            .prefetch_related(
                "education",
                "skills__skill",
                "projects__skills_used",
                "experiences__skills_used",
                "certifications",
            )
        }
        # Preserve save order (most recently saved first), not profile
        # update order.
        profiles = [
            profiles_by_user_id[s.student_id] for s in saved if s.student_id in profiles_by_user_id
        ]

        paginator = PageNumberPagination()
        paginator.page_size = 20
        page = paginator.paginate_queryset(profiles, request, view=self)
        serializer = TalentCardSerializer(page, many=True)
        return paginator.get_paginated_response(serializer.data)
