"""Registered in TEMPLATES.OPTIONS.context_processors (settings.py) —
the same mechanism `django.contrib.auth`/`django.contrib.messages`
already use to make `user`/`messages` available on every template without
every view passing them explicitly. Adds exactly one cheap value,
`unread_notification_count`, so the nav bell badge can render on every
page without every single view in this project needing to remember to
compute it.
"""

from .queries import unread_count


def notifications(request):
    if not request.user.is_authenticated:
        return {}
    return {"unread_notification_count": unread_count(request.user)}
