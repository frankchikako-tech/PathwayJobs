"""Server-rendered views for student profile management (own profile),
public profile viewing, and the student dashboard. Ownership is always
derived from request.user -> StudentProfile, never a client-supplied ID —
the same pattern used throughout employers/, opportunities/, applications/.

Unlike Employer, a StudentProfile is auto-created (get_or_create) the first
time a student touches any profile page, rather than requiring an explicit
"create profile" step — there's no pending/verification gate here, so a
blank profile is already a perfectly valid starting state.
"""

from django.contrib import messages
from django.db.models import ProtectedError
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.views import View

from accounts.models import User
from applications.models import Application, JobOffer
from assessments.models import AssessmentAttempt
from core.mixins import RoleRequiredMixin
from engagement.models import CandidateInterest, OpportunityInvitation
from experiences.models import ExperienceParticipation
from messaging.display import context_label as message_context_label
from messaging.queries import conversations_for_student, unread_conversation_count_for_student
from notifications.models import Notification
from opportunities.models import get_or_create_skill
from saved_searches.models import StudentOpportunitySearch
from saved_searches.services import check_new_discoverable_student

from .forms import StudentProfileForm, StudentSkillForm
from .models import SavedCandidate, StudentProfile, StudentSkill
from .queries import (
    get_or_create_profile,
    is_currently_discoverable,
    student_dashboard_application_counts,
)

APPLICANT_PAGE_SIZE = 20


class StudentRoleRequiredMixin(RoleRequiredMixin):
    required_role = User.Role.STUDENT


class StudentDashboardView(StudentRoleRequiredMixin, View):
    def get(self, request):
        profile = get_or_create_profile(request.user)
        application_counts = student_dashboard_application_counts(request.user)
        recent_applications = (
            Application.objects.filter(student=request.user)
            .select_related("opportunity", "opportunity__employer")
            .order_by("-submitted_at")[:5]
        )

        is_discoverable_now = (
            profile.is_discoverable and profile.visibility == StudentProfile.Visibility.PUBLIC
        )

        # "Assessment Evidence" — graded attempts only (not still-in-progress
        # or awaiting-review ones, which have no score yet). Deliberately
        # shown only to the student themselves in this phase, not on their
        # public/discoverable profile — see ARCHITECTURE.md's "Talent
        # Profile Integration" for why: an employer-authored assessment
        # score is evidence for the employer who ran it, not yet a
        # platform-wide signal other employers should see.
        assessment_evidence = (
            AssessmentAttempt.objects.filter(student=request.user, graded_at__isnull=False)
            .select_related("assessment", "assessment__opportunity")
            .prefetch_related("assessment__skills")
            .order_by("-graded_at")
        )

        # "Experience Evidence" — completed real-world experiences only, same
        # "student's own dashboard only, never the public profile" rule as
        # assessment evidence above, and same reasoning: an employer-provided
        # experience is evidence for that employer, not yet a platform-wide
        # signal. Never linked to/merged with the self-reported `experiences`
        # profile section above (student.profile.experiences) — see
        # ARCHITECTURE.md's "Experience Opportunities".
        completed_experiences = (
            ExperienceParticipation.objects.filter(
                student=request.user, status=ExperienceParticipation.Status.COMPLETED
            )
            .select_related("opportunity", "opportunity__employer")
            .prefetch_related("opportunity__experience_tasks__skills")
            .order_by("-completed_at")
        )

        suggested_actions = []
        if not profile.headline:
            suggested_actions.append(("Add a professional headline", "profile-edit"))
        if not profile.about:
            suggested_actions.append(("Write a short professional summary", "profile-edit"))
        if not profile.education.exists():
            suggested_actions.append(("Add your education", "education-add"))
        if not profile.skills.exists():
            suggested_actions.append(("Add your skills", "skills-list"))
        if not profile.projects.exists():
            suggested_actions.append(("Add a project", "project-add"))
        if not profile.experiences.exists():
            suggested_actions.append(("Add work experience", "experience-add"))

        context = {
            "profile": profile,
            "completeness": profile.profile_completeness(),
            "application_counts": application_counts,
            "recent_applications": recent_applications,
            "suggested_actions": suggested_actions,
            "skill_count": profile.skills.count(),
            "project_count": profile.projects.count(),
            "experience_count": profile.experiences.count(),
            "education_count": profile.education.count(),
            "is_discoverable_now": is_discoverable_now,
            "assessment_evidence": assessment_evidence,
            "completed_experiences": completed_experiences,
            "active_interest_count": CandidateInterest.objects.filter(
                student=request.user, status=CandidateInterest.Status.ACTIVE
            ).count(),
            "pending_invitation_count": OpportunityInvitation.objects.filter(
                student=request.user, status=OpportunityInvitation.Status.PENDING
            ).count(),
            "pending_offers": JobOffer.objects.filter(
                application__student=request.user, status=JobOffer.Status.PENDING
            ).select_related(
                "application", "application__opportunity", "application__opportunity__employer"
            ),
            "active_opportunity_search_count": StudentOpportunitySearch.objects.filter(
                student=request.user, is_active=True
            ).count(),
            "recent_opportunity_search_alerts": Notification.objects.filter(
                recipient=request.user,
                notification_type=Notification.NotificationType.OPPORTUNITY_SEARCH_MATCH,
            ).order_by("-created_at")[:5],
            "unread_message_count": unread_conversation_count_for_student(request.user),
            "recent_conversations": [
                {"conversation": conv, "context_label": message_context_label(conv)}
                for conv in conversations_for_student(request.user)[:5]
            ],
        }
        return render(request, "students/dashboard.html", context)


