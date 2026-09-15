"""Server-rendered Evidence Profile views (Phase 3.0). One page serves
every viewer (student self / authorized employer / anonymous), exactly
like `PublicStudentProfileView` — see students/evidence.py for how
visibility and per-section scoping are resolved.
"""

from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.views import View

from accounts.models import User
from core.mixins import RoleRequiredMixin

from .evidence import build_evidence_profile


class StudentRoleRequiredMixin(RoleRequiredMixin):
    required_role = User.Role.STUDENT


class StudentEvidenceProfileView(View):
    """`/students/<username>/evidence/` — mirrors
    `PublicStudentProfileView`'s own URL shape and 404-not-403 convention:
    an unauthorized viewer never learns whether a private evidence
    profile exists."""

    def get(self, request, username):
        student = get_object_or_404(User, username=username, role=User.Role.STUDENT)
        data = build_evidence_profile(student, request.user)
        if data is None:
            raise Http404
        data["student"] = student
        return render(request, "students/evidence_profile.html", data)


class MyEvidenceProfileView(StudentRoleRequiredMixin, View):
    """`/profile/evidence/` — a convenience redirect to the student's own
    evidence profile at its one canonical URL, rather than duplicating
    the view/template for the "viewing my own" case."""

    def get(self, request):
        return redirect("student-evidence-profile", username=request.user.username)
