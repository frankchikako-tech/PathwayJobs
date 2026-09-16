"""Server-rendered (session-authenticated) views for the employer-facing
web UI — the dashboard and company-profile editor. These are plain Django
views, separate from the DRF API in views.py, but they operate on the same
Employer model and the same transition_employer_status service — there is
no second employer model or second verification workflow here.
"""

from django.db.models import Count
from django.shortcuts import redirect, render
from django.urls import reverse
from django.views import View

from accounts.models import User
from applications.models import Application, JobOffer
from core.mixins import RoleRequiredMixin
from core.models import AuditLog
from engagement.models import CandidateInterest, OpportunityInvitation
from messaging.display import context_label as message_context_label
from messaging.queries import conversations_for_employer, unread_conversation_count_for_employer
from notifications.models import Notification
from saved_searches.models import EmployerTalentSearch
from students.models import SavedCandidate

from .forms import EmployerProfileForm

RECENT_ACTIVITY_LIMIT = 10


def _employer_application_counts(employer):
    """One grouped-count query across every one of this employer's
    opportunities, not one query per opportunity — avoids N+1 as the
    number of opportunities grows."""
    rows = (
        Application.objects.filter(opportunity__employer=employer)
        .values("status")
        .annotate(count=Count("id"))
    )
    counts = {status: 0 for status, _ in Application.Status.choices}
    for row in rows:
        counts[row["status"]] = row["count"]
    counts["total"] = sum(counts.values())
    counts["needs_review"] = (
        counts[Application.Status.APPLIED] + counts[Application.Status.UNDER_REVIEW]
    )
    return counts


class EmployerRoleRequiredMixin(RoleRequiredMixin):
    required_role = User.Role.EMPLOYER


class DashboardView(EmployerRoleRequiredMixin, View):
    def get(self, request):
        employer = getattr(request.user, "employer_profile", None)
        if employer is None:
            return redirect("company-profile-edit")

        # Real data only, always — every dashboard section here is backed
        # by an actual query against this employer's own rows, never a
        # fabricated placeholder number.
        activity = AuditLog.objects.filter(
            target_type="Employer", target_id=str(employer.pk)
        ).order_by("-created_at")[:RECENT_ACTIVITY_LIMIT]

        opportunities = employer.opportunities.all()
        recent_opportunities = opportunities[:5]
        opportunity_counts = {
            "total": opportunities.count(),
            "published": opportunities.filter(status="published").count(),
            "draft": opportunities.filter(status="draft").count(),
        }
        application_counts = _employer_application_counts(employer)
        recent_applications = (
            Application.objects.filter(opportunity__employer=employer)
            .select_related("student", "opportunity")
            .order_by("-submitted_at")[:5]
        )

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
            {
                "label": "Create Experience Opportunity",
                "url": f"{reverse('opportunity-create')}?type=experience",
                "enabled": True,
            },
            {
                "label": "View Applicants",
                "url": reverse("opportunity-list"),
                "enabled": True,
            },
            {
                "label": "Discover Talent",
                "url": reverse("talent-discover"),
                "enabled": True,
            },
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
            "application_counts": application_counts,
            "recent_applications": recent_applications,
            "saved_candidate_count": SavedCandidate.objects.filter(employer=employer).count(),
            "active_interest_count": CandidateInterest.objects.filter(
                employer=employer, status=CandidateInterest.Status.ACTIVE
            ).count(),
            "pending_invitation_count": OpportunityInvitation.objects.filter(
                opportunity__employer=employer, status=OpportunityInvitation.Status.PENDING
            ).count(),
            "pending_offer_count": JobOffer.objects.filter(
                application__opportunity__employer=employer, status=JobOffer.Status.PENDING
            ).count(),
            "active_talent_search_count": EmployerTalentSearch.objects.filter(
                employer=employer, is_active=True
            ).count(),
            "recent_talent_search_alerts": Notification.objects.filter(
                recipient=employer.owner,
                notification_type=Notification.NotificationType.TALENT_SEARCH_MATCH,
            ).order_by("-created_at")[:5],
            "unread_message_count": unread_conversation_count_for_employer(employer),
            "recent_conversations": [
                {"conversation": conv, "context_label": message_context_label(conv)}
                for conv in conversations_for_employer(employer)[:5]
            ],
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
