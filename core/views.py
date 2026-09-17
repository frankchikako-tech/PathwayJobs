from django.db import connection
from django.db.utils import OperationalError
from django.http import JsonResponse
from django.shortcuts import redirect, render

_DASHBOARD_URL_NAME_BY_ROLE = {
    "student": "student-dashboard",
    "employer": "dashboard",
    "admin": "staff-dashboard",
}


def home(request):
    """An authenticated user has nowhere useful to do at `/` — their own
    dashboard is that page — so this sends them straight there instead of
    showing the anonymous landing content a second time after login/
    `LOGIN_REDIRECT_URL`. Anonymous visitors still see the plain landing
    page below."""
    if request.user.is_authenticated:
        target = _DASHBOARD_URL_NAME_BY_ROLE.get(request.user.role)
        if target:
            return redirect(target)
    return render(request, "home.html")


def health_live(request):
    """Liveness only — the process is up and serving requests. No
    dependency check, so a database outage never makes this fail; that's
    what `health_ready` is for. Never exposes credentials, hostnames, or
    stack traces."""
    return JsonResponse({"status": "ok"})


def health_ready(request):
    """Readiness — the process can actually serve a real request, i.e.
    the database is reachable. `SELECT 1` only, never a table read, so
    this stays cheap regardless of data volume. Deliberately returns only
    a boolean-shaped payload, nothing about which host/port/engine is
    behind it."""
    try:
        with connection.cursor() as cursor:
            cursor.execute("SELECT 1")
            cursor.fetchone()
    except OperationalError:
        return JsonResponse({"status": "unavailable"}, status=503)
    return JsonResponse({"status": "ok"})
