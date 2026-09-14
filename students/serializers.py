from rest_framework import serializers

from opportunities.models import get_or_create_skill

from .models import Certification, Education, Experience, Project, StudentProfile, StudentSkill


class StudentProfileSerializer(serializers.ModelSerializer):
    """Owner-facing: used for the student's own GET/PATCH. Never exposes
    anything beyond what's declared here — no `user` object, no auth
    fields."""

    profile_completeness = serializers.SerializerMethodField()

    class Meta:
        model = StudentProfile
        fields = [
            "id",
            "headline",
            "about",
            "avatar",
            "country",
            "city",
            "linkedin_url",
            "github_url",
            "portfolio_url",
            "resume",
            "visibility",
            "work_mode_preference",
            "employment_interest",
            "availability",
            "preferred_locations",
            "profile_completeness",
            "created_at",
            "updated_at",
        ]
        read_only_fields = ["id", "profile_completeness", "created_at", "updated_at"]

    def get_profile_completeness(self, obj):
        return obj.profile_completeness()

    def validate_employment_interest(self, value):
        valid = set(StudentProfile.EmploymentInterest.values)
        invalid = [v for v in value if v not in valid]
        if invalid:
            raise serializers.ValidationError(f"Invalid choice(s): {invalid}.")
        return value


class EducationSerializer(serializers.ModelSerializer):
    class Meta:
        model = Education
        fields = [
            "id",
            "institution",
            "program",
            "field_of_study",
            "start_date",
            "end_date",
            "currently_studying",
            "description",
        ]
        read_only_fields = ["id"]

    def validate(self, attrs):
        instance = Education(
            start_date=attrs.get("start_date", getattr(self.instance, "start_date", None)),
            end_date=attrs.get("end_date", getattr(self.instance, "end_date", None)),
            currently_studying=attrs.get(
                "currently_studying", getattr(self.instance, "currently_studying", False)
            ),
        )
        instance.clean()
        return attrs


class _SkillNamesMixin(serializers.ModelSerializer):
    skill_names = serializers.ListField(
        child=serializers.CharField(max_length=100), required=False, write_only=True
    )
    skills_used = serializers.SerializerMethodField()

    def get_skills_used(self, obj):
        return [s.name for s in obj.skills_used.all()]

    def _set_skills(self, instance, names):
        instance.skills_used.set([get_or_create_skill(n) for n in names])


class ProjectSerializer(_SkillNamesMixin):
    class Meta:
        model = Project
        fields = [
            "id",
            "title",
            "description",
            "role",
            "start_date",
            "end_date",
            "is_current",
            "project_url",
            "github_url",
            "image",
            "skill_names",
            "skills_used",
        ]
        read_only_fields = ["id", "skills_used"]

    def validate(self, attrs):
        instance = Project(
            start_date=attrs.get("start_date", getattr(self.instance, "start_date", None)),
            end_date=attrs.get("end_date", getattr(self.instance, "end_date", None)),
            is_current=attrs.get("is_current", getattr(self.instance, "is_current", False)),
        )
        instance.clean()
        return attrs

    def create(self, validated_data):
        names = validated_data.pop("skill_names", [])
        instance = Project.objects.create(**validated_data)
        self._set_skills(instance, names)
        return instance

    def update(self, instance, validated_data):
        names = validated_data.pop("skill_names", None)
        for attr, value in validated_data.items():
            setattr(instance, attr, value)
        instance.save()
        if names is not None:
            self._set_skills(instance, names)
        return instance


class ExperienceSerializer(_SkillNamesMixin):
    class Meta:
        model = Experience
        fields = [
            "id",
            "job_title",
            "organization",
            "employment_type",
            "location",
            "start_date",
            "end_date",
            "is_current",
            "description",
            "skill_names",
            "skills_used",
        ]
        read_only_fields = ["id", "skills_used"]

    def validate(self, attrs):
        instance = Experience(
            start_date=attrs.get("start_date", getattr(self.instance, "start_date", None)),
            end_date=attrs.get("end_date", getattr(self.instance, "end_date", None)),
            is_current=attrs.get("is_current", getattr(self.instance, "is_current", False)),
        )
        instance.clean()
        return attrs

    def create(self, validated_data):
        names = validated_data.pop("skill_names", [])
        instance = Experience.objects.create(**validated_data)
        self._set_skills(instance, names)
        return instance

    def update(self, instance, validated_data):
        names = validated_data.pop("skill_names", None)
        for attr, value in validated_data.items():
            setattr(instance, attr, value)
        instance.save()
        if names is not None:
            self._set_skills(instance, names)
        return instance


