from rest_framework import serializers

from accounts.models import User
from opportunities.forms import get_or_create_skill

from .models import (
    ExperienceEvaluation,
    ExperienceEvaluationSkill,
    ExperienceParticipation,
    ExperienceTask,
    TaskSubmission,
)


class _PersonMiniSerializer(serializers.ModelSerializer):
    class Meta:
        model = User
        fields = ["id", "username"]
        read_only_fields = fields


class EmployerTaskSerializer(serializers.ModelSerializer):
    """Owner-facing task management — no secret fields exist on a task at
    all in this phase (there is no correct-answer concept for real-world
    work), so this and the read-only serializer below differ only in
    whether they accept writes, not in what they expose."""

    skill_names = serializers.ListField(
        child=serializers.CharField(max_length=100), required=False, write_only=True
    )
    skills = serializers.SerializerMethodField()

    class Meta:
        model = ExperienceTask
        fields = [
            "id",
            "order",
            "title",
            "description",
            "instructions",
            "due_date",
            "required",
            "skill_names",
            "skills",
            "created_at",
            "updated_at",
        ]
        read_only_fields = ["id", "order", "created_at", "updated_at"]

    def get_skills(self, obj):
        return [s.name for s in obj.skills.all()]

    def create(self, validated_data):
        names = validated_data.pop("skill_names", [])
        task = ExperienceTask.objects.create(**validated_data)
        task.skills.set([get_or_create_skill(n) for n in names])
        return task

    def update(self, instance, validated_data):
        names = validated_data.pop("skill_names", None)
        for attr, value in validated_data.items():
            setattr(instance, attr, value)
        instance.save()
        if names is not None:
            instance.skills.set([get_or_create_skill(n) for n in names])
        return instance


class TaskSerializer(serializers.ModelSerializer):
    """Read-only task shape used inside `ExperienceParticipationSerializer`
    — identical fields to `EmployerTaskSerializer` minus the write-only
    ones, since nothing here is sensitive to either party."""

    skills = serializers.SerializerMethodField()

    class Meta:
        model = ExperienceTask
        fields = [
            "id",
            "order",
            "title",
            "description",
            "instructions",
            "due_date",
            "required",
            "skills",
        ]
        read_only_fields = fields

    def get_skills(self, obj):
        return [s.name for s in obj.skills.all()]


class TaskSubmissionResultSerializer(serializers.ModelSerializer):
    task_title = serializers.CharField(source="task.title", read_only=True)
    reviewed_by = _PersonMiniSerializer(read_only=True)

    class Meta:
        model = TaskSubmission
        fields = [
            "id",
            "task",
            "task_title",
            "text_response",
            "link_url",
            "is_submitted",
            "submitted_at",
            "reviewed",
            "reviewed_at",
            "reviewed_by",
        ]
        read_only_fields = fields


class ExperienceParticipationSerializer(serializers.ModelSerializer):
    """Shared by both the employer's participant view and the student's
    own view — nothing here is one-sided (no scores/ratings exist yet in
    this phase, see the Phase 2.8 brief's explicit "no ratings yet"
    boundary), so unlike assessments there's no need for two shapes."""

    student = _PersonMiniSerializer(read_only=True)
    opportunity_title = serializers.CharField(source="opportunity.title", read_only=True)
    tasks = serializers.SerializerMethodField()
    submissions = serializers.SerializerMethodField()
    progress = serializers.SerializerMethodField()

    class Meta:
        model = ExperienceParticipation
        fields = [
            "id",
            "opportunity",
            "opportunity_title",
            "student",
            "status",
            "accepted_at",
            "started_at",
            "completed_at",
            "tasks",
            "submissions",
            "progress",
        ]
        read_only_fields = fields

    def get_tasks(self, obj):
        return TaskSerializer(obj.opportunity.experience_tasks.all(), many=True).data

    def get_submissions(self, obj):
        return TaskSubmissionResultSerializer(
            obj.task_submissions.select_related("task", "reviewed_by"), many=True
        ).data

    def get_progress(self, obj):
        submitted, total, percent = obj.progress()
        return {"submitted": submitted, "total": total, "percent": percent}


class TaskSubmitSerializer(serializers.Serializer):
    """Input-only. `save_as_draft=True` calls services.save_task_draft
    instead of services.submit_task — deliberately never accepts
    `is_submitted`/`reviewed`/any status field directly, those are always
    server-derived."""

    text_response = serializers.CharField(required=False, allow_blank=True, default="")
    link_url = serializers.CharField(required=False, allow_blank=True, default="")


