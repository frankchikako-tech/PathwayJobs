"""Explicit, hand-built serializers — never `fields = "__all__"` on
`User`/`Employer`/`Application` (Section 19's "do not serialize entire
User or Employer models" requirement). Every field here is something
safe for a conversation's other participant to see."""

from rest_framework import serializers

from .display import context_label, other_participant_display
from .models import Conversation, Message
from .queries import unread_count_for
from .services import MAX_MESSAGE_LENGTH, can_send_new_messages


class ConversationSerializer(serializers.ModelSerializer):
    context_label = serializers.SerializerMethodField()
    other_participant = serializers.SerializerMethodField()
    unread_count = serializers.SerializerMethodField()
    can_send_messages = serializers.SerializerMethodField()
    application_id = serializers.IntegerField(read_only=True)
    experience_participation_id = serializers.IntegerField(read_only=True)

    class Meta:
        model = Conversation
        fields = [
            "id",
            "context_type",
            "context_label",
            "other_participant",
            "application_id",
            "experience_participation_id",
            "last_message_preview",
            "last_message_at",
            "unread_count",
            "can_send_messages",
            "created_at",
        ]
        read_only_fields = fields

    def get_context_label(self, conversation):
        return context_label(conversation)

    def get_other_participant(self, conversation):
        return other_participant_display(conversation, self.context["request"].user)

    def get_unread_count(self, conversation):
        return unread_count_for(conversation, self.context["request"].user)

    def get_can_send_messages(self, conversation):
        return can_send_new_messages(conversation)


class MessageSerializer(serializers.ModelSerializer):
    sender_username = serializers.CharField(source="sender.username", read_only=True)
    is_mine = serializers.SerializerMethodField()

    class Meta:
        model = Message
        fields = ["id", "sender_username", "is_mine", "body", "created_at"]
        read_only_fields = fields

    def get_is_mine(self, message):
        return message.sender_id == self.context["request"].user.id


class MessageCreateSerializer(serializers.Serializer):
    body = serializers.CharField(max_length=MAX_MESSAGE_LENGTH, trim_whitespace=True)
