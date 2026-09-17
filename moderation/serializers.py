"""Explicit, hand-built serializers — never a blind full-object dump of
`User`/`Application`/`Message`/etc. (Section 12's "do not expose
sensitive fields unnecessarily"). Two distinct report serializers exist
specifically so a client can never receive staff-only fields
(`internal_notes`/`resolution_reason`/`assigned_to`) through the
reporter-facing path, regardless of which view is used — the field list
itself is the enforcement, not a runtime check."""

from rest_framework import serializers

from .models import ModerationReport

MAX_DESCRIPTION_LENGTH = 2000


def _target_summary(report):
    """A small, target-type-specific dict — never the full related
    object. Built once here so both the list and detail serializers stay
    in sync automatically."""
    target_type = report.target_type
    if target_type == ModerationReport.TargetType.OPPORTUNITY:
        opportunity = report.opportunity
        return {
            "title": opportunity.title,
            "employer_name": opportunity.employer.name,
            "status": opportunity.status,
            "is_disabled_by_staff": opportunity.is_disabled_by_staff,
        }
    if target_type == ModerationReport.TargetType.USER:
        user = report.reported_user
        return {"username": user.username, "role": user.role, "is_active": user.is_active}
    if target_type == ModerationReport.TargetType.APPLICATION:
        application = report.application
        return {
            "opportunity_title": application.opportunity.title,
            "student_username": application.student.username,
            "employer_name": application.opportunity.employer.name,
            "status": application.status,
        }
    if target_type == ModerationReport.TargetType.EXPERIENCE_PARTICIPATION:
        participation = report.experience_participation
        return {
            "opportunity_title": participation.opportunity.title,
            "student_username": participation.student.username,
            "employer_name": participation.opportunity.employer.name,
            "status": participation.status,
        }
    if target_type == ModerationReport.TargetType.MESSAGE:
        message = report.message
        return {
            "sender_username": message.sender.username,
            "created_at": message.created_at,
            "body": message.body,
            "conversation_id": message.conversation_id,
        }
    if target_type == ModerationReport.TargetType.CONVERSATION:
        conversation = report.conversation
        return {
            "context_type": conversation.context_type,
            "student_username": conversation.student.username,
            "employer_name": conversation.employer.name,
        }
    return {}


class ModerationReportListSerializer(serializers.ModelSerializer):
    """Staff queue rows."""

    reporter_username = serializers.CharField(
        source="reporter.username", read_only=True, default=None
    )
    assigned_to_username = serializers.CharField(
        source="assigned_to.username", read_only=True, default=None
    )
    target_summary = serializers.SerializerMethodField()

    class Meta:
        model = ModerationReport
        fields = [
            "id",
            "target_type",
            "target_summary",
            "reason",
            "status",
            "reporter_username",
            "assigned_to_username",
            "created_at",
        ]
        read_only_fields = fields

    def get_target_summary(self, report):
        return _target_summary(report)


class ModerationReportDetailSerializer(ModerationReportListSerializer):
    """Staff-only — adds everything `ModerationReportListSerializer`
    deliberately leaves out: description, internal notes, resolution
    details. Never used on any reporter-facing endpoint."""

    resolved_by_username = serializers.CharField(
        source="resolved_by.username", read_only=True, default=None
    )

    class Meta(ModerationReportListSerializer.Meta):
        fields = ModerationReportListSerializer.Meta.fields + [
            "description",
            "internal_notes",
            "resolution_reason",
            "assigned_at",
            "resolved_at",
            "resolved_by_username",
            "updated_at",
        ]
        read_only_fields = fields


class MyModerationReportSerializer(serializers.ModelSerializer):
    """The reporter's own view of their report — status and dates only.
    Deliberately excludes `internal_notes`/`resolution_reason`/
    `assigned_to`/`resolved_by` (Section 17's explicit "do not expose
    staff notes or identity" instruction) and even `target_summary` is
    left out here: the reporter already knows what they reported, and
    re-serializing the live target risks showing them a state change
    (e.g. the target being disabled) framed as if it were part of their
    own report record."""

    class Meta:
        model = ModerationReport
        fields = ["id", "target_type", "reason", "status", "created_at", "resolved_at"]
        read_only_fields = fields


class ReportCreateSerializer(serializers.Serializer):
    target_type = serializers.ChoiceField(choices=ModerationReport.TargetType.choices)
    target_id = serializers.IntegerField()
    reason = serializers.ChoiceField(choices=ModerationReport.Reason.choices)
    description = serializers.CharField(
        max_length=MAX_DESCRIPTION_LENGTH, required=False, allow_blank=True
    )


class ResolutionSerializer(serializers.Serializer):
    reason = serializers.CharField(max_length=2000)


class InternalNoteSerializer(serializers.Serializer):
    note = serializers.CharField(max_length=2000)


class MessageContextSerializer(serializers.Serializer):
    """One entry in the bounded before/reported/after context list — a
    message serialized just for this staff-review purpose, deliberately
    not reusing `messaging.serializers.MessageSerializer` (which is
    participant-facing and carries an `is_mine` field meaningless here)."""

    id = serializers.IntegerField()
    sender_username = serializers.CharField(source="sender.username")
    body = serializers.CharField()
    created_at = serializers.DateTimeField()
    is_reported = serializers.SerializerMethodField()

    def get_is_reported(self, message):
        return message.pk == self.context.get("reported_message_id")
