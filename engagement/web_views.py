"""Server-rendered engagement views — employer-facing pages nested under
their own dashboard area, student-facing pages nested under theirs, same
ownership-scoped-queryset convention every other web view in this
codebase uses (a wrong-owner id 404s, never 403, never confirming
existence)."""

from django.contrib import messages
from django.shortcuts import get_object_or_404, redirect, render
from django.views import View

from accounts.models import User
from core.mixins import RoleRequiredMixin
from core.utils import safe_next_url
from employers.web_views import EmployerRoleRequiredMixin
from opportunities.models import Opportunity

from . import queries, services
from .models import CandidateInterest, OpportunityInvitation

LIST_PAGE_SIZE = 25


class StudentRoleRequiredMixin(RoleRequiredMixin):
    required_role = User.Role.STUDENT


def _caller_employer(request):
    return getattr(request.user, "employer_profile", None)


# --- Employer ---


class EmployerInterestListView(EmployerRoleRequiredMixin, View):
    def get(self, request):
        employer = _caller_employer(request)
        if employer is None:
            return redirect("company-profile-edit")
        status_filter = request.GET.get("status", "")
        interests = queries.employer_interest_queue(employer, status=status_filter)
        return render(
            request,
            "engagement/employer_interests.html",
            {
                "interests": interests[:LIST_PAGE_SIZE],
                "status": status_filter,
                "statuses": CandidateInterest.Status.choices,
            },
        )


class EmployerInterestActionView(EmployerRoleRequiredMixin, View):
    def post(self, request, pk, action):
        employer = _caller_employer(request)
        interest = get_object_or_404(CandidateInterest, pk=pk, employer=employer)
        if action == "withdraw":
            try:
                services.withdraw_interest(interest, actor=request.user)
                messages.success(request, f"Withdrew interest in {interest.student.username}.")
            except services.InvalidTransitionError as exc:
                messages.error(request, str(exc))
        else:
            messages.error(request, f"Unknown action '{action}'.")
        return redirect("engagement-interests")


class EmployerInvitationListView(EmployerRoleRequiredMixin, View):
    def get(self, request):
        employer = _caller_employer(request)
        if employer is None:
            return redirect("company-profile-edit")
        status_filter = request.GET.get("status", "")
        invitations = queries.employer_invitation_queue(employer, status=status_filter)
        return render(
            request,
            "engagement/employer_invitations.html",
            {
                "invitations": invitations[:LIST_PAGE_SIZE],
                "status": status_filter,
                "statuses": OpportunityInvitation.Status.choices,
            },
        )


class EmployerInvitationActionView(EmployerRoleRequiredMixin, View):
    def post(self, request, pk, action):
        employer = _caller_employer(request)
        invitation = get_object_or_404(OpportunityInvitation, pk=pk, opportunity__employer=employer)
        if action == "withdraw":
            try:
                services.withdraw_invitation(invitation, actor=request.user)
                messages.success(request, f"Withdrew invitation to {invitation.student.username}.")
            except services.InvalidTransitionError as exc:
                messages.error(request, str(exc))
        else:
            messages.error(request, f"Unknown action '{action}'.")
        return redirect("engagement-invitations")


class ExpressInterestView(EmployerRoleRequiredMixin, View):
    """POST /candidates/<username>/interest/ — from a talent-discovery
    card or a candidate's profile page."""

    def post(self, request, username):
        employer = _caller_employer(request)
        if employer is None:
            messages.error(request, "Complete your company profile before contacting candidates.")
            return redirect("company-profile-edit")
        student = get_object_or_404(User, username=username, role=User.Role.STUDENT)
        try:
            services.express_interest(employer, student, message=request.POST.get("message", ""))
            messages.success(request, f"Interest sent to {student.username}.")
        except services.EngagementError as exc:
            messages.error(request, str(exc))
        return redirect(safe_next_url(request, "talent-discover"))


class InviteCandidateView(EmployerRoleRequiredMixin, View):
    """GET shows the employer's own invitable opportunities for this
    candidate; POST creates the invitation for the selected one."""

    def get(self, request, username):
        employer = _caller_employer(request)
        if employer is None:
            return redirect("company-profile-edit")
        student = get_object_or_404(User, username=username, role=User.Role.STUDENT)
        return render(
            request,
            "engagement/invite_candidate.html",
            {"student": student, "opportunities": queries.invitable_opportunities(employer)},
        )

    def post(self, request, username):
        employer = _caller_employer(request)
        if employer is None:
            return redirect("company-profile-edit")
        student = get_object_or_404(User, username=username, role=User.Role.STUDENT)
        opportunity_id = request.POST.get("opportunity_id")
        opportunity = get_object_or_404(Opportunity, pk=opportunity_id, employer=employer)
        try:
            services.create_invitation(
                employer, opportunity, student, message=request.POST.get("message", "")
            )
            messages.success(
                request, f"Invited {student.username} to apply for '{opportunity.title}'."
            )
            return redirect("engagement-invitations")
        except services.EngagementError as exc:
            messages.error(request, str(exc))
            return redirect("engagement-invite-candidate", username=username)


# --- Student ---


class StudentInterestListView(StudentRoleRequiredMixin, View):
    def get(self, request):
        status_filter = request.GET.get("status", "")
        interests = queries.student_interest_queue(request.user, status=status_filter)
        return render(
            request,
            "engagement/student_interests.html",
            {
                "interests": interests[:LIST_PAGE_SIZE],
                "status": status_filter,
                "statuses": CandidateInterest.Status.choices,
            },
        )


class StudentInterestActionView(StudentRoleRequiredMixin, View):
    def post(self, request, pk, action):
        interest = get_object_or_404(CandidateInterest, pk=pk, student=request.user)
        if action in ("accept", "decline"):
            try:
                services.respond_to_interest(
                    interest, actor=request.user, accept=action == "accept"
                )
                messages.success(request, f"Interest {interest.status}.")
            except services.InvalidTransitionError as exc:
                messages.error(request, str(exc))
        else:
            messages.error(request, f"Unknown action '{action}'.")
        return redirect("engagement-my-interests")


class StudentInvitationListView(StudentRoleRequiredMixin, View):
    def get(self, request):
        status_filter = request.GET.get("status", "")
        invitations = queries.student_invitation_queue(request.user, status=status_filter)
        return render(
            request,
            "engagement/student_invitations.html",
            {
                "invitations": invitations[:LIST_PAGE_SIZE],
                "status": status_filter,
                "statuses": OpportunityInvitation.Status.choices,
            },
        )


class StudentInvitationActionView(StudentRoleRequiredMixin, View):
    def post(self, request, pk, action):
        invitation = get_object_or_404(OpportunityInvitation, pk=pk, student=request.user)
        if action in ("accept", "decline"):
            try:
                services.respond_to_invitation(
                    invitation, actor=request.user, accept=action == "accept"
                )
                messages.success(request, f"Invitation {invitation.status}.")
            except services.InvalidTransitionError as exc:
                messages.error(request, str(exc))
        else:
            messages.error(request, f"Unknown action '{action}'.")
        return redirect("engagement-my-invitations")
