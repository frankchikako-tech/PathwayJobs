from django.db import connection
from django.db.utils import OperationalError
from django.http import JsonResponse
from django.shortcuts import render
from django.urls import reverse


def _home_cta(user):
    """The homepage's primary/secondary call-to-action, adapted by who's
    looking at it (Section 20 — never show "Register" to someone already
    signed in when a more useful action exists). Built per-request, not
    at module import time — `reverse()` needs the URL resolver fully
    loaded, which isn't guaranteed yet while `pathwayjobs/urls.py`
    itself is still being imported (a real `KeyError` this raised the
    first time, from a module-level `reverse_lazy(...) + "?query"`
    forcing eager evaluation of the lazy reference during that import).

    Phase 4.1 had this view redirect an authenticated visitor straight
    to their dashboard instead of ever rendering this page; that's
    reversed here on purpose — the homepage now tells the product story
    for every visitor, authenticated or not, per this phase's own
    explicit brief, and a signed-in visitor can always still reach their
    dashboard from the nav or this same CTA."""
    if user.is_authenticated and user.role == "student":
        return {
            "primary_label": "Explore Opportunities",
            "primary_url": reverse("opportunity-browse"),
            "secondary_label": "Go to My Dashboard",
            "secondary_url": reverse("student-dashboard"),
        }
    if user.is_authenticated and user.role == "employer":
        return {
            "primary_label": "Find Talent",
            "primary_url": reverse("talent-discover"),
            "secondary_label": "Go to My Dashboard",
            "secondary_url": reverse("dashboard"),
        }
    if user.is_authenticated and user.role == "admin":
        return {
            "primary_label": "Go to Operations",
            "primary_url": reverse("staff-dashboard"),
            "secondary_label": "Browse Opportunities",
            "secondary_url": reverse("opportunity-browse"),
        }
    return {
        "primary_label": "Find Opportunities",
        "primary_url": reverse("opportunity-browse"),
        "secondary_label": "I'm an Employer",
        "secondary_url": reverse("register-page") + "?role=employer",
    }


def home(request):
    return render(request, "home.html", {"cta": _home_cta(request.user)})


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
