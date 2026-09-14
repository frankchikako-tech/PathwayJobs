"""Server-rendered (session-authenticated) views for the employer-facing
web UI — the dashboard and company-profile editor. These are plain Django
views, separate from the DRF API in views.py, but they operate on the same
Employer model and the same transition_employer_status service — there is
no second employer model or second verification workflow here.
"""

from django.contrib.auth.mixins import LoginRequiredMixin, UserPassesTestMixin
from django.shortcuts import redirect, render
from django.urls import reverse
from django.views import View

from accounts.models import User
from core.models import AuditLog

from .forms import EmployerProfileForm

RECENT_ACTIVITY_LIMIT = 10


class EmployerRoleRequiredMixin(LoginRequiredMixin, UserPassesTestMixin):
    """Unauthenticated -> redirect to login (LoginRequiredMixin's default).
    Authenticated but wrong role (student/admin) -> 403 page, not a login
    redirect, since redirecting an already-authenticated user to log in
    again would be confusing and wrong."""

    login_url = "login"

    def test_func(self):
        return self.request.user.role == User.Role.EMPLOYER

    def handle_no_permission(self):
        if not self.request.user.is_authenticated:
            return super().handle_no_permission()
        return render(self.request, "errors/403.html", status=403)


class DashboardView(EmployerRoleRequiredMixin, View):
    def get(self, request):
        employer = getattr(request.user, "employer_profile", None)
        if employer is None:
            return redirect("company-profile-edit")

        # Real data only: opportunities/applications/pipeline stages don't
        # exist yet (later milestones), so those sections are intentionally
        # left as "coming soon" rather than showing fabricated zeros dressed
        # up as if the underlying features already existed. Recent activity
        # IS real, drawn from this employer's own audit trail.
        activity = AuditLog.objects.filter(
            target_type="Employer", target_id=str(employer.pk)
        ).order_by("-created_at")[:RECENT_ACTIVITY_LIMIT]

        # Real data only, as in Phase 2.2 — opportunities now exist (Phase
        # 2.3), so this section is no longer a placeholder. Applications
        # still don't exist (Phase 2.4), so nothing here claims otherwise.
        opportunities = employer.opportunities.all()
        recent_opportunities = opportunities[:5]
        opportunity_counts = {
            "total": opportunities.count(),
            "published": opportunities.filter(status="published").count(),
            "draft": opportunities.filter(status="draft").count(),
        }

        quick_actions = [
            {
                "label": "Post a Job",
                "url": f"{reverse('opportunity-create')}?type=job",
                "enabled": True,
            },
            {
                "label": "Create Internship",
                "url": f"{reverse('opportunity-create')}?type=internship",
                "enabled": True,
            },
            {"label": "Create Training Program", "url": None, "enabled": False},
            {"label": "View Applicants", "url": None, "enabled": False},
            {
                "label": "Edit Company Profile",
                "url": reverse("company-profile-edit"),
                "enabled": True,
            },
        ]

        context = {
            "employer": employer,
            "completeness": employer.profile_completeness(),
            "activity": activity,
            "quick_actions": quick_actions,
            "recent_opportunities": recent_opportunities,
            "opportunity_counts": opportunity_counts,
        }
        return render(request, "employers/dashboard.html", context)


class CompanyProfileEditView(EmployerRoleRequiredMixin, View):
    def get(self, request):
        employer = getattr(request.user, "employer_profile", None)
        form = EmployerProfileForm(instance=employer)
        return render(request, "employers/company_form.html", {"form": form, "employer": employer})

    def post(self, request):
        employer = getattr(request.user, "employer_profile", None)
        form = EmployerProfileForm(request.POST, request.FILES, instance=employer)
        if form.is_valid():
            obj = form.save(commit=False)
            obj.owner = request.user
            obj.save()
            return redirect("dashboard")
        return render(
            request,
            "employers/company_form.html",
            {"form": form, "employer": employer},
            status=400,
        )