class StudentProfileEditView(StudentRoleRequiredMixin, View):
    def get(self, request):
        profile = get_or_create_profile(request.user)
        form = StudentProfileForm(instance=profile)
        return render(request, "students/profile_form.html", {"form": form, "profile": profile})

    def post(self, request):
        profile = get_or_create_profile(request.user)
        was_discoverable = is_currently_discoverable(profile)
        form = StudentProfileForm(request.POST, request.FILES, instance=profile)
        if form.is_valid():
            form.save()
            check_new_discoverable_student(profile, was_discoverable)
            messages.success(request, "Profile updated.")
            return redirect("student-dashboard")
        return render(
            request, "students/profile_form.html", {"form": form, "profile": profile}, status=400
        )


class PublicStudentProfileView(View):
    """`/students/<username>/`. The owner can always view their own profile
    here regardless of visibility (a preview, same pattern as
    OpportunityPreviewView); anyone else only if visibility is PUBLIC —
    otherwise 404, not 403, so a private profile's existence at this URL
    isn't confirmed to an unauthorized visitor."""

    def get(self, request, username):
        user = get_object_or_404(User, username=username, role=User.Role.STUDENT)
        profile = getattr(user, "student_profile", None)
        if profile is None:
            raise Http404

        is_owner = request.user.is_authenticated and request.user.id == user.id
        if profile.visibility != StudentProfile.Visibility.PUBLIC and not is_owner:
            raise Http404

        # Two employer-specific, opt-in additions to an otherwise public
        # page — neither changes who can *view* this page, only what an
        # authenticated employer additionally sees/can do on it.
        viewer_employer = getattr(request.user, "employer_profile", None)
        is_saved = False
        employer_applications = None
        if viewer_employer is not None:
            is_saved = SavedCandidate.objects.filter(
                employer=viewer_employer, student=user
            ).exists()
            employer_applications = Application.objects.filter(
                student=user, opportunity__employer=viewer_employer
            ).select_related("opportunity")

        return render(
            request,
            "students/public_profile.html",
            {
                "profile": profile,
                "is_owner": is_owner,
                "viewer_employer": viewer_employer,
                "is_saved": is_saved,
                "employer_applications": employer_applications,
            },
        )