# --- Employer evaluation (Phase 2.9) ---


class EvaluationSkillSerializer(serializers.ModelSerializer):
    """Read shape — used inside both the employer and student evaluation
    serializers below, since a skill rating/comment is never one-sided."""

    skill_name = serializers.CharField(source="skill.name", read_only=True)

    class Meta:
        model = ExperienceEvaluationSkill
        fields = ["id", "skill", "skill_name", "rating", "comment"]
        read_only_fields = fields


class EvaluationSkillInputSerializer(serializers.Serializer):
    """Input-only, used as a nested write-only list on
    EmployerEvaluationSerializer. `skill` is validated against the
    opportunity's own tagged skills in services.set_skill_ratings — never
    trusted here alone."""

    skill = serializers.IntegerField()
    rating = serializers.IntegerField(min_value=1, max_value=5)
    comment = serializers.CharField(required=False, allow_blank=True, default="", max_length=1000)


class EmployerEvaluationSerializer(serializers.ModelSerializer):
    """Owner-facing: full read/write while `status=draft`. `status`,
    `submitted_at`, timestamps, and `missing_fields_for_submission` are
    always read-only here — a draft is only ever advanced to `submitted`
    through the dedicated submit endpoint (services.submit_evaluation),
    exactly like Assessment/Opportunity/Application's own status fields
    never being settable through their main update endpoint."""

    skill_evaluations = EvaluationSkillSerializer(many=True, read_only=True)
    skill_ratings = EvaluationSkillInputSerializer(many=True, required=False, write_only=True)
    missing_fields_for_submission = serializers.SerializerMethodField()

    class Meta:
        model = ExperienceEvaluation
        fields = [
            "id",
            "participation",
            "status",
            "quality_of_work",
            "reliability",
            "communication",
            "problem_solving",
            "ability_to_learn",
            "deadline_management",
            "professionalism",
            "overall_performance",
            "strengths",
            "areas_for_improvement",
            "overall_comments",
            "would_work_again",
            "would_consider_hiring",
            "skill_evaluations",
            "skill_ratings",
            "missing_fields_for_submission",
            "created_at",
            "updated_at",
            "submitted_at",
        ]
        read_only_fields = [
            "id",
            "participation",
            "status",
            "skill_evaluations",
            "missing_fields_for_submission",
            "created_at",
            "updated_at",
            "submitted_at",
        ]

    def get_missing_fields_for_submission(self, obj):
        return obj.missing_fields_for_submission()

    def validate_skill_ratings(self, value):
        """Resolves each `skill` ID to a real Skill instance here (400 if
        it doesn't exist at all) — whether that skill is actually relevant
        to *this* opportunity is a business rule, not a shape rule, so
        that check stays in services.set_skill_ratings, called from
        update() below with these already-resolved instances."""
        from opportunities.models import Skill

        resolved = []
        skill_ids = [item["skill"] for item in value]
        skills_by_id = {s.pk: s for s in Skill.objects.filter(pk__in=skill_ids)}
        for item in value:
            skill = skills_by_id.get(item["skill"])
            if skill is None:
                raise serializers.ValidationError(f"Skill {item['skill']} does not exist.")
            resolved.append(
                {"skill": skill, "rating": item["rating"], "comment": item.get("comment", "")}
            )
        return resolved

    def update(self, instance, validated_data):
        from .services import set_skill_ratings, update_evaluation_draft

        skill_ratings = validated_data.pop("skill_ratings", None)
        update_evaluation_draft(instance, validated_data)
        if skill_ratings is not None:
            set_skill_ratings(instance, skill_ratings)
        return instance


class StudentEvaluationSerializer(serializers.ModelSerializer):
    """Student-facing: read-only, and only ever handed a `submitted`
    evaluation by the view layer (a draft is never fetchable here at
    all — see experiences/views.py::MyEvaluationAPIView). Deliberately the
    same field set as the employer serializer minus `id`/timestamps that
    are purely administrative — everything shown here is exactly what the
    employer wrote, never summarized or reinterpreted."""

    skill_evaluations = EvaluationSkillSerializer(many=True, read_only=True)

    class Meta:
        model = ExperienceEvaluation
        fields = [
            "quality_of_work",
            "reliability",
            "communication",
            "problem_solving",
            "ability_to_learn",
            "deadline_management",
            "professionalism",
            "overall_performance",
            "strengths",
            "areas_for_improvement",
            "overall_comments",
            "would_work_again",
            "would_consider_hiring",
            "skill_evaluations",
            "submitted_at",
        ]
        read_only_fields = fields
