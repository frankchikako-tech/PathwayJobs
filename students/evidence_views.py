from django.http import Http404
from django.shortcuts import get_object_or_404
from rest_framework import permissions
from rest_framework.response import Response
from rest_framework.views import APIView

from accounts.models import User

from .evidence import build_evidence_profile
from .evidence_serializers import EvidenceProfileSerializer


class StudentEvidenceAPIView(APIView):
    """GET /api/students/<username>/evidence/ — one endpoint for every
    viewer (student self / authorized employer / anonymous), exactly like
    `PublicStudentProfileAPIView`: the *same* URL, with visibility and
    section content resolved per-viewer inside `build_evidence_profile`,
    never a separate "me" route (a student requesting their own username
    already resolves correctly). `AllowAny` at the permission-class level
    is intentional — `build_evidence_profile` returning `None` (rendered
    as 404) is what actually enforces access, the same "never confirm a
    private profile's existence" pattern as every other student-profile
    endpoint in this codebase."""

    permission_classes = [permissions.AllowAny]

    def get(self, request, username):
        student = get_object_or_404(User, username=username, role=User.Role.STUDENT)
        data = build_evidence_profile(student, request.user)
        if data is None:
            raise Http404
        return Response(EvidenceProfileSerializer(data).data)
