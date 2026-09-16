"""Server-rendered views for opportunity management (employer-facing) and
opportunity discovery (public/student-facing). Employer views never accept
an opportunity's employer/company from the client — ownership is always
derived from request.user.employer_profile, then used as a filter in the
same query that fetches the object, so an opportunity belonging to another
employer 404s rather than 403s (it never confirms the ID exists at all).
"""

from django.contrib import messages
from django.core.paginator import Paginator
from django.db.models import Count
from django.shortcuts import get_object_or_404, redirect, render
from django.views import View

from applications.models import Application
from assessments.models import Assessment
from employers.models import Employer
from employers.web_views import EmployerRoleRequiredMixin

from .forms import OpportunityForm
from .models import Opportunity
from .queries import filter_opportunities, order_opportunities, published_queryset
from .services import (
    ACTION_TARGET_STATUS,
    ALLOWED_TRANSITIONS,
    EmployerNotEligibleError,
    InvalidTransitionError,
    NotPublishableError,
    transition_opportunity_status,
)

PUBLIC_PAGE_SIZE = 10


def _require_employer(request):
    """Returns the caller's Employer, or None if they haven't created a
    company profile yet (mirrors the same check the Phase 2.2 dashboard
    uses, so the two stay consistent)."""
    return getattr(request.user, "employer_profile", None)


class OpportunityListView(EmployerRoleRequiredMixin, View):
    """The employer's own opportunity management page — every status,
    including drafts, but only this employer's own rows."""

    def get(self, request):
        employer = _require_employer(request)
        if employer is None:
            return redirect("company-profile-edit")
        opportunities = employer.opportunities.all().annotate(
            application_count=Count("applications", distinct=True)
        )
        return render(
            request,
            "opportunities/manage_list.html",
            {
                "opportunities": opportunities,
                "employer": employer,
                "next_statuses": ALLOWED_TRANSITIONS,
            },
        )


class OpportunityCreateView(EmployerRoleRequiredMixin, View):
    def get(self, request):
        employer = _require_employer(request)
        if employer is None:
            return redirect("company-profile-edit")
        initial = {}
        requested_type = request.GET.get("type")
        if requested_type in Opportunity.OpportunityType.values:
            initial["opportunity_type"] = requested_type
        form = OpportunityForm(initial=initial)
        return render(request, "opportunities/form.html", {"form": form, "opportunity": None})

    def post(self, request):
        employer = _require_employer(request)
        if employer is None:
            return redirect("company-profile-edit")
        form = OpportunityForm(request.POST)
        if form.is_valid():
            opportunity = form.save(commit=False)
            opportunity.employer = employer
            opportunity.save()
            form.save_skills(opportunity)
            messages.success(request, f"'{opportunity.title}' saved as a draft.")
            return redirect("opportunity-list")
        return render(
            request, "opportunities/form.html", {"form": form, "opportunity": None}, status=400
        )


class OpportunityEditView(EmployerRoleRequiredMixin, View):
    def _get_opportunity_or_403(self, request, pk):
        employer = _require_employer(request)
        opportunity = get_object_or_404(Opportunity, pk=pk, employer=employer)
        return opportunity

    def get(self, request, pk):
        opportunity = self._get_opportunity_or_403(request, pk)
        if opportunity.status == Opportunity.Status.ARCHIVED:
            return render(request, "errors/403.html", status=403)
        form = OpportunityForm(instance=opportunity)
        return render(
            request, "opportunities/form.html", {"form": form, "opportunity": opportunity}
        )

    def post(self, request, pk):
        opportunity = self._get_opportunity_or_403(request, pk)
        if opportunity.status == Opportunity.Status.ARCHIVED:
            return render(request, "errors/403.html", status=403)
        form = OpportunityForm(request.POST, instance=opportunity)
        if form.is_valid():
            obj = form.save(commit=False)
            obj.save()
            form.save_skills(obj)
            messages.success(request, f"'{obj.title}' updated.")
            return redirect("opportunity-list")
        return render(
            request,
            "opportunities/form.html",
            {"form": form, "opportunity": opportunity},
            status=400,
        )


