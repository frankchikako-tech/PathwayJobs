from rest_framework import serializers

from employers.models import Employer

from .forms import get_or_create_skill
from .models import Opportunity


class EmployerMiniSerializer(serializers.ModelSerializer):
    class Meta:
        model = Employer
        fields = ["id", "name", "is_verified"]
        read_only_fields = fields


class OpportunitySerializer(serializers.ModelSerializer):
    """Owner-facing: used by the employer's own list/create/update API.
    Status can never be set here — it only ever changes through the
    dedicated action endpoint, which calls services.transition_opportunity_status."""

    required_skill_names = serializers.ListField(
        child=serializers.CharField(max_length=100), required=False, write_only=True
    )
    preferred_skill_names = serializers.ListField(
        child=serializers.CharField(max_length=100), required=False, write_only=True
    )
    required_skills = serializers.SerializerMethodField()
    preferred_skills = serializers.SerializerMethodField()
    missing_fields_for_publish = serializers.SerializerMethodField()
    is_expired = serializers.ReadOnlyField()

    class Meta:
        model = Opportunity
        fields = [
            "id",
            "opportunity_type",
            "title",
            "description",
            "work_mode",
            "location",
            "employment_type",
            "required_skill_names",
            "preferred_skill_names",
            "required_skills",
            "preferred_skills",
            "education_requirement",
            "education_notes",
            "experience_requirement",
            "compensation_type",
            "compensation_min",
            "compensation_max",
            "compensation_currency",
            "pay_period",
            "application_deadline",
            "openings",
            "expected_outcomes",
            "duration_weeks",
            "weekly_hours_estimate",
            "start_date",
            "end_date",
            "status",
            "created_at",
            "updated_at",
            "published_at",
            "closed_at",
            "missing_fields_for_publish",
            "is_expired",
        ]
        read_only_fields = ["id", "status", "created_at", "updated_at", "published_at", "closed_at"]

    def get_required_skills(self, obj):
        return [s.name for s in obj.required_skills.all()]

    def get_preferred_skills(self, obj):
        return [s.name for s in obj.preferred_skills.all()]

    def get_missing_fields_for_publish(self, obj):
        return obj.missing_fields_for_publish()

    def validate(self, attrs):
        opportunity_type = attrs.get(
            "opportunity_type", getattr(self.instance, "opportunity_type", None)
        )
        employment_type = attrs.get(
            "employment_type", getattr(self.instance, "employment_type", "")
        )
        if employment_type:
            valid_types = Opportunity.EMPLOYMENT_TYPES_FOR_OPPORTUNITY_TYPE.get(
                opportunity_type, set()
            )
            if employment_type not in valid_types:
                raise serializers.ValidationError(
                    {
                        "employment_type": (
                            f"'{employment_type}' is not valid for opportunity type "
                            f"'{opportunity_type}'."
                        )
                    }
                )

        comp_min = attrs.get("compensation_min", getattr(self.instance, "compensation_min", None))
        comp_max = attrs.get("compensation_max", getattr(self.instance, "compensation_max", None))
        if comp_min is not None and comp_max is not None and comp_max < comp_min:
            raise serializers.ValidationError(
                {"compensation_max": "Maximum compensation cannot be below the minimum."}
            )
        return attrs

    def create(self, validated_data):
        required_names = validated_data.pop("required_skill_names", [])
        preferred_names = validated_data.pop("preferred_skill_names", [])
        opportunity = Opportunity.objects.create(**validated_data)
        self._set_skills(opportunity, required_names, preferred_names)
        return opportunity

    def update(self, instance, validated_data):
        required_names = validated_data.pop("required_skill_names", None)
        preferred_names = validated_data.pop("preferred_skill_names", None)
        for attr, value in validated_data.items():
            setattr(instance, attr, value)
        instance.save()
        if required_names is not None or preferred_names is not None:
            self._set_skills(
                instance,
                required_names
                if required_names is not None
                else [s.name for s in instance.required_skills.all()],
                preferred_names
                if preferred_names is not None
                else [s.name for s in instance.preferred_skills.all()],
            )
        return instance

    def _set_skills(self, opportunity, required_names, preferred_names):
        opportunity.required_skills.set([get_or_create_skill(n) for n in required_names])
        opportunity.preferred_skills.set([get_or_create_skill(n) for n in preferred_names])


class PublicOpportunitySerializer(serializers.ModelSerializer):
    """Public/student-facing: read-only, only ever backed by a queryset
    already filtered to status=PUBLISHED (see opportunities/queries.py) —
    this serializer doesn't re-check status itself, the queryset does."""

    employer = EmployerMiniSerializer(read_only=True)
    required_skills = serializers.SerializerMethodField()
    preferred_skills = serializers.SerializerMethodField()
    is_expired = serializers.ReadOnlyField()

    class Meta:
        model = Opportunity
        fields = [
            "id",
            "employer",
            "title",
            "opportunity_type",
            "employment_type",
            "description",
            "location",
            "work_mode",
            "required_skills",
            "preferred_skills",
            "education_requirement",
            "education_notes",
            "experience_requirement",
            "compensation_type",
            "compensation_min",
            "compensation_max",
            "compensation_currency",
            "pay_period",
            "application_deadline",
            "openings",
            "expected_outcomes",
            "duration_weeks",
            "weekly_hours_estimate",
            "start_date",
            "end_date",
            "published_at",
            "is_expired",
        ]
        read_only_fields = fields

    def get_required_skills(self, obj):
        return [s.name for s in obj.required_skills.all()]

    def get_preferred_skills(self, obj):
        return [s.name for s in obj.preferred_skills.all()]
