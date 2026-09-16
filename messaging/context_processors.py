"""Same mechanism `notifications.context_processors` already uses — adds
exactly one cheap value, `unread_conversation_count`, so the nav
"Messages" badge can render on every page without every view remembering
to compute it."""

from .queries import unread_conversation_count


def messaging(request):
    if not request.user.is_authenticated:
        return {}
    return {"unread_conversation_count": unread_conversation_count(request.user)}
