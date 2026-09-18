"""Server-rendered staff operations UI — the first staff-facing web UI in
this codebase (Phase 2.1's employer-verification actions have only ever
had an API, per README.md). Staff-only via StaffRoleRequiredMixin, same
RoleRequiredMixin base every other role-gated web view in this project
uses (core/mixins.py) — anonymous -> login redirect, authenticated but
not admin -> 403 page, never a silent redirect that could be mistaken for
"page doesn't exist".
"""

from django.contrib import messages
from django.core.paginator import Paginator
from django.shortcuts import get_object_or_404, redirect, render
from django.views import View

from accounts.models import User
from accounts.services import (
    AlreadySuspendedError,
    NotSuspendedError,
    reactivate_user,
    suspend_user,
)
from core.mixins import RoleRequiredMixin
from core.utils import safe_next_url
from employers.models import Employer
from employers.services import InvalidTransitionError as EmployerInvalidTransitionError
from employers.services import transition_employer_status
from opportunities.models import Opportunity
from opportunities.services import (
    AlreadyDisabledError,
    NotDisabledError,
    disable_opportunity,
    restore_opportunity,
)

from . import queries

QUEUE_PAGE_SIZE = 25


class StaffRoleRequiredMixin(RoleRequiredMixin):
    required_role = User.Role.ADMIN


class StaffDashboardView(StaffRoleRequiredMixin, View):
    def get(self, request):
        context = {
            "health": queries.platform_health(),
            "needs_attention": queries.needs_attention_counts(),
            "recent_audit": queries.audit_log_queue()[:10],
        }
        return render(request, "operations/dashboard.html", context)


class StaffUserListView(StaffRoleRequiredMixin, View):
    def get(self, request):
        active_param = request.GET.get("active", "")
        active = {"true": True, "false": False}.get(active_param)
        queryset = queries.user_queue(
            role=request.GET.get("role", ""), active=active, search=request.GET.get("q", "")
        )
        page_obj = Paginator(queryset, QUEUE_PAGE_SIZE).get_page(request.GET.get("page"))
        context = {
            "page_obj": page_obj,
            "role": request.GET.get("role", ""),
            "active": active_param,
            "q": request.GET.get("q", ""),
            "roles": User.Role.choices,
        }
        return render(request, "operations/users.html", context)


class StaffUserActionView(StaffRoleRequiredMixin, View):
    def post(self, request, pk, action):
        target = get_object_or_404(User, pk=pk)
        if action == "suspend":
            if target.pk == request.user.pk:
                messages.error(request, "You cannot suspend your own account.")
            elif target.role == User.Role.ADMIN:
                messages.error(request, "Admin accounts cannot be suspended through this page.")
            else:
                reason = request.POST.get("reason", "")
                try:
                    suspend_user(target, actor=request.user, reason=reason)
                    messages.success(request, f"Suspended {target.username}.")
                except (ValueError, AlreadySuspendedError) as exc:
                    messages.error(request, str(exc))
        elif action == "reactivate":
            try:
                reactivate_user(target, actor=request.user)
                messages.success(request, f"Reactivated {target.username}.")
            except NotSuspendedError as exc:
                messages.error(request, str(exc))
        else:
            messages.error(request, f"Unknown action '{action}'.")
        return redirect(safe_next_url(request, "staff-users"))


class StaffEmployerListView(StaffRoleRequiredMixin, View):
    def get(self, request):
        queryset = queries.employer_queue(
            status=request.GET.get("status", ""), search=request.GET.get("q", "")
        )
        page_obj = Paginator(queryset, QUEUE_PAGE_SIZE).get_page(request.GET.get("page"))
        context = {
            "page_obj": page_obj,
            "status": request.GET.get("status", ""),
            "q": request.GET.get("q", ""),
            "statuses": Employer.VerificationStatus.choices,
        }
        return render(request, "operations/employers.html", context)


class StaffEmployerActionView(StaffRoleRequiredMixin, View):
    ACTION_TARGET_STATUS = {
        "verify": Employer.VerificationStatus.VERIFIED,
        "reject": Employer.VerificationStatus.REJECTED,
        "suspend": Employer.VerificationStatus.SUSPENDED,
        "restore": Employer.VerificationStatus.VERIFIED,
    }

    def post(self, request, pk, action):
        employer = get_object_or_404(Employer, pk=pk)
        target_status = self.ACTION_TARGET_STATUS.get(action)
        if target_status is None:
            messages.error(request, f"Unknown action '{action}'.")
            return redirect("staff-employers")
        reason = request.POST.get("reason", "")
        try:
            transition_employer_status(employer, target_status, actor=request.user, reason=reason)
            messages.success(
                request,
                f"'{employer.name}' is now {employer.get_verification_status_display().lower()}.",
            )
        except (EmployerInvalidTransitionError, ValueError) as exc:
            messages.error(request, str(exc))
        return redirect(safe_next_url(request, "staff-employers"))


class StaffOpportunityListView(StaffRoleRequiredMixin, View):
    def get(self, request):
        disabled_param = request.GET.get("disabled", "")
        disabled = {"true": True, "false": False}.get(disabled_param)
        queryset = queries.opportunity_queue(
            disabled=disabled, status=request.GET.get("status", ""), search=request.GET.get("q", "")
        )
        page_obj = Paginator(queryset, QUEUE_PAGE_SIZE).get_page(request.GET.get("page"))
        context = {
            "page_obj": page_obj,
            "disabled": disabled_param,
            "status": request.GET.get("status", ""),
            "q": request.GET.get("q", ""),
            "statuses": Opportunity.Status.choices,
        }
        return render(request, "operations/opportunities.html", context)


class StaffOpportunityActionView(StaffRoleRequiredMixin, View):
    def post(self, request, pk, action):
        opportunity = get_object_or_404(Opportunity, pk=pk)
        if action == "disable":
            reason = request.POST.get("reason", "")
            try:
                disable_opportunity(opportunity, actor=request.user, reason=reason)
                messages.success(request, f"Disabled '{opportunity.title}'.")
            except (ValueError, AlreadyDisabledError) as exc:
                messages.error(request, str(exc))
        elif action == "restore":
            try:
                restore_opportunity(opportunity, actor=request.user)
                messages.success(request, f"Restored '{opportunity.title}'.")
            except NotDisabledError as exc:
                messages.error(request, str(exc))
        else:
            messages.error(request, f"Unknown action '{action}'.")
        return redirect(safe_next_url(request, "staff-opportunities"))


class StaffAuditLogView(StaffRoleRequiredMixin, View):
    def get(self, request):
        queryset = queries.audit_log_queue(
            action=request.GET.get("action", ""),
            actor_id=request.GET.get("actor") or None,
            target_type=request.GET.get("target_type", ""),
        )
        page_obj = Paginator(queryset, QUEUE_PAGE_SIZE).get_page(request.GET.get("page"))
        context = {
            "page_obj": page_obj,
            "action": request.GET.get("action", ""),
            "target_type": request.GET.get("target_type", ""),
        }
        return render(request, "operations/audit_log.html", context)
