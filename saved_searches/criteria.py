"""The one place each saved-search type's criteria schema is defined and
validated. Deliberately mirrors the exact param names the existing
canonical discovery filters already accept
(`students.queries.filter_talent_queryset`/`filter_and_sort_talent`,
`opportunities.queries.filter_opportunities`) — a saved search's
`criteria` dict, once validated here, can be handed directly to those
functions with no translation layer and no second filtering
implementation. See ARCHITECTURE.md's "Talent Alerts & Saved Searches".
"""

from rest_framework import serializers

from employers.models import Employer
from opportunities.models import Opportunity
from students.models import StudentProfile

MAX_SKILLS = 10
MAX_SEARCHES_PER_OWNER = 20


class TalentSearchCriteriaSerializer(serializers.Serializer):
    """Only fields `filter_talent_queryset`/`filter_and_sort_talent`
    already give deterministic meaning to — no new candidate attribute
    is introduced here, and nothing here infers seniority, potential, or
    any other unstructured judgment about a candidate."""

    q = serializers.CharField(max_length=200, required=False, allow_blank=True)
    skills = serializers.ListField(
        child=serializers.CharField(max_length=100),
        required=False,
        max_length=MAX_SKILLS,
    )
    skill_match = serializers.ChoiceField(choices=["any", "all"], required=False)
    work_mode = serializers.ChoiceField(
        choices=StudentProfile.WorkModePreference.choices, required=False, allow_blank=True
    )
    availability = serializers.ChoiceField(
        choices=StudentProfile.Availability.choices, required=False, allow_blank=True
    )
    education_field = serializers.CharField(max_length=100, required=False, allow_blank=True)
    country = serializers.CharField(max_length=100, required=False, allow_blank=True)
    city = serializers.CharField(max_length=100, required=False, allow_blank=True)
    employment_interest = serializers.ChoiceField(
        choices=StudentProfile.EmploymentInterest.choices, required=False, allow_blank=True
    )
    min_completeness = serializers.IntegerField(min_value=0, max_value=100, required=False)

    def validate_skills(self, value):
        cleaned = [name.strip() for name in value if name.strip()]
        if len(cleaned) > MAX_SKILLS:
            raise serializers.ValidationError(f"At most {MAX_SKILLS} skills are supported.")
        return cleaned


class OpportunitySearchCriteriaSerializer(serializers.Serializer):
    """Only fields `opportunities.queries.filter_opportunities` already
    gives deterministic meaning to. Deliberately does NOT support
    compensation range/employment-type filtering — no existing canonical
    discovery filter evaluates those today (`filter_opportunities` only
    ever filters on `q`/`type`/`work_mode`/`location`), and adding one
    now, under the banner of a saved-search feature, would be exactly
    the kind of "new filter capability introduced for its own sake" the
    Phase 3.8 brief explicitly warns against on the candidate-criteria
    side (Section 5) — the same reasoning applies symmetrically here."""

    q = serializers.CharField(max_length=200, required=False, allow_blank=True)
    type = serializers.ChoiceField(
        choices=Opportunity.OpportunityType.choices, required=False, allow_blank=True
    )
    work_mode = serializers.ChoiceField(
        choices=Employer.WorkMode.choices, required=False, allow_blank=True
    )
    location = serializers.CharField(max_length=255, required=False, allow_blank=True)


def clean_criteria(serializer_class, raw_criteria):
    """Validates `raw_criteria` (client-supplied, untrusted) against
    `serializer_class` and returns a plain, JSON-serializable dict of
    only the fields actually supplied — never the raw client payload
    stored as-is. Raises `rest_framework.exceptions.ValidationError` on
    anything invalid, including unknown fields — DRF's own `Serializer`
    silently drops unrecognized keys by default, which would let a
    client believe an unsupported filter (e.g. a typo, or a field the
    brief deliberately excluded) was applied when it was actually
    ignored, so unknown keys are rejected explicitly here instead."""
    raw_criteria = raw_criteria or {}
    known_fields = set(serializer_class().fields)
    unknown_fields = set(raw_criteria) - known_fields
    if unknown_fields:
        raise serializers.ValidationError(
            {field: "Unknown field." for field in sorted(unknown_fields)}
        )
    serializer = serializer_class(data=raw_criteria)
    serializer.is_valid(raise_exception=True)
    return dict(serializer.validated_data)
