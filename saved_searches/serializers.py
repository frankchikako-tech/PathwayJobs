from rest_framework import serializers

from .models import EmployerTalentSearch, StudentOpportunitySearch


class EmployerTalentSearchSerializer(serializers.ModelSerializer):
    """Read/list shape — `criteria`/`criteria_version` are read-only
    here; writes go through the dedicated create/update service
    functions (see views.py), which validate `criteria` against
    `criteria.py`'s schema rather than trusting whatever shape a client
    PATCHes in directly."""

    class Meta:
        model = EmployerTalentSearch
        fields = [
            "id",
            "name",
            "criteria",
            "criteria_version",
            "is_active",
            "created_at",
            "updated_at",
        ]
        read_only_fields = fields


class StudentOpportunitySearchSerializer(serializers.ModelSerializer):
    class Meta:
        model = StudentOpportunitySearch
        fields = [
            "id",
            "name",
            "criteria",
            "criteria_version",
            "is_active",
            "created_at",
            "updated_at",
        ]
        read_only_fields = fields


class SavedSearchWriteSerializer(serializers.Serializer):
    """Input-only, shared shape for both search types — `name` required
    on create, `criteria` is the raw, untrusted client payload that
    `saved_searches.criteria.clean_criteria` validates before anything
    touches the database."""

    name = serializers.CharField(max_length=100)
    criteria = serializers.DictField(required=False)
