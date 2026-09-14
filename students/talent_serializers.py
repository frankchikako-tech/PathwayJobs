from rest_framework import serializers

from .models import StudentProfile


class TalentCardSerializer(serializers.ModelSerializer):
    """Discovery-result card — deliberately lighter than
    CandidateProfileSerializer (Phase 2.5), which returns full nested
    education/projects/experience/certifications for a single candidate
    already in a recruitment relationship. A search results page shows
    many of these at once, so it carries counts, not full lists — the
    full profile is one click away at the public profile URL. No email or
    other contact detail here; see ARCHITECTURE.md's privacy notes."""

    username = serializers.CharField(source="user.username", read_only=True)
    skills = serializers.SerializerMethodField()
    education_count = serializers.SerializerMethodField()
    project_count = serializers.SerializerMethodField()
    experience_count = serializers.SerializerMethodField()
    profile_completeness = serializers.SerializerMethodField()

    class Meta:
        model = StudentProfile
        fields = [
            "username",
            "headline",
            "city",
            "country",
            "skills",
            "education_count",
            "project_count",
            "experience_count",
            "work_mode_preference",
            "employment_interest",
            "availability",
            "profile_completeness",
            "updated_at",
        ]
        read_only_fields = fields

    def get_skills(self, obj):
        return [s.skill.name for s in obj.skills.all()]

    def get_education_count(self, obj):
        return len(obj.education.all())

    def get_project_count(self, obj):
        return len(obj.projects.all())

    def get_experience_count(self, obj):
        return len(obj.experiences.all())

    def get_profile_completeness(self, obj):
        return obj.profile_completeness()
