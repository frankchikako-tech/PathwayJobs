"""Read-only serializers over the plain dicts `students/evidence.py`
builds — not `ModelSerializer`s, since there is no single model behind
this data (see evidence.py's module docstring). DRF's `Serializer` works
fine over dict-like instances (`to_representation` uses attribute-or-key
lookup transparently), so these still give the same explicit,
self-documenting, allow-listed field behavior used everywhere else in
this codebase — nothing is ever exposed here just because a Python dict
happened to contain it."""

from rest_framework import serializers


class VerificationBadgeSerializer(serializers.Serializer):
    """The viewer-safe verification badge built by
    verification.queries.verification_badge — level/label/explanation and
    when it happened, never notes/verifier identity/revocation details
    (those are staff-only, see verification/serializers.py)."""

    level = serializers.CharField()
    level_label = serializers.CharField()
    explanation = serializers.CharField()
    verified_at = serializers.DateTimeField(allow_null=True)


class EducationItemSerializer(serializers.Serializer):
    institution = serializers.CharField()
    program = serializers.CharField()
    field_of_study = serializers.CharField()
    start_date = serializers.DateField()
    end_date = serializers.DateField()
    currently_studying = serializers.BooleanField()


class ProjectItemSerializer(serializers.Serializer):
    title = serializers.CharField()
    description = serializers.CharField()
    role = serializers.CharField()
    project_url = serializers.CharField()
    github_url = serializers.CharField()
    skills_used = serializers.SerializerMethodField()

    def get_skills_used(self, obj):
        return [s.name for s in obj.skills_used.all()]


class ExperienceItemSerializer(serializers.Serializer):
    job_title = serializers.CharField()
    organization = serializers.CharField()
    employment_type = serializers.CharField(source="get_employment_type_display")
    description = serializers.CharField()


class CertificationItemSerializer(serializers.Serializer):
    name = serializers.CharField()
    issuing_organization = serializers.CharField()
    credential_url = serializers.CharField()
    is_verified = serializers.BooleanField()
    verification = VerificationBadgeSerializer(allow_null=True)


class SkillItemSerializer(serializers.Serializer):
    name = serializers.CharField()
    proficiency = serializers.CharField()


class SelfDeclaredProfileSerializer(serializers.Serializer):
    source = serializers.CharField()
    source_label = serializers.CharField()
    headline = serializers.CharField()
    about = serializers.CharField()
    country = serializers.CharField()
    city = serializers.CharField()
    linkedin_url = serializers.CharField()
    github_url = serializers.CharField()
    portfolio_url = serializers.CharField()
    profile_completeness = serializers.IntegerField()
    skills = SkillItemSerializer(many=True)
    education = EducationItemSerializer(many=True)
    projects = ProjectItemSerializer(many=True)
    experiences = ExperienceItemSerializer(many=True)
    certifications = CertificationItemSerializer(many=True)


class AssessmentEvidenceSerializer(serializers.Serializer):
    source = serializers.CharField()
    source_label = serializers.CharField()
    verified = serializers.BooleanField()
    verification_label = serializers.CharField()
    verification = VerificationBadgeSerializer()
    id = serializers.IntegerField()
    title = serializers.CharField()
    opportunity_title = serializers.CharField()
    employer_name = serializers.CharField()
    completed_at = serializers.DateTimeField()
    score = serializers.IntegerField(allow_null=True)
    max_score = serializers.IntegerField(allow_null=True)
    percentage = serializers.IntegerField(allow_null=True)
    passed = serializers.BooleanField(allow_null=True)
    status_label = serializers.CharField()
    skills = serializers.ListField(child=serializers.CharField())


class ExperienceEvidenceSerializer(serializers.Serializer):
    source = serializers.CharField()
    source_label = serializers.CharField()
    verified = serializers.BooleanField()
    verification_label = serializers.CharField()
    verification = VerificationBadgeSerializer()
    id = serializers.IntegerField()
    title = serializers.CharField()
    employer_name = serializers.CharField()
    started_at = serializers.DateTimeField(allow_null=True)
    completed_at = serializers.DateTimeField(allow_null=True)
    duration_weeks = serializers.IntegerField(allow_null=True)
    task_count = serializers.IntegerField()
    submitted_task_count = serializers.IntegerField()
    skills = serializers.ListField(child=serializers.CharField())


class WorkSampleEvidenceSerializer(serializers.Serializer):
    source = serializers.CharField()
    source_label = serializers.CharField()
    verified = serializers.BooleanField()
    verification_label = serializers.CharField()
    verification = VerificationBadgeSerializer()
    id = serializers.IntegerField()
    task_title = serializers.CharField()
    experience_title = serializers.CharField()
    skills = serializers.ListField(child=serializers.CharField())
    submitted_at = serializers.DateTimeField(allow_null=True)
    text_response = serializers.CharField()
    link_url = serializers.CharField()
    reviewed = serializers.BooleanField()


class SkillFeedbackItemSerializer(serializers.Serializer):
    skill = serializers.CharField()
    rating = serializers.IntegerField()


class EvaluationEvidenceSerializer(serializers.Serializer):
    source = serializers.CharField()
    source_label = serializers.CharField()
    verified = serializers.BooleanField()
    verification_label = serializers.CharField()
    verification = VerificationBadgeSerializer()
    id = serializers.IntegerField()
    experience_title = serializers.CharField()
    employer_name = serializers.CharField()
    submitted_at = serializers.DateTimeField(allow_null=True)
    overall_performance = serializers.IntegerField(allow_null=True)
    strengths = serializers.CharField()
    areas_for_improvement = serializers.CharField()
    overall_comments = serializers.CharField()
    would_work_again = serializers.CharField()
    would_consider_hiring = serializers.CharField()
    skill_feedback = SkillFeedbackItemSerializer(many=True)


class EvidenceSummarySerializer(serializers.Serializer):
    completed_experience_count = serializers.IntegerField()
    submitted_task_count = serializers.IntegerField()
    completed_assessment_count = serializers.IntegerField()
    employer_evaluation_count = serializers.IntegerField()
    evidence_skill_count = serializers.IntegerField()
    total_experience_duration_weeks = serializers.IntegerField(allow_null=True)


class EvidenceProfileSerializer(serializers.Serializer):
    """The full evidence profile — always built by
    `students.evidence.build_evidence_profile`, never accepted as input
    (there is no `create`/`update`, this serializer is read-only by
    construction)."""

    is_owner = serializers.BooleanField()
    profile = SelfDeclaredProfileSerializer()
    assessments = AssessmentEvidenceSerializer(many=True)
    experiences = ExperienceEvidenceSerializer(many=True)
    work_samples = WorkSampleEvidenceSerializer(many=True)
    evaluations = EvaluationEvidenceSerializer(many=True)
    summary = EvidenceSummarySerializer()
