from rest_framework import serializers

from accounts.models import User
from core.models import AuditLog
from opportunities.models import Opportunity


class UserModerationSerializer(serializers.ModelSerializer):
    """Deliberately excludes password, and every other AbstractUser field
    not needed for a staff queue — never a blind full-object serializer
    (see students/talent_serializers.py for the same posture toward
    candidate data)."""

    class Meta:
        model = User
        fields = ["id", "username", "email", "role", "is_active", "date_joined"]


class OpportunityModerationSerializer(serializers.ModelSerializer):
    employer_name = serializers.CharField(source="employer.name", read_only=True)
    disabled_by_username = serializers.CharField(
        source="disabled_by.username", read_only=True, default=None
    )
    application_count = serializers.IntegerField(read_only=True)

    class Meta:
        model = Opportunity
        fields = [
            "id",
            "title",
            "opportunity_type",
            "employer_name",
            "status",
            "is_disabled_by_staff",
            "disabled_at",
            "disabled_by_username",
            "application_count",
            "created_at",
        ]


class AuditLogSerializer(serializers.ModelSerializer):
    actor_username = serializers.CharField(source="actor.username", read_only=True, default=None)

    class Meta:
        model = AuditLog
        fields = [
            "id",
            "actor_username",
            "action",
            "target_type",
            "target_id",
            "metadata",
            "created_at",
        ]
