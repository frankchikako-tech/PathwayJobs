"""Server-rendered employer talent-discovery views. Employer-only (see
employers/web_views.py::EmployerRoleRequiredMixin) — students and
anonymous visitors never reach these, which is a different authorization
path from both the public profile page and the employer-via-application
candidate page. See ARCHITECTURE.md's "Talent Discovery" section for why
these three paths are kept structurally separate.
"""

from django.contrib import messages
from django.core.paginator import Paginator
from django.shortcuts import get_object_or_404, redirect, render
from django.views import View

from accounts.models import User
from core.utils import safe_next_url
from employers.web_views import EmployerRoleRequiredMixin
from engagement.models import CandidateInterest

from .models import SavedCandidate, StudentProfile
from .queries import filter_and_sort_talent

RESULTS_PAGE_SIZE = 12


def _require_employer(request):
    return getattr(request.user, "employer_profile", None)


class TalentDiscoveryView(EmployerRoleRequiredMixin, View):
    """Browsing talent doesn't require a completed company profile —
    `employer` may be None here, and the template/context below already
    handle that (saved_usernames stays empty). Saving a candidate does
    require one, since SavedCandidate.employer is a required FK — see
    SaveCandidateView."""

    def get(self, request):
        employer = _require_employer(request)
        if employer is not None and employer.is_suspended:
            messages.error(
                request,
                "Your company's account is suspended. Contact PathwayJobs staff for details.",
            )
            return redirect("dashboard")
        profiles, skill_match, sort = filter_and_sort_talent(request.GET)

        paginator = Paginator(profiles, RESULTS_PAGE_SIZE)
        page_obj = paginator.get_page(request.GET.get("page"))

        saved_usernames = set()
        interested_usernames = set()
        if employer is not None:
            saved_usernames = set(
                SavedCandidate.objects.filter(employer=employer).values_list(
                    "student__username", flat=True
                )
            )
            interested_usernames = set(
                CandidateInterest.objects.filter(
                    employer=employer, status=CandidateInterest.Status.ACTIVE
                ).values_list("student__username", flat=True)
            )

        context = {
            "page_obj": page_obj,
            "query": request.GET.get("q", ""),
            "skills": request.GET.get("skills", ""),
            "skill_match": skill_match,
            "work_mode": request.GET.get("work_mode", ""),
            "availability": request.GET.get("availability", ""),
            "employment_interest": request.GET.get("employment_interest", ""),
            "education_field": request.GET.get("education_field", ""),
            "country": request.GET.get("country", ""),
            "city": request.GET.get("city", ""),
            "min_completeness": request.GET.get("min_completeness", ""),
            "sort": sort,
            "work_modes": StudentProfile.WorkModePreference.choices,
            "employment_interests": StudentProfile.EmploymentInterest.choices,
            "availabilities": StudentProfile.Availability.choices,
            "saved_usernames": saved_usernames,
            "interested_usernames": interested_usernames,
            "has_any_filter": bool(request.GET),
        }
        return render(request, "students/talent_discovery.html", context)


class SaveCandidateView(EmployerRoleRequiredMixin, View):
    def post(self, request, username):
        employer = _require_employer(request)
        if employer is None:
            messages.error(request, "Complete your company profile before saving candidates.")
            return redirect("company-profile-edit")
        if employer.is_suspended:
            messages.error(
                request,
                "Your company's account is suspended. Contact PathwayJobs staff for details.",
            )
            return redirect("talent-discover")
        student = get_object_or_404(User, username=username, role=User.Role.STUDENT)
        SavedCandidate.objects.get_or_create(employer=employer, student=student)
        messages.success(request, f"Saved {student.username}.")
        return redirect(safe_next_url(request, "talent-discover"))


class UnsaveCandidateView(EmployerRoleRequiredMixin, View):
    def post(self, request, username):
        employer = _require_employer(request)
        if employer is None:
            return redirect("company-profile-edit")
        student = get_object_or_404(User, username=username, role=User.Role.STUDENT)
        SavedCandidate.objects.filter(employer=employer, student=student).delete()
        messages.success(request, f"Removed {student.username} from saved candidates.")
        return redirect(safe_next_url(request, "talent-saved-list"))


class SavedCandidatesListView(EmployerRoleRequiredMixin, View):
    def get(self, request):
        employer = _require_employer(request)
        if employer is None:
            return redirect("company-profile-edit")
        saved = list(SavedCandidate.objects.filter(employer=employer))
        student_ids = [s.student_id for s in saved]

        profiles_by_user_id = {
            p.user_id: p
            for p in StudentProfile.objects.filter(user_id__in=student_ids)
            .select_related("user")
            .prefetch_related(
                "education",
                "skills__skill",
                "projects__skills_used",
                "experiences__skills_used",
                "certifications",
            )
        }
        profiles = [
            profiles_by_user_id[s.student_id] for s in saved if s.student_id in profiles_by_user_id
        ]

        paginator = Paginator(profiles, RESULTS_PAGE_SIZE)
        page_obj = paginator.get_page(request.GET.get("page"))
        saved_usernames = {p.user.username for p in profiles}

        return render(
            request,
            "students/saved_candidates.html",
            {"page_obj": page_obj, "saved_usernames": saved_usernames},
        )