class OpportunityPreviewView(EmployerRoleRequiredMixin, View):
    """Lets an employer see any of their own opportunities (any status,
    including drafts) rendered the way a student would see it once
    published. Distinct from PublicOpportunityDetailView, which only ever
    serves PUBLISHED opportunities to anyone, owner or not."""

    def get(self, request, pk):
        employer = _require_employer(request)
        opportunity = get_object_or_404(Opportunity, pk=pk, employer=employer)
        assessment = getattr(opportunity, "assessment", None)
        return render(
            request,
            "opportunities/detail.html",
            {"opportunity": opportunity, "is_preview": True, "assessment": assessment},
        )


class OpportunityActionView(EmployerRoleRequiredMixin, View):
    """POST /opportunities/<pk>/<action>/ — publish/pause/reopen/close/archive.
    Status changes only ever happen through transition_opportunity_status,
    which enforces the allow-list and writes the audit log — this view
    never sets `opportunity.status` directly."""

    def post(self, request, pk, action):
        employer = _require_employer(request)
        opportunity = get_object_or_404(Opportunity, pk=pk, employer=employer)
        target_status = ACTION_TARGET_STATUS.get(action)
        if target_status is None:
            messages.error(request, f"Unknown action '{action}'.")
            return redirect("opportunity-list")
        try:
            transition_opportunity_status(opportunity, target_status, actor=request.user)
            messages.success(
                request, f"'{opportunity.title}' is now {opportunity.get_status_display().lower()}."
            )
        except NotPublishableError as exc:
            messages.error(request, "Cannot publish yet: " + " ".join(exc.missing_fields))
        except EmployerNotEligibleError as exc:
            messages.error(request, str(exc))
        except InvalidTransitionError as exc:
            messages.error(request, str(exc))
        return redirect("opportunity-list")


class PublicOpportunityListView(View):
    """Public opportunity discovery — students or anonymous visitors.
    Only ever queries status=PUBLISHED; drafts/paused/closed/archived
    opportunities are structurally excluded from this queryset, not just
    hidden in the template."""

    def get(self, request):
        queryset = filter_opportunities(published_queryset(), request.GET)
        sort_param = request.GET.get("sort", "recent")
        queryset, sort = order_opportunities(queryset, sort_param)

        paginator = Paginator(queryset, PUBLIC_PAGE_SIZE)
        page_obj = paginator.get_page(request.GET.get("page"))

        locations = (
            published_queryset()
            .exclude(location="")
            .values_list("location", flat=True)
            .distinct()
            .order_by("location")
        )

        context = {
            "page_obj": page_obj,
            "query": request.GET.get("q", "").strip(),
            "selected_type": request.GET.get("type", ""),
            "selected_work_mode": request.GET.get("work_mode", ""),
            "selected_location": request.GET.get("location", ""),
            "selected_sort": sort,
            "locations": locations,
            "opportunity_types": Opportunity.OpportunityType.choices,
            "work_modes": Employer.WorkMode.choices,
        }
        return render(request, "opportunities/public_list.html", context)


class PublicOpportunityDetailView(View):
    def get(self, request, pk):
        opportunity = get_object_or_404(published_queryset(), pk=pk)
        existing_application = None
        if request.user.is_authenticated and request.user.role == "student":
            existing_application = Application.objects.filter(
                opportunity=opportunity, student=request.user
            ).first()
        assessment = getattr(opportunity, "assessment", None)
        if assessment is not None and assessment.status != Assessment.Status.ACTIVE:
            assessment = None
        return render(
            request,
            "opportunities/detail.html",
            {
                "opportunity": opportunity,
                "is_preview": False,
                "existing_application": existing_application,
                "assessment": assessment,
            },
        )
