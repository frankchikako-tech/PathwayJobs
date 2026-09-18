"""Server-rendered saved-search views. "Save this search" on the
existing discovery pages reads the *actual* filter state already in the
request's query string — never a second, template-authored copy of the
filter fields — so the saved criteria always matches what the user was
actually looking at."""

from django.contrib import messages
from django.shortcuts import get_object_or_404, redirect, render
from django.views import View

from accounts.models import User
from core.mixins import RoleRequiredMixin
from core.utils import safe_next_url
from employers.web_views import EmployerRoleRequiredMixin

from . import services
from .models import EmployerTalentSearch, StudentOpportunitySearch

# The exact param names the canonical discovery filters accept — see
# criteria.py's docstring. Only these are ever pulled from a request's
# querystring into a new saved search's criteria.
TALENT_CRITERIA_PARAMS = [
    "q",
    "skill_match",
    "work_mode",
    "availability",
    "education_field",
    "country",
    "city",
    "employment_interest",
    "min_completeness",
]
OPPORTUNITY_CRITERIA_PARAMS = ["q", "type", "work_mode", "location"]


class StudentRoleRequiredMixin(RoleRequiredMixin):
    required_role = User.Role.STUDENT


def _caller_employer(request):
    return getattr(request.user, "employer_profile", None)


def _talent_criteria_from_querystring(get_params):
    criteria = {key: get_params[key] for key in TALENT_CRITERIA_PARAMS if get_params.get(key)}
    skills = (get_params.get("skills") or "").strip()
    if skills:
        criteria["skills"] = [name.strip() for name in skills.split(",") if name.strip()]
    return criteria


def _opportunity_criteria_from_querystring(get_params):
    return {key: get_params[key] for key in OPPORTUNITY_CRITERIA_PARAMS if get_params.get(key)}


# --- Employer ---


class SavedTalentSearchListView(EmployerRoleRequiredMixin, View):
    def get(self, request):
        employer = _caller_employer(request)
        if employer is None:
            return redirect("company-profile-edit")
        searches = EmployerTalentSearch.objects.filter(employer=employer)
        return render(request, "saved_searches/employer_list.html", {"searches": searches})


class SaveTalentSearchView(EmployerRoleRequiredMixin, View):
    """POST /talent/save-search/ — from the talent-discovery page's own
    filter form, reusing its exact current query string."""

    def post(self, request):
        employer = _caller_employer(request)
        if employer is None:
            messages.error(request, "Complete your company profile before saving a search.")
            return redirect("company-profile-edit")
        name = (request.POST.get("name") or "").strip()
        if not name:
            messages.error(request, "Give your saved search a name.")
            return redirect(safe_next_url(request, "talent-discover"))
        criteria = _talent_criteria_from_querystring(request.POST)
        try:
            services.create_talent_search(employer, name, criteria)
            messages.success(request, f"Saved search '{name}'.")
        except services.TooManySavedSearchesError as exc:
            messages.error(request, str(exc))
        return redirect("saved-talent-searches")


class TalentSearchActionView(EmployerRoleRequiredMixin, View):
    def post(self, request, pk, action):
        employer = _caller_employer(request)
        search = get_object_or_404(EmployerTalentSearch, pk=pk, employer=employer)
        if action in ("activate", "deactivate"):
            services.set_active(search, action == "activate")
            messages.success(request, f"Search '{search.name}' {action}d.")
        elif action == "delete":
            services.delete_talent_search(search)
            messages.success(request, "Saved search deleted.")
        else:
            messages.error(request, f"Unknown action '{action}'.")
        return redirect("saved-talent-searches")


# --- Student ---


class SavedOpportunitySearchListView(StudentRoleRequiredMixin, View):
    def get(self, request):
        searches = StudentOpportunitySearch.objects.filter(student=request.user)
        return render(request, "saved_searches/student_list.html", {"searches": searches})


class SaveOpportunitySearchView(StudentRoleRequiredMixin, View):
    """POST /find-opportunities/save-search/"""

    def post(self, request):
        name = (request.POST.get("name") or "").strip()
        if not name:
            messages.error(request, "Give your saved search a name.")
            return redirect(safe_next_url(request, "opportunity-browse"))
        criteria = _opportunity_criteria_from_querystring(request.POST)
        try:
            services.create_opportunity_search(request.user, name, criteria)
            messages.success(request, f"Saved search '{name}'.")
        except services.TooManySavedSearchesError as exc:
            messages.error(request, str(exc))
        return redirect("saved-opportunity-searches")


class OpportunitySearchActionView(StudentRoleRequiredMixin, View):
    def post(self, request, pk, action):
        search = get_object_or_404(StudentOpportunitySearch, pk=pk, student=request.user)
        if action in ("activate", "deactivate"):
            services.set_active(search, action == "activate")
            messages.success(request, f"Search '{search.name}' {action}d.")
        elif action == "delete":
            services.delete_opportunity_search(search)
            messages.success(request, "Saved search deleted.")
        else:
            messages.error(request, f"Unknown action '{action}'.")
        return redirect("saved-opportunity-searches")
