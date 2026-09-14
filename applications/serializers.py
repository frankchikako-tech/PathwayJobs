from django.urls import reverse
from rest_framework import serializers

from accounts.models import User
from students.serializers import CandidateProfileSerializer

from .models import Application, ApplicationNote


class OpportunityMiniSerializer(serializers.Serializer):
    id = serializers.IntegerField()
    title = serializers.CharField()
    opportunity_type = serializers.CharField()
    employer_name = serializers.CharField(source="employer.name")


class StudentMiniSerializer(serializers.ModelSerializer):
    """Identity fields only — no password/token fields, nothing beyond the
    bare User model. The actual recruitment-relevant profile data (skills,
    education, projects, etc.) comes from `candidate_profile` on
    EmployerApplicationSerializer below, via students/serializers.py."""

    class Meta:
        model = User
        fields = ["id", "username", "email"]
        read_only_fields = fields


class ApplicationNoteSerializer(serializers.ModelSerializer):
    author_username = serializers.CharField(source="author.username", read_only=True)

    class Meta:
        model = ApplicationNote
        fields = ["id", "author_username", "text", "created_at"]
        read_only_fields = ["id", "author_username", "created_at"]


class StudentApplicationSerializer(serializers.ModelSerializer):
    """The student's own view of their application. Never includes
    ApplicationNote — those are employer-private, and this serializer has
    no field for them at all."""

    opportunity = OpportunityMiniSerializer(read_only=True)
    resume_url = serializers.SerializerMethodField()

    class Meta:
        model = Application
        fields = [
            "id",
            "opportunity",
            "status",
            "cover_letter",
            "resume_url",
            "submitted_at",
            "updated_at",
            "withdrawn_at",
        ]
        read_only_fields = fields

    def get_resume_url(self, obj):
        if not obj.resume:
            return None
        request = self.context.get("request")
        path = reverse("api-application-resume", args=[obj.pk])
        return request.build_absolute_uri(path) if request else path


class ApplicationCreateSerializer(serializers.ModelSerializer):
    class Meta:
        model = Application
        fields = ["cover_letter", "resume"]


class EmployerApplicationSerializer(serializers.ModelSerializer):
    """Employer-facing candidate detail. Includes private notes and the
    full candidate profile — this serializer must never be reused on a
    student-facing endpoint. `candidate_profile` deliberately ignores the
    student's general visibility setting: this employer has a recruitment
    relationship via the application itself, the same separate
    authorization path used by the web candidate-detail view (see
    applications/web_views.py::EmployerApplicationDetailView). May be
    `None` if the student never created a profile."""

    student = StudentMiniSerializer(read_only=True)
    resume_url = serializers.SerializerMethodField()
    notes = ApplicationNoteSerializer(many=True, read_only=True)
    candidate_profile = serializers.SerializerMethodField()

    class Meta:
        model = Application
        fields = [
            "id",
            "student",
            "candidate_profile",
            "status",
            "cover_letter",
            "resume_url",
            "submitted_at",
            "updated_at",
            "notes",
        ]
        read_only_fields = fields

    def get_candidate_profile(self, obj):
        profile = getattr(obj.student, "student_profile", None)
        if profile is None:
            return None
        return CandidateProfileSerializer(profile).data

    def get_resume_url(self, obj):
        if not obj.resume:
            return None
        request = self.context.get("request")
        path = reverse("api-application-resume", args=[obj.pk])
        return request.build_absolute_uri(path) if request else path
