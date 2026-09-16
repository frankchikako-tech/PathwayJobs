from rest_framework import serializers

from .models import Notification


class NotificationSerializer(serializers.ModelSerializer):
    """Recipient-facing — no `select_related`/`prefetch_related`-worthy
    joins at all: every field is a plain column on `Notification` itself
    (title/message/url were computed once, at creation time, precisely so
    this serializer never needs to walk into `Application`/
    `AssessmentAttempt`/etc. per row — see notifications/services.py's
    module docstring). `actor` is deliberately never resolved to a
    username here — a conservative, no-actor-identity-leak stance for
    this phase (see ARCHITECTURE.md's "Notifications" — "Actor privacy").
    `event_key`/`target_type`/`target_id` are internal/idempotency
    plumbing, never serialized."""

    is_read = serializers.BooleanField(read_only=True)
    actor = serializers.SerializerMethodField()

    class Meta:
        model = Notification
        fields = [
            "id",
            "notification_type",
            "title",
            "message",
            "is_read",
            "created_at",
            "url",
            "actor",
        ]
        read_only_fields = fields

    def get_actor(self, obj):
        return None
