from rest_framework import serializers

from .models import CandidateInterest, OpportunityInvitation


class CandidateInterestSerializer(serializers.ModelSerializer):
    """Deliberately flat, not nested full Employer/User serializers —
    only what an engagement list needs, never a blind full-object dump
    (the same posture operations/serializers.py established in Phase
    3.4)."""

    employer_id = serializers.IntegerField(source="employer.id", read_only=True)
    employer_name = serializers.CharField(source="employer.name", read_only=True)
    student_id = serializers.IntegerField(source="student.id", read_only=True)
    student_username = serializers.CharField(source="student.username", read_only=True)

    class Meta:
        model = CandidateInterest
        fields = [
            "id",
            "employer_id",
            "employer_name",
            "student_id",
            "student_username",
            "status",
            "message",
            "created_at",
            "updated_at",
            "responded_at",
        ]
        read_only_fields = fields


class OpportunityInvitationSerializer(serializers.ModelSerializer):
    employer_id = serializers.IntegerField(source="opportunity.employer.id", read_only=True)
    employer_name = serializers.CharField(source="opportunity.employer.name", read_only=True)
    opportunity_id = serializers.IntegerField(source="opportunity.id", read_only=True)
    opportunity_title = serializers.CharField(source="opportunity.title", read_only=True)
    student_id = serializers.IntegerField(source="student.id", read_only=True)
    student_username = serializers.CharField(source="student.username", read_only=True)

    class Meta:
        model = OpportunityInvitation
        fields = [
            "id",
            "employer_id",
            "employer_name",
            "opportunity_id",
            "opportunity_title",
            "student_id",
            "student_username",
            "status",
            "message",
            "created_at",
            "responded_at",
        ]
        read_only_fields = fields