class CertificationSerializer(serializers.ModelSerializer):
    class Meta:
        model = Certification
        fields = [
            "id",
            "name",
            "issuing_organization",
            "issue_date",
            "expiration_date",
            "credential_id",
            "credential_url",
            "is_verified",
        ]
        read_only_fields = ["id", "is_verified"]

    def validate(self, attrs):
        issue_date = attrs.get("issue_date", getattr(self.instance, "issue_date", None))
        expiration_date = attrs.get(
            "expiration_date", getattr(self.instance, "expiration_date", None)
        )
        if issue_date and expiration_date and expiration_date < issue_date:
            raise serializers.ValidationError(
                {"expiration_date": "Expiration date cannot be before the issue date."}
            )
        return attrs


class StudentSkillSerializer(serializers.ModelSerializer):
    skill_name = serializers.CharField(write_only=True)
    name = serializers.CharField(source="skill.name", read_only=True)

    class Meta:
        model = StudentSkill
        fields = ["id", "name", "skill_name", "proficiency", "is_verified"]
        read_only_fields = ["id", "name", "is_verified"]

    def create(self, validated_data):
        name = validated_data.pop("skill_name")
        skill = get_or_create_skill(name)
        return StudentSkill.objects.create(skill=skill, **validated_data)


# --- Recruitment-facing (used by applications/serializers.py) ---


class CandidateEducationSerializer(serializers.ModelSerializer):
    class Meta:
        model = Education
        fields = [
            "institution",
            "program",
            "field_of_study",
            "start_date",
            "end_date",
            "currently_studying",
            "description",
        ]
        read_only_fields = fields


class CandidateProjectSerializer(serializers.ModelSerializer):
    skills_used = serializers.SerializerMethodField()

    class Meta:
        model = Project
        fields = [
            "title",
            "description",
            "role",
            "start_date",
            "end_date",
            "is_current",
            "project_url",
            "github_url",
            "skills_used",
        ]
        read_only_fields = fields

    def get_skills_used(self, obj):
        return [s.name for s in obj.skills_used.all()]


class CandidateExperienceSerializer(serializers.ModelSerializer):
    skills_used = serializers.SerializerMethodField()

    class Meta:
        model = Experience
        fields = [
            "job_title",
            "organization",
            "employment_type",
            "location",
            "start_date",
            "end_date",
            "is_current",
            "description",
            "skills_used",
        ]
        read_only_fields = fields

    def get_skills_used(self, obj):
        return [s.name for s in obj.skills_used.all()]


class CandidateCertificationSerializer(serializers.ModelSerializer):
    class Meta:
        model = Certification
        fields = [
            "name",
            "issuing_organization",
            "issue_date",
            "expiration_date",
            "credential_id",
            "credential_url",
            "is_verified",
        ]
        read_only_fields = fields


class CandidateSkillSerializer(serializers.ModelSerializer):
    name = serializers.CharField(source="skill.name", read_only=True)

    class Meta:
        model = StudentSkill
        fields = ["name", "proficiency", "is_verified"]
        read_only_fields = fields


class CandidateProfileSerializer(serializers.ModelSerializer):
    """Full recruitment-relevant profile for an employer viewing a
    candidate they have an application relationship with — deliberately
    ignores `visibility`, since applying already creates that relationship
    (same as the application already sharing name/email/cover
    letter/resume regardless of any general visibility setting). Never
    used on any endpoint anonymous or unrelated-employer callers can
    reach — see applications/serializers.py::EmployerApplicationSerializer."""

    education = CandidateEducationSerializer(many=True, read_only=True)
    projects = CandidateProjectSerializer(many=True, read_only=True)
    experiences = CandidateExperienceSerializer(many=True, read_only=True)
    certifications = CandidateCertificationSerializer(many=True, read_only=True)
    skills = CandidateSkillSerializer(many=True, read_only=True)

    class Meta:
        model = StudentProfile
        fields = [
            "headline",
            "about",
            "country",
            "city",
            "linkedin_url",
            "github_url",
            "portfolio_url",
            "work_mode_preference",
            "employment_interest",
            "availability",
            "education",
            "skills",
            "projects",
            "experiences",
            "certifications",
        ]
        read_only_fields = fields
