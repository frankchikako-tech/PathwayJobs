from django.db import IntegrityError
from django.http import Http404
from rest_framework import generics, permissions
from rest_framework.exceptions import ValidationError

from core.permissions import IsStudentRole
from saved_searches.services import check_new_discoverable_student

from .models import Certification, Education, Experience, Project, StudentProfile, StudentSkill
from .queries import get_or_create_profile, is_currently_discoverable
from .serializers import (
    CandidateProfileSerializer,
    CertificationSerializer,
    EducationSerializer,
    ExperienceSerializer,
    ProjectSerializer,
    StudentProfileSerializer,
    StudentSkillSerializer,
)


class MyProfileView(generics.RetrieveUpdateAPIView):
    """GET/PATCH own profile — auto-created on first access, same as the
    web layer (see students/web_views.py's module docstring for why this
    differs from Employer's explicit-create pattern)."""

    serializer_class = StudentProfileSerializer
    permission_classes = [IsStudentRole]

    def get_object(self):
        return get_or_create_profile(self.request.user)

    def perform_update(self, serializer):
        was_discoverable = is_currently_discoverable(serializer.instance)
        serializer.save()
        check_new_discoverable_student(serializer.instance, was_discoverable)


class _OwnedSectionListCreateView(generics.ListCreateAPIView):
    """Shared base for the four structurally-identical child resources.
    Ownership is the queryset — never a client-supplied student/profile
    ID — so another student's records are simply not in scope, not
    filtered out after the fact."""

    permission_classes = [IsStudentRole]
    model = None

    def get_queryset(self):
        profile = get_or_create_profile(self.request.user)
        return self.model.objects.filter(student_profile=profile)

    def perform_create(self, serializer):
        profile = get_or_create_profile(self.request.user)
        serializer.save(student_profile=profile)


class _OwnedSectionDetailView(generics.RetrieveUpdateDestroyAPIView):
    permission_classes = [IsStudentRole]
    model = None

    def get_queryset(self):
        profile = get_or_create_profile(self.request.user)
        return self.model.objects.filter(student_profile=profile)


class EducationListCreateView(_OwnedSectionListCreateView):
    serializer_class = EducationSerializer
    model = Education


class EducationDetailView(_OwnedSectionDetailView):
    serializer_class = EducationSerializer
    model = Education


class ProjectListCreateView(_OwnedSectionListCreateView):
    serializer_class = ProjectSerializer
    model = Project


class ProjectDetailView(_OwnedSectionDetailView):
    serializer_class = ProjectSerializer
    model = Project


class ExperienceListCreateView(_OwnedSectionListCreateView):
    serializer_class = ExperienceSerializer
    model = Experience


class ExperienceDetailView(_OwnedSectionDetailView):
    serializer_class = ExperienceSerializer
    model = Experience


class CertificationListCreateView(_OwnedSectionListCreateView):
    serializer_class = CertificationSerializer
    model = Certification


class CertificationDetailView(_OwnedSectionDetailView):
    serializer_class = CertificationSerializer
    model = Certification


class StudentSkillListCreateView(generics.ListCreateAPIView):
    serializer_class = StudentSkillSerializer
    permission_classes = [IsStudentRole]

    def get_queryset(self):
        profile = get_or_create_profile(self.request.user)
        return StudentSkill.objects.filter(student_profile=profile).select_related("skill")

    def perform_create(self, serializer):
        profile = get_or_create_profile(self.request.user)
        try:
            serializer.save(student_profile=profile)
        except IntegrityError as exc:
            raise ValidationError("This skill is already on your profile.") from exc


class StudentSkillDetailView(generics.RetrieveUpdateDestroyAPIView):
    serializer_class = StudentSkillSerializer
    permission_classes = [IsStudentRole]

    def get_queryset(self):
        profile = get_or_create_profile(self.request.user)
        return StudentSkill.objects.filter(student_profile=profile).select_related("skill")


class PublicStudentProfileAPIView(generics.RetrieveAPIView):
    """GET /api/students/<username>/ — public if visibility=PUBLIC, or the
    owner viewing their own. Anyone else gets 404, not 403 — a private
    profile's existence isn't confirmed to an unauthorized caller, same
    rule as PublicStudentProfileView (web)."""

    serializer_class = CandidateProfileSerializer
    permission_classes = [permissions.AllowAny]
    lookup_field = "user__username"
    lookup_url_kwarg = "username"
    queryset = StudentProfile.objects.all()

    def get_object(self):
        obj = super().get_object()
        is_owner = self.request.user.is_authenticated and self.request.user.id == obj.user_id
        if obj.visibility != StudentProfile.Visibility.PUBLIC and not is_owner:
            raise Http404
        return obj
