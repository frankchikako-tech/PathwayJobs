"""Read-only serializers over the plain dataclasses `students/intelligence.py`
builds — the same "DRF Serializer over a non-model object" pattern
`students/evidence_serializers.py` already established for Phase 3.0."""

from rest_framework import serializers

from .intelligence import MAX_COMPARISON_CANDIDATES


class EvidenceItemSerializer(serializers.Serializer):
    source = serializers.CharField()
    source_label = serializers.CharField()
    title = serializers.CharField()
    state = serializers.CharField()
    state_label = serializers.CharField()
    detail = serializers.CharField()
    date = serializers.DateTimeField(allow_null=True)
    verification_level = serializers.CharField(allow_null=True)
    verification_label = serializers.CharField(allow_null=True)


class RequirementRowSerializer(serializers.Serializer):
    skill_name = serializers.CharField()
    priority = serializers.CharField()
    state = serializers.CharField()
    state_label = serializers.CharField()
    items = EvidenceItemSerializer(many=True)
    explanation = serializers.CharField()


class OtherRequirementRowSerializer(serializers.Serializer):
    requirement_type = serializers.CharField()
    label = serializers.CharField()
    opportunity_value = serializers.CharField()
    candidate_value = serializers.CharField()
    state = serializers.CharField()
    state_label = serializers.CharField()
    explanation = serializers.CharField()


class EvidenceMatrixSerializer(serializers.Serializer):
    opportunity_id = serializers.IntegerField()
    opportunity_title = serializers.CharField()
    student_id = serializers.IntegerField()
    student_username = serializers.CharField()
    requirements = RequirementRowSerializer(many=True)
    other_requirements = OtherRequirementRowSerializer(many=True)
    evidence_sources = serializers.DictField()
    investigate = serializers.ListField(child=serializers.CharField())
    strengthen = serializers.ListField(child=serializers.CharField())
    summary = serializers.DictField()


class ComparisonInputSerializer(serializers.Serializer):
    """Input-only for `POST .../compare/`. `min_length`/`max_length`
    enforce "at least one, at most `MAX_COMPARISON_CANDIDATES`" entirely
    at the schema level — never trusting the client to self-limit."""

    student_ids = serializers.ListField(
        child=serializers.IntegerField(),
        min_length=1,
        max_length=MAX_COMPARISON_CANDIDATES,
    )

    def validate_student_ids(self, value):
        # Dedupe while preserving first-seen order — a repeated ID isn't
        # an error, it just shouldn't produce a duplicate candidate.
        return list(dict.fromkeys(value))