class SectionListView(StudentRoleRequiredMixin, View):
    """Generic list-with-delete-links page for a profile sub-resource.
    Instantiated per resource type in urls.py via .as_view(model=...,
    template_name=..., section_label=...) rather than one subclass per
    resource — Education/Project/Experience/Certification are structurally
    identical here."""

    model = None
    template_name = None
    section_label = ""

    def get(self, request):
        profile = get_or_create_profile(request.user)
        items = self.model.objects.filter(student_profile=profile)
        return render(
            request,
            self.template_name,
            {"items": items, "profile": profile, "section_label": self.section_label},
        )


class SectionCreateEditView(StudentRoleRequiredMixin, View):
    """Generic create/edit form for a profile sub-resource. `pk=None` means
    create; otherwise the object is fetched scoped to the caller's own
    profile (get_object_or_404 with student_profile=profile), so editing
    another student's record 404s rather than erroring later."""

    model = None
    form_class = None
    list_url_name = None
    section_label = ""

    def _get_instance(self, request, pk):
        if pk is None:
            return None
        profile = get_or_create_profile(request.user)
        return get_object_or_404(self.model, pk=pk, student_profile=profile)

    def get(self, request, pk=None):
        instance = self._get_instance(request, pk)
        form = self.form_class(instance=instance)
        return render(
            request,
            "students/section_form.html",
            {"form": form, "section_label": self.section_label, "instance": instance},
        )

    def post(self, request, pk=None):
        instance = self._get_instance(request, pk)
        form = self.form_class(request.POST, request.FILES, instance=instance)
        if form.is_valid():
            obj = form.save(commit=False)
            obj.student_profile = get_or_create_profile(request.user)
            obj.save()
            if hasattr(form, "save_skills"):
                form.save_skills(obj)
            messages.success(request, f"{self.section_label} saved.")
            return redirect(self.list_url_name)
        return render(
            request,
            "students/section_form.html",
            {"form": form, "section_label": self.section_label, "instance": instance},
            status=400,
        )


class SectionDeleteView(StudentRoleRequiredMixin, View):
    model = None
    list_url_name = None

    def post(self, request, pk):
        profile = get_or_create_profile(request.user)
        instance = get_object_or_404(self.model, pk=pk, student_profile=profile)
        try:
            instance.delete()
            messages.success(request, "Deleted.")
        except ProtectedError:
            # Only reachable for a Certification with verification history
            # (active or revoked) — see verification/models.py's
            # `certification` field (PROTECT, not CASCADE), which exists
            # specifically to stop this delete from silently destroying
            # that audit trail (Phase 3.1's "no silent data deletion"
            # requirement).
            messages.error(
                request,
                "This certification has independent verification history on record and "
                "can't be deleted. Contact support if you believe this is a mistake.",
            )
        return redirect(self.list_url_name)


class StudentSkillListView(StudentRoleRequiredMixin, View):
    """Skills get one page combining the add-form and the list — a
    lighter-weight resource than Education/Project/Experience, not worth a
    separate create page."""

    def get(self, request):
        profile = get_or_create_profile(request.user)
        return render(
            request,
            "students/skills.html",
            {
                "profile": profile,
                "items": profile.skills.select_related("skill"),
                "form": StudentSkillForm(),
            },
        )

    def post(self, request):
        profile = get_or_create_profile(request.user)
        form = StudentSkillForm(request.POST)
        if form.is_valid():
            skill = get_or_create_skill(form.cleaned_data["skill_name"])
            _, created = StudentSkill.objects.get_or_create(
                student_profile=profile,
                skill=skill,
                defaults={"proficiency": form.cleaned_data["proficiency"]},
            )
            if created:
                messages.success(request, f"Added {skill.name}.")
            else:
                messages.error(request, f"{skill.name} is already on your profile.")
        return redirect("skills-list")


class StudentSkillDeleteView(StudentRoleRequiredMixin, View):
    def post(self, request, pk):
        profile = get_or_create_profile(request.user)
        instance = get_object_or_404(StudentSkill, pk=pk, student_profile=profile)
        instance.delete()
        return redirect("skills-list")
