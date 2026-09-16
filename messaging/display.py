"""Small, pure display helpers shared by the API serializers and the web
views — kept in one place so "how a conversation is labeled/attributed"
can never drift between the two front doors."""

from .models import Conversation


def context_label(conversation):
    if conversation.context_type == Conversation.ContextType.APPLICATION:
        return f"Application: {conversation.application.opportunity.title}"
    return f"Experience: {conversation.experience_participation.opportunity.title}"


def other_participant_display(conversation, viewer):
    """The employer's company name to a student viewer (already public
    everywhere else); the student's username to an employer viewer
    (already shown to them on every candidate/application page for this
    same relationship) — never an email, never resolved for anyone who
    isn't an actual participant of this conversation."""
    if viewer.id == conversation.student_id:
        return conversation.employer.name
    return conversation.student.username
