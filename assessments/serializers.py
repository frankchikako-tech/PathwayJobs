from rest_framework import serializers

from accounts.models import User
from opportunities.forms import get_or_create_skill

from .models import Assessment, AssessmentAttempt, AssessmentQuestion, AssessmentResponse


class EmployerQuestionSerializer(serializers.ModelSerializer):
    """Owner-facing: includes `correct_keys`. Never reused on a
    student-facing endpoint — see StudentQuestionSerializer below, which
    has no field for it at all."""

    class Meta:
        model = AssessmentQuestion
        fields = [
            "id",
            "order",
            "question_type",
            "text",
            "points",
            "required",
            "options",
            "correct_keys",
            "created_at",
            "updated_at",
        ]
        read_only_fields = ["id", "order", "created_at", "updated_at"]

    def validate(self, attrs):
        question_type = attrs.get("question_type", getattr(self.instance, "question_type", None))
        if question_type in AssessmentQuestion.AUTO_GRADED_TYPES:
            options = attrs.get("options", getattr(self.instance, "options", []))
            correct_keys = attrs.get("correct_keys", getattr(self.instance, "correct_keys", []))
            option_keys = [o.get("key") for o in options]
            if len(options) < 2:
                raise serializers.ValidationError({"options": "Provide at least two options."})
            if any(not (o.get("text") or "").strip() for o in options):
                raise serializers.ValidationError({"options": "Every option needs text."})
            if len(set(option_keys)) != len(option_keys):
                raise serializers.ValidationError({"options": "Option keys must be unique."})
            if not correct_keys or not set(correct_keys) <= set(option_keys):
                raise serializers.ValidationError(
                    {"correct_keys": "Correct key(s) must reference an existing option."}
                )
            if (
                question_type == AssessmentQuestion.QuestionType.MULTIPLE_CHOICE
                and len(correct_keys) != 1
            ):
                raise serializers.ValidationError(
                    {"correct_keys": "Multiple choice requires exactly one correct option."}
                )
        else:
            attrs["options"] = []
            attrs["correct_keys"] = []
        return attrs


class StudentQuestionSerializer(serializers.ModelSerializer):
    """Student-facing: deliberately has no `correct_keys` field at all —
    not hidden by permission logic, structurally absent, so there is no
    code path that could accidentally serialize it here."""

    class Meta:
        model = AssessmentQuestion
        fields = ["id", "order", "question_type", "text", "points", "required", "options"]
        read_only_fields = fields


class AssessmentSerializer(serializers.ModelSerializer):
    """Employer-facing management serializer for their own opportunity's
    assessment. `status` is read-only here — it only ever changes through
    the dedicated action endpoint, same pattern as OpportunitySerializer."""

    skill_names = serializers.ListField(
        child=serializers.CharField(max_length=100), required=False, write_only=True
    )
    skills = serializers.SerializerMethodField()
    questions = EmployerQuestionSerializer(many=True, read_only=True)
    question_count = serializers.SerializerMethodField()
    total_points = serializers.SerializerMethodField()
    has_attempts = serializers.ReadOnlyField()
    missing_requirements_for_activation = serializers.SerializerMethodField()

    class Meta:
        model = Assessment
        fields = [
            "id",
            "opportunity",
            "title",
            "instructions",
            "status",
            "passing_score",
            "skill_names",
            "skills",
            "questions",
            "question_count",
            "total_points",
            "has_attempts",
            "missing_requirements_for_activation",
            "created_at",
            "updated_at",
        ]
        read_only_fields = ["id", "opportunity", "status", "created_at", "updated_at"]

    def get_skills(self, obj):
        return [s.name for s in obj.skills.all()]

    def get_question_count(self, obj):
        return obj.questions.count()

    def get_total_points(self, obj):
        return obj.total_points()

    def get_missing_requirements_for_activation(self, obj):
        return obj.missing_requirements_for_activation()

    def create(self, validated_data):
        names = validated_data.pop("skill_names", [])
        assessment = Assessment.objects.create(**validated_data)
        assessment.skills.set([get_or_create_skill(n) for n in names])
        return assessment

    def update(self, instance, validated_data):
        names = validated_data.pop("skill_names", None)
        for attr, value in validated_data.items():
            setattr(instance, attr, value)
        instance.save()
        if names is not None:
            instance.skills.set([get_or_create_skill(n) for n in names])
        return instance


class StudentAssessmentSerializer(serializers.ModelSerializer):
    """Student-facing assessment metadata — visible once the student has
    an application for the opportunity. `questions` is only populated by
    the view when there's an in-progress attempt to answer; see
    assessments/views.py."""

    skills = serializers.SerializerMethodField()
    question_count = serializers.SerializerMethodField()
    total_points = serializers.SerializerMethodField()
    questions = StudentQuestionSerializer(many=True, read_only=True)

    class Meta:
        model = Assessment
        fields = [
            "id",
            "title",
            "instructions",
            "passing_score",
            "skills",
            "question_count",
            "total_points",
            "questions",
        ]
        read_only_fields = fields

    def get_skills(self, obj):
        return [s.name for s in obj.skills.all()]

    def get_question_count(self, obj):
        return obj.questions.count()

    def get_total_points(self, obj):
        return obj.total_points()


class _ReviewerMiniSerializer(serializers.ModelSerializer):
    class Meta:
        model = User
        fields = ["id", "username"]
        read_only_fields = fields


class AssessmentResponseSerializer(serializers.ModelSerializer):
    """Shared by both the employer result view and the student's own
    result view — safe for both, since it never includes the question's
    `correct_keys` (only `question_text`/`question_type`/`question_points`,
    sourced read-only from the related question)."""

    question_text = serializers.CharField(source="question.text", read_only=True)
    question_type = serializers.CharField(source="question.question_type", read_only=True)
    question_points = serializers.IntegerField(source="question.points", read_only=True)
    reviewed_by = _ReviewerMiniSerializer(read_only=True)

    class Meta:
        model = AssessmentResponse
        fields = [
            "id",
            "question",
            "question_text",
            "question_type",
            "question_points",
            "selected_keys",
            "text_response",
            "link_url",
            "points_awarded",
            "review_status",
            "reviewer_feedback",
            "reviewed_by",
            "reviewed_at",
        ]
        read_only_fields = fields


class AssessmentAttemptSerializer(serializers.ModelSerializer):
    responses = AssessmentResponseSerializer(many=True, read_only=True)
    percentage = serializers.ReadOnlyField()
    display_status = serializers.ReadOnlyField()
    assessment_title = serializers.CharField(source="assessment.title", read_only=True)

    class Meta:
        model = AssessmentAttempt
        fields = [
            "id",
            "assessment",
            "assessment_title",
            "status",
            "display_status",
            "started_at",
            "submitted_at",
            "graded_at",
            "score",
            "max_score",
            "percentage",
            "passed",
            "responses",
        ]
        read_only_fields = fields


class ReviewResponseSerializer(serializers.Serializer):
    """Input-only — validates an employer's grading of one manually-
    reviewed response. `points_awarded` is bounds-checked again in
    services.review_response against the question's own point value, not
    trusted from this serializer alone."""

    points_awarded = serializers.IntegerField(min_value=0)
    feedback = serializers.CharField(required=False, allow_blank=True, default="")
