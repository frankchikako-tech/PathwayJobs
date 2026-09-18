"""Server-rendered notification center — deliberately available to any
authenticated user regardless of role (`LoginRequiredMixin` alone, not
`RoleRequiredMixin`), since both students and employers receive
notifications and there is exactly one shared page/URL for both, the same
"one URL for every viewer" shape already used by the Evidence Profile
(Phase 3.0)."""

from django.contrib import messages
from django.contrib.auth.mixins import LoginRequiredMixin
from django.core.paginator import Paginator
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views import View

from core.utils import safe_next_url

from .forms import NotificationPreferenceForm
from .models import Notification
from .queries import mark_all_read, mark_read, notifications_for
from .services import get_or_create_preference

PAGE_SIZE = 20


class NotificationListView(LoginRequiredMixin, View):
    def get(self, request):
        unread_only = request.GET.get("unread") == "true"
        queryset = notifications_for(request.user, unread_only=unread_only)
        paginator = Paginator(queryset, PAGE_SIZE)
        page_obj = paginator.get_page(request.GET.get("page"))
        return render(
            request,
            "notifications/list.html",
            {"page_obj": page_obj, "unread_only": unread_only},
        )


class NotificationOpenView(LoginRequiredMixin, View):
    """GET /notifications/<id>/open/ — marks the notification read, then
    redirects to its stored, server-generated `url` (never a
    client-supplied one — see Notification.url's docstring on why an open
    redirect is structurally impossible here). Falls back to the
    notification list itself if `url` is blank for any reason, rather
    than redirecting to nothing."""

    def get(self, request, pk):
        notification = get_object_or_404(Notification, pk=pk, recipient=request.user)
        mark_read(notification)
        return redirect(notification.url or reverse("notification-list"))


class MarkNotificationReadView(LoginRequiredMixin, View):
    def post(self, request, pk):
        notification = get_object_or_404(Notification, pk=pk, recipient=request.user)
        mark_read(notification)
        return redirect(safe_next_url(request, "notification-list"))


class MarkAllNotificationsReadView(LoginRequiredMixin, View):
    def post(self, request):
        mark_all_read(request.user)
        messages.success(request, "All notifications marked as read.")
        return redirect(safe_next_url(request, "notification-list"))


class NotificationPreferencesView(LoginRequiredMixin, View):
    def get(self, request):
        preference = get_or_create_preference(request.user)
        form = NotificationPreferenceForm(instance=preference)
        return render(request, "notifications/preferences.html", {"form": form})

    def post(self, request):
        preference = get_or_create_preference(request.user)
        form = NotificationPreferenceForm(request.POST, instance=preference)
        if form.is_valid():
            form.save()
            messages.success(request, "Notification preferences saved.")
            return redirect("notification-preferences")
        return render(request, "notifications/preferences.html", {"form": form}, status=400)
